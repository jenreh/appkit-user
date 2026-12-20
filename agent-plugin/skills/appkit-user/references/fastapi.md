# FastAPI apps and single-page apps

## Contents

- [Wiring without Reflex](#wiring-without-reflex)
- [Protect routes](#protect-routes)
- [Roles and permissions](#roles-and-permissions)
- [Choose the login](#choose-the-login)
- [Single-page app](#single-page-app)
- [JWT](#jwt)
- [Services](#services)
- [Mistakes to avoid](#mistakes-to-avoid)

`appkit-auth` is the part of appkit-user without Reflex. A pure API installs only
`appkit-auth`. In a Reflex app, `RequiredSession`, the other dependencies, the services
and `AccessPolicy` work too, but don't include `auth_router` or `oauth_router` there: the
Reflex login writes the same cookie.

## Wiring without Reflex

Settings and setup commands are the same as in [setup.md](setup.md), with
`AuthConfiguration` from `appkit_auth.configuration` and the command `appkit-auth`
instead of `appkit-user`.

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
get roles that it declares. `RoleDefinition` also works in
`UserState.set_available_roles`.

## Choose the login

| Client | Router | Credential |
| --- | --- | --- |
| Browser, SPA | `auth_router` | `HttpOnly` cookie. Never store a token in the browser |
| Script, other service | `token_router` | `Authorization: Bearer`, looked up in the database |
| Client that requires a JWT | `jwt_router` | Access token for 5 minutes and a refresh token |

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
  help to hide parts of the page.
- Call `POST /auth/session/prolong` while the user is active. The session ends after
  `session_timeout` minutes otherwise.
- A login can answer 403 `password_reset_required` with a `reset_token`. Send it with the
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
are. Repositories and entities are internal.

## Mistakes to avoid

| Mistake | Do instead |
| --- | --- |
| Token in `localStorage` of an SPA | Cookie from `auth_router` |
| Own `CORSMiddleware` with another list | `add_cors(app)` and `trusted_origins` |
| `require_role` in many routes | `require_permission`, so that a new role changes no route |
| `RequiredSession` plus `if not user.is_admin` | `RequiredAdmin`, which also checks a JWT against the database |
| uvicorn behind a proxy without `--forwarded-allow-ips` | Name the address of the proxy, or all users share one login limit |
