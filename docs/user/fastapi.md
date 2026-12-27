# FastAPI apps

The package `appkit-auth` gives a [FastAPI](https://fastapi.tiangolo.com) app a login,
sessions, roles and a user administration. It does not need Reflex. For a Reflex app, use
[`appkit-user`](reflex.md).

The [FastAPI example](../examples/fastapi.md) is a finished app with a JavaScript frontend.

![Install, configure, write the app, create the administrator and start](../diagrams/info-quickstart-fastapi.svg)

## 1. Install

```sh
uv init --bare demo
cd demo
uv add appkit-auth aiosqlite "uvicorn[standard]"
```

`aiosqlite` is the driver for the SQLite database of this example. The extras `resend`
and `azure` are for [emails](passwords.md#send-emails), e.g.
`uv add "appkit-auth[resend]"`.

## 2. Add the settings

Create `configuration/config.yaml`:

```yaml
profile: local
app:
  version: "0.1.0"
  name: demo
  logging: logging.yaml
  database:
    type: sqlite
    url: sqlite+aiosqlite:///demo.db
    encryption_key: secret:app-db-encryption-key
  authentication:
    server_url: http://localhost
    server_port: 8000
    email_provider:
      provider: mock
```

`server_url` and `server_port` are the address your users see. Create an empty file
`demo/__init__.py`, and `demo/configuration.py`:

```python
from appkit_auth.configuration import AuthConfiguration
from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.registry import service_registry


class AppConfig(ApplicationConfig):
    authentication: AuthConfiguration


service_registry().configure(AppConfig)
```

## 3. Write the app

Create `demo/main.py`:

```python
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from appkit_auth.fastapi import (
    RequiredSession,
    auth_router,
    password_router,
    users_router,
)
from appkit_auth.startup import user_database_lifespan
from fastapi import FastAPI

import demo.configuration  # noqa: F401  loads the settings


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    async with user_database_lifespan():
        yield


app = FastAPI(lifespan=lifespan)
app.include_router(auth_router, prefix="/api")
app.include_router(password_router, prefix="/api")
app.include_router(users_router, prefix="/api")


@app.get("/api/notes")
async def notes(user: RequiredSession) -> list[str]:
    return [f"First note of {user.name}"]
```

`user_database_lifespan` creates or [upgrades the tables](database.md) before the app
answers requests.

> [!WARNING]
> Only routes with a dependency from the next section are protected. FastAPI has no
> guard that covers all routes.

## 4. Create the administrator and start the app

Write the email address and the first password of the administrator to `.env`. The
password needs 12 characters with an upper case letter, a lower case letter, a digit
and a special character.

```sh
app-admin-email=<your email address>
app-admin-password=<a first password>
```

```sh
uv run appkit-auth init-db-key
uv run appkit-auth init-db
uv run appkit-auth bootstrap-admin
uv run uvicorn demo.main:app
```

The routes are at <http://localhost:8000/docs>. The administrator has to set a new
password at the first login, see [The first login](#the-first-login).

## Protect your routes

![A browser sends a cookie, a script a bearer token and another client a JWT. The dependency checks it and runs your route, or answers 401 or 403](../diagrams/fastapi.svg)

Add one of these parameters to a route. Each one is the signed-in user.

| Parameter | Who may call the route |
| --- | --- |
| `user: RequiredSession` | Every user whom an administrator has approved |
| `user: RequiredAdmin` | Administrators |
| `user: Annotated[User, Depends(require_role("editor"))]` | Users with this role |
| `user: Annotated[User, Depends(require_permission("report:read"))]` | Users whose roles have this [permission](roles.md) |
| `current: CurrentSession` | Every signed-in user, also while waiting for approval. It has `user` and `expires_at` |

They are all in `appkit_auth.fastapi`. `User` is in `appkit_auth.users`.

These are for users only. To let another app call a route, see
[Apps without a user](clients.md).

Use `dependencies` to protect a whole router:

```python
from appkit_auth.fastapi import require_role
from fastapi import APIRouter, Depends

router = APIRouter(
    prefix="/api/reports", dependencies=[Depends(require_role("editor"))]
)
```

> [!IMPORTANT]
> The dependencies check who the user is and which rights the user has. Your route has
> to check whether a certain note or report belongs to this user.

## Routers

Include only the routers that your app needs.

| Router | Routes |
| --- | --- |
| `auth_router` | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/session/prolong` |
| `token_router` | `POST /auth/token` |
| `jwt_router` | `POST /auth/jwt/token`, `POST /auth/jwt/refresh`, `POST /auth/jwt/revoke` |
| `client_token_router` | `POST /auth/client/token`, for [apps without a user](clients.md) |
| `clients_router` | `GET` and `POST /clients`, `GET`, `PATCH` and `DELETE /clients/{client_id}`, `POST /clients/{client_id}/secret`, `GET /permissions`. Only for administrators |
| `password_router` | `POST /auth/password/reset-request`, `POST /auth/password/reset-confirm`, `POST /auth/password/change` |
| `oauth_router` | `GET /auth/oauth/providers`, `GET /auth/oauth/{provider}/login`, `GET /auth/oauth/{provider}/callback` |
| `users_router` | `GET` and `POST /users`, `GET`, `PATCH` and `DELETE /users/{id}`, `POST /users/{id}/approve`, `GET /roles`. Only for administrators |

> [!NOTE]
> Don't include `auth_router` or `oauth_router` in a Reflex app. The Reflex login writes
> the same cookie from the browser.

## Three ways to sign in

| Client | Login | What the client sends | Ends |
| --- | --- | --- | --- |
| Browser | `/auth/login` | A cookie that scripts can't read | 25 minutes after the last `/auth/session/prolong` |
| Script that signs in as a user | `/auth/token` | `Authorization: Bearer <token>` | The same |
| Client that needs a JWT | `/auth/jwt/token` | `Authorization: Bearer <token>` | After 5 minutes, then it uses the refresh token |

The first two are the same kind of session, and each request looks it up in the
database. [Single-page apps](spa.md) explains the browser in detail. A service without a
user [signs in as itself](clients.md).

If a request has an `Authorization` header, the cookie is ignored. So a proxy that asks
for a password of its own must not pass its `Authorization` header on to the app.

### Bearer token

`/auth/token` takes a form with `username` and `password`, as OAuth 2 describes it:

```sh
curl -d "username=ada@example.com" --data-urlencode "password=$PASSWORD" \
  http://localhost:8000/api/auth/token
```

```json
{"access_token": "…", "token_type": "bearer", "expires_in": 1499}
```

### JWT

A JWT (JSON Web Token) is a signed text that names the user and the roles. Your app checks
the signature and does not look into the database.

![A client signs in and gets an access token and a refresh token. The API checks the access token without the database. After 5 minutes the client exchanges the refresh token for two new tokens](../diagrams/jwt.svg)

Include `jwt_router` and add the settings:

```yaml
app:
  authentication:
    jwt:
      signing_key: secret:app-jwt-signing-key
      audience: demo-api
```

The key needs at least 32 bytes. `openssl rand -base64 32` creates one. The app does not
start if `jwt_router` is included and the settings are missing or the key is unusable.

The answer of `/auth/jwt/token` has an `access_token` for 5 minutes and a
`refresh_token` for 14 days. `/auth/jwt/refresh` exchanges the refresh token for two new
tokens. A refresh token works only once.

> [!IMPORTANT]
> An access token works until it expires, even if the user has signed out, was locked or
> has lost a role in the meantime. `RequiredAdmin`, `CurrentSession` and the password
> change are exceptions, because they look into the database. Keep
> `access_token_minutes` short.

Everyone who has the token can read its content, which is the name, the email address
and the roles of the user.

With `algorithm: ES256`, other services can check the tokens with your public key and
don't need your secret. The signing key is then a P-256 private key in the PEM format.

To change the key, give the new one another `key_id` and move the old one to
`verification_keys` until its last tokens have expired. For ES256, add the old public
key there:

```yaml
app:
  authentication:
    jwt:
      signing_key: secret:app-jwt-signing-key-2
      key_id: "2"
      verification_keys:
        "1": secret:app-jwt-signing-key
      audience: demo-api
```

All settings are in [Configuration](configuration.md#jwt).

## The first login

The first administrator has to choose a new password, and so does every user with
`needs_password_reset`. The login answers `403` with the code `password_reset_required`
and a `reset_token`. Send this token and a new password to
`/auth/password/reset-confirm`, then sign in again.

## Errors

An error has a fixed `code` for your program and a `message` for developers:

```json
{"detail": {"code": "invalid_credentials", "message": "Email address or password is wrong."}}
```

| Status | `code` |
| --- | --- |
| 400 | `invalid_token`, `incorrect_current_password`, `use_refresh` |
| 401 | `not_authenticated`, `invalid_credentials`, `invalid_refresh_token` |
| 403 | `approval_pending`, `permission_denied`, `origin_refused`, `inactive`, `not_verified`, `password_reset_required` |
| 404 | `user_not_found`, `unsupported_provider` |
| 409 | `email_used` |
| 422 | `invalid_email`, `invalid_password` with the broken `rules`, `password_reused`, `unknown_role` |
| 429 | `locked`, with a `Retry-After` header |

If a request has the wrong form, e.g. a missing field, FastAPI answers `422` with its own
list of errors.

## OAuth login

Add the providers as described in [OAuth login](oauth.md) and include `oauth_router`. The
other steps on that page are for Reflex apps. The callback address contains the prefix of
the router, so register this one at the provider:

```text
<address of your app>/api/auth/oauth/<provider>/callback
```

## Behind a proxy

The [limit for failed logins](passwords.md#failed-logins) counts per client address. If a
proxy is in front of the app, start the server so that it reads the address from the
headers of the proxy:

```sh
uv run uvicorn demo.main:app --proxy-headers --forwarded-allow-ips <address of the proxy>
```

Otherwise all users have the address of the proxy and lock each other out.

If the proxy serves the app below a path, tell appkit-auth the path before the settings
are loaded. The name of the cookie and the addresses in emails depend on it:

```python
from appkit_auth.public_path import use_public_prefix

use_public_prefix(lambda: "/crm")
```

## Use the services in your own code

`appkit_auth.wiring` has a function for each service. The services know nothing about
HTTP, so you can call them from a job or a command too:

```python
from appkit_auth.users import UserCreate
from appkit_auth.wiring import get_user_service


async def invite(email: str) -> int:
    user = await get_user_service().create(UserCreate(email=email, is_verified=True))
    return user.user_id
```

A service saves its changes itself, in a transaction of its own.

| Function | Service |
| --- | --- |
| `get_user_service` | Create, read, change, approve and delete users |
| `get_session_service` | Create, prolong and end sessions |
| `get_login_service` | Check a password, with the limit for failed logins |
| `get_password_reset_service` | Reset and change passwords |
| `get_oauth_login_service` | Sign in with an OAuth provider |
| `get_jwt_service` | Issue and check JWTs. `None` without the settings |
| `get_access_policy` | Roles and [permissions](roles.md) |

## Test your routes

Replace the dependency to test a route without a database. Install the tools with
`uv add --dev pytest httpx2` and start the tests with `uv run python -m pytest`:

```python
from appkit_auth.fastapi import require_session
from appkit_auth.users import User
from fastapi.testclient import TestClient

from demo.main import app


def test_notes() -> None:
    user = User(user_id=1, name="Ada", email="ada@example.com", is_verified=True)
    app.dependency_overrides[require_session] = lambda: user
    assert TestClient(app).get("/api/notes").json() == ["First note of Ada"]
```

`require_role` and `require_permission` use `require_session`, so this works for them
too. For `RequiredAdmin` replace `require_admin`, and for `CurrentSession` replace
`current_session`.
