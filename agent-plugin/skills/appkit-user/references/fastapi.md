# FastAPI apps and single-page apps

## Contents

- [Wiring without Reflex](#wiring-without-reflex)
- [Routers](#routers)
- [Protect routes](#protect-routes)
- [Roles and permissions](#roles-and-permissions)
- [Choose the login](#choose-the-login)
- [Single-page app](#single-page-app)
- [JWT](#jwt)
- [Services](#services)
- [Mistakes to avoid](#mistakes-to-avoid)

A FastAPI app installs only `appkit-auth`. In a Reflex app, `RequiredSession`, the other
dependencies, the services and `AccessPolicy` work too, but don't include `auth_router` or
`oauth_router` there: the Reflex login writes the same cookie.

## Wiring without Reflex

```bash
uv add appkit-auth aiosqlite "uvicorn[standard]"   # psycopg instead for PostgreSQL
```

```yaml
# configuration/config.yaml
profile: local
app:                                   # version, name and logging are required
  version: "0.1.0"
  name: demo
  logging: logging.yaml
  database:
    type: sqlite
    url: sqlite+aiosqlite:///demo.db
    encryption_key: secret:app-db-encryption-key   # init-db-key writes it to .env
  authentication:
    server_url: http://localhost       # the address of the API that clients use
    server_port: 8000
    roles_module: demo.roles           # so that the command line knows the roles
    email_provider:
      provider: mock                   # writes emails to the log
```

Run the app and the commands in the project folder, which has `configuration/`.
`logging` names a `logging.config.dictConfig` YAML file in `configuration/`; without the
file, the default logging is used. Leave the
[settings of a Reflex app](configuration.md#settings-of-a-reflex-app) out, such
as `public_routes` or `welcome_route`: the API refuses to start with them. Register the
settings with `AuthConfiguration`:

```python
# demo/configuration.py
from appkit_auth.configuration import AuthConfiguration
from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.registry import service_registry


class AppConfig(ApplicationConfig):
    authentication: AuthConfiguration


service_registry().configure(AppConfig)
```

```python
# demo/main.py
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from appkit_auth.fastapi import (
    add_cors,
    auth_router,
    oauth_router,
    password_router,
    users_router,
)
from appkit_auth.startup import user_database_lifespan
from fastapi import FastAPI

import demo.configuration  # noqa: F401  loads the settings first
from demo.reports import router as reports_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    async with user_database_lifespan():  # creates and upgrades the auth_* tables
        yield


app = FastAPI(lifespan=lifespan)
add_cors(app)  # only for a frontend on another origin; reads trusted_origins
for router in (auth_router, oauth_router, password_router, users_router):
    app.include_router(router, prefix="/api")
app.include_router(reports_router)
```

Then create the key, the tables and the first administrator with
[the commands in setup.md](setup.md#database-tables), and start the app with
`uv run uvicorn demo.main:app`. The administrator has to set a new password first, so the
first login answers 403 `password_reset_required` ([Single-page app](#single-page-app)).

If a proxy serves the app below a path, call `use_public_prefix` before the settings are
loaded ([path-prefix.md](path-prefix.md#routes-links-and-redirects)).

## Routers

Include only what the app needs. All are in `appkit_auth.fastapi`. The paths below come
after the prefix of `include_router`, e.g. `/api/auth/login` with `prefix="/api"`. The login
takes `{"email": ..., "password": ...}`.

| Router | Routes |
| --- | --- |
| `auth_router` | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/session/prolong` |
| `token_router` | `POST /auth/token` |
| `jwt_router` | `POST /auth/jwt/token`, `POST /auth/jwt/refresh`, `POST /auth/jwt/revoke` |
| `client_token_router` | `POST /auth/client/token`, client credentials grant. Needs `jwt` |
| `clients_router` | `GET` and `POST /clients`, `GET`, `PATCH` and `DELETE /clients/{client_id}`, `POST /clients/{client_id}/secret`, `GET /permissions`. Only for administrators |
| `password_router` | `POST /auth/password/reset-request`, `POST /auth/password/reset-confirm`, `POST /auth/password/change` |
| `oauth_router` | `GET /auth/oauth/providers`, `GET /auth/oauth/{provider}/login`, `GET /auth/oauth/{provider}/callback` |
| `users_router` | `GET` and `POST /users`, `GET`, `PATCH` and `DELETE /users/{id}`, `POST /users/{id}/approve`, `GET /roles`. Only for administrators |

There is no self-registration with a password. An administrator creates users with
`POST /users` (`email`, `password`, `roles`, `is_verified`, `is_admin`) or the
[command line](cli.md), and changes roles with `PATCH /users/{id}` and `{"roles": [...]}`.
A user without a password sets one with the password reset. New OAuth users wait for
approval.

## Protect routes

FastAPI has no guard for the whole app. A route without one of these is open.

| Dependency from `appkit_auth.fastapi` | Allows |
| --- | --- |
| `user: RequiredSession` | Approved users |
| `user: RequiredAdmin` | Administrators |
| `Depends(require_role("editor"))` | Users with the role. Administrators need it too |
| `Depends(require_permission("report:read"))` | Users whose roles grant it, and administrators |
| `current: CurrentSession` | Also users who await approval. Has `user` and `expires_at` |

They answer `{"detail": {"code": ..., "message": ...}}` with 401 or 403. Decide by `code`.

Protect a whole router with
`APIRouter(dependencies=[Depends(require_permission("report:read"))])`.

## Roles and permissions

```python
# demo/roles.py
from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_commons.registry import service_registry

EDITOR = RoleDefinition(
    name="editor",
    label="Editor",
    group="Reports",
    permissions=frozenset({"report:read", "report:write"}),
)
service_registry().register(AccessPolicy([EDITOR]))
```

```python
# demo/reports.py
from typing import Annotated

from appkit_auth.fastapi import require_permission
from appkit_auth.users import User
from fastapi import APIRouter, Depends

import demo.roles  # noqa: F401  registers the policy

router = APIRouter(prefix="/api/reports")

type Reader = Annotated[User, Depends(require_permission("report:read"))]


@router.get("/{report_id}")
async def read_report(report_id: int, user: Reader) -> dict[str, int]:
    # The permission covers all reports. Check here whether this one is the user's.
    return {"id": report_id, "reader": user.user_id}
```

A permission that no role declares is refused for everyone. With a policy, users only
get roles that it declares. Set `authentication.roles_module: demo.roles`, so that the
[command line](cli.md) knows the roles too. The module must not import pages or states.

In a Reflex app, declare the roles the same way. Handlers ask
`get_access_policy().allows(user, "report:write")`
([access-control.md](access-control.md#current-user-roles-and-permissions-in-a-handler)),
and the user administration takes the same objects
([pages.md](pages.md#user-administration)).

## Choose the login

| Client | Router | Credential |
| --- | --- | --- |
| Browser, SPA | `auth_router` | `HttpOnly` cookie. Never store a token in the browser |
| Script of a user | `token_router` | `Authorization: Bearer`, looked up in the database |
| Client that requires a JWT | `jwt_router` | Access token for 5 minutes and a refresh token |
| Another app, no user | `client_token_router` | Client id and secret for an access token. See below |

An `Authorization` header rules the cookie out.

## Single-page app

```yaml
app:
  authentication:
    server_url: https://api.example.com
    server_port: 443
    frontend_url: https://app.example.com   # links in emails, end of the OAuth login
    trusted_origins:                        # exact origins, no wildcard
      - https://app.example.com
```

- The SPA must be on the same site as the API, i.e. on the same domain or a subdomain.
- Call the API with `fetch(url, {credentials: "include"})`.
- `GET /auth/me` answers `user`, `permissions` and `expires_at`, or 401. `permissions` only
  help to hide parts of the page. It answers 200 also for a user who awaits approval:
  `user.is_verified` is `false` then, and every protected route answers 403
  `approval_pending`. Show such users the waiting page of the frontend.
- The cookie is `HttpOnly`, `SameSite=Lax` and belongs to the API host, so nothing has to
  be set for subdomains.
- Call `POST /auth/session/prolong` while the user is active. The session ends after
  `session_timeout` minutes otherwise.
- A login can answer 403 `password_reset_required` with a `reset_token`. Send it with the
  new password to `/auth/password/reset-confirm`.
- The link in the reset email is `<frontend_url><password_reset.confirm_route>?token=...`,
  by default `/password-reset/confirm`. That page of the frontend posts the token with the
  new password to `/auth/password/reset-confirm`.
- The OAuth button navigates to `/auth/oauth/<provider>/login?next=/path`. A failure ends at
  `<frontend_url>/login?error=<code>`. Register `<api>/auth/oauth/<provider>/callback`, with
  the prefix of the router, at the provider.
- Writes with the cookie from an unknown origin get 403 `origin_refused`. `GET` routes are
  not covered, so they must not change anything.

The whole flow with code:
[Single-page apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/spa.md).

## JWT

```yaml
app:
  authentication:
    jwt:
      signing_key: secret:app-jwt-signing-key   # at least 32 bytes
      audience: demo-api
```

- `RequiredSession`, `require_role` and `require_permission` check only the signature. A
  token works until it expires, even after a logout or a lost role.
- `RequiredAdmin`, `CurrentSession` and the password change ask the database.
- A refresh token works once. `POST /auth/jwt/refresh` returns the next one.
- The app doesn't start if `jwt_router` is included without usable settings.

## Apps without a user

For service-to-service calls. Don't create a technical user for them.

```python
# demo/imports.py
from typing import Annotated

from appkit_auth.fastapi import require_caller
from appkit_auth.tokens import ClientPrincipal
from appkit_auth.users import User
from fastapi import Depends

# Users with the permission and apps with it. `require_client` allows only apps.
type Caller = Annotated[User | ClientPrincipal, Depends(require_caller("report:read"))]
```

- Include `client_token_router` and set `authentication.jwt`.
- Register the app with `appkit-auth clients create <name> --permission report:read`,
  `clients_router` or, in Reflex, `clients_table()`. The secret is shown once.
- The app sends `grant_type=client_credentials` with HTTP Basic to
  `/auth/client/token`. There is no refresh token.
- All other dependencies answer an app with 401.
- A token works until it expires, even after the app was disabled.

## Services

Rules are in services, not in repositories. `appkit_auth.wiring` builds them:

```python
# demo/invite.py
from appkit_auth.users import EmailAlreadyUsedError, UserCreate, UserUpdate
from appkit_auth.wiring import get_user_service


async def invite(email: str) -> int | None:
    try:
        user = await get_user_service().create(
            UserCreate(email=email, is_verified=True)
        )
    except EmailAlreadyUsedError:
        return None
    await get_user_service().update(user.user_id, UserUpdate(roles=["editor"]))
    return user.user_id
```

Each call is a transaction of its own. Fields that `UserUpdate` doesn't name stay as they
are. A password that breaks the password rules raises `WeakPasswordError`, whose `rules`
name what is missing. To change only some roles, use `grant_roles(user_id, [...])` and
`revoke_roles(user_id, [...])`. Repositories and entities are internal.

| Function in `appkit_auth.wiring` | Service |
| --- | --- |
| `get_user_service` | Create, read, change, approve and delete users, and their roles |
| `get_login_service` | Check a password, with the limit for failed logins |
| `get_session_service`, `get_session_validator` | Create, prolong, end and check sessions |
| `get_password_reset_service` | Reset and change passwords |
| `get_oauth_login_service` | Sign in with an OAuth provider |
| `get_jwt_service` | Issue and check JWTs. `None` without the settings |
| `get_client_service` | Register, change and delete client apps |
| `get_access_policy` | Roles and permissions |

## Mistakes to avoid

| Mistake | Do instead |
| --- | --- |
| Token in `localStorage` of an SPA | Cookie from `auth_router` |
| Own `CORSMiddleware` with another list | `add_cors(app)` and `trusted_origins` |
| `require_role` in many routes | `require_permission`, so that a new role changes no route |
| `RequiredSession` plus `if not user.is_admin` | `RequiredAdmin`, which also checks a JWT against the database |
| `public_routes` or another [setting of a Reflex app](configuration.md#settings-of-a-reflex-app) | Leave it out. A route is protected by its dependency |
| uvicorn behind a proxy without `--forwarded-allow-ips` | Name the address of the proxy, or all users share one login limit |
