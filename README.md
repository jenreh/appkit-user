<div align="center">

# appkit-user

  **Authentication for FastAPI and user management for Reflex**

  ![Version](https://img.shields.io/badge/version-2.1.3-blue)
  [![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/jenreh/appkit-user/blob/main/LICENSE.md)
  [![Python](https://img.shields.io/badge/python-3.14%2B-orange)](https://www.python.org)

  [FastAPI](#appkit-auth-for-fastapi) • [Reflex](#appkit-user-for-reflex) • [User guide](https://github.com/jenreh/appkit-user/blob/main/docs/user/index.md) • [Developer guide](https://github.com/jenreh/appkit-user/blob/main/docs/developer/index.md) • [Branching](#branching)

</div>

---

This repository has two packages. Choose the one for the framework of your app:

| Your app | Package | What you get |
| --- | --- | --- |
| [FastAPI](https://fastapi.tiangolo.com), also as the backend of a single-page app | [appkit-auth](#appkit-auth-for-fastapi) | Authentication with REST routes and dependencies, without Reflex |
| [Reflex](https://reflex.dev) | [appkit-user](#appkit-user-for-reflex) | User management with pages, components and guards |

![A FastAPI app uses appkit-auth. A Reflex app uses appkit-user, which uses appkit-auth. appkit-auth stores the users and sessions in your database](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/packages.svg)

Both packages can do this:

- Login with a password, passkey, GitHub, Microsoft Entra ID or Google
- [Passkey registration and management](https://github.com/jenreh/appkit-user/blob/main/docs/user/passkeys.md) with multiple credentials per user, and sign-in with passkeys only
- Sessions in your database, which you can end at any time
- Roles and permissions, which you declare in code
- Approval of new OAuth users by an administrator
- Limits for failed logins and password reset requests
- Password reset emails through Resend or Azure Communication Services
- A command that creates the tables, the encryption key and the first administrator
- Support for several apps on one domain, each below its own path

## appkit-auth for FastAPI

- Routers for login, OAuth, passwords and the administration of users
- Dependencies that protect a route and give it the signed-in user
- A cookie for browsers, a bearer token or a JWT for other clients
- [Other apps sign in as themselves](https://github.com/jenreh/appkit-user/blob/main/docs/user/clients.md) with a client id and secret (OAuth 2.0 client credentials)
- Protection against requests from pages of other origins

![A browser sends a cookie, a script a bearer token and another client a JWT. The dependency checks it and runs your route, or answers 401 or 403](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/fastapi.svg)

```sh
uv add appkit-auth
```

```python
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from appkit_auth.fastapi import RequiredSession, auth_router, users_router
from appkit_auth.startup import user_database_lifespan
from fastapi import FastAPI


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    async with user_database_lifespan():  # creates and upgrades the tables
        yield


app = FastAPI(lifespan=lifespan)
app.include_router(auth_router, prefix="/api")
app.include_router(users_router, prefix="/api")


@app.get("/api/notes")
async def notes(user: RequiredSession) -> list[str]:
    return [f"First note of {user.name}"]
```

This is only an excerpt. [FastAPI apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/fastapi.md) has the complete app with its
settings. [Single-page apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/spa.md) explains the login from the browser.

## appkit-user for Reflex

- Ready-made pages for login, password reset and new users
- A user table for administrators, and a user profile
- Guards for page loads, event handlers and REST routes
- The REST routes and services of appkit-auth, which is installed too

![The browser loads pages, sends events and calls REST routes. Each way has its own guard, and all guards check the session in the database](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/overview.svg)

```sh
uv add appkit-user
```

Add the settings to `configuration/config.yaml`:

```yaml
app:
  database:
    encryption_key: secret:app-db-encryption-key
  authentication:
    server_url: http://localhost
    server_port: 3000
```

Create the encryption key, the tables and the first administrator:

```sh
uv run appkit-auth init-db-key
uv run appkit-auth init-db
uv run appkit-auth bootstrap-admin
```

Add the login page, a protected page and the guards to your app:

```python
import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication import add_session_guard, install_session_filter
from appkit_user.authentication.states import UserSession
from appkit_user.authentication.templates import authenticated_page
from appkit_user.user_management.pages import create_login_page

create_login_page(rx.page)


@authenticated_page(route="/", title="Home")
def home() -> rx.Component:
    return mn.title("Hello ", UserSession.user.name)


app = rx.App(api_transformer=add_session_guard)
install_session_filter(app)
```

This is only an excerpt. [Reflex apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/reflex.md) has the complete app with all files.

> [!NOTE]
> The texts of the pages, components and emails are in German.

## Examples

Two small apps show the packages in use. Each has an SQLite database with dummy data, and a
page with diagrams that explains how it works.

- [fastapi-notes](https://github.com/jenreh/appkit-user/blob/main/docs/examples/fastapi.md) is a FastAPI app with a JavaScript frontend that needs a login.
- [reflex-notes](https://github.com/jenreh/appkit-user/blob/main/docs/examples/reflex.md) is a Reflex app with roles and a user administration.

## Agent skill

This repository is a plugin marketplace with one plugin, `appkit-user`, which teaches
coding agents how to use the package. The plugin lives in `agent-plugin/` and follows the
[Agent Plugins](https://agent-plugins.org) standard. In Claude Code:

```text
/plugin marketplace add jenreh/appkit-user
/plugin install appkit-user@appkit-user
```

## Documentation

- [FastAPI apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/fastapi.md) is the guide for appkit-auth.
- [Reflex apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/reflex.md) is the guide for appkit-user.
- The [user guide](https://github.com/jenreh/appkit-user/blob/main/docs/user/index.md) lists all pages, e.g. about the configuration, OAuth, emails and testing.
- [Migrate to 2.0](https://github.com/jenreh/appkit-user/blob/main/docs/user/migration-2.0.md) lists what to change in an app that uses an earlier version.
- The [examples](https://github.com/jenreh/appkit-user/blob/main/docs/examples/index.md) are two finished apps that you can start.
- The [developer guide](https://github.com/jenreh/appkit-user/blob/main/docs/developer/index.md) covers the checkout, the architecture and releases.

## Security

See [SECURITY.md](https://github.com/jenreh/appkit-user/blob/main/SECURITY.md) for the secure defaults and the checklist to go through before a deployment.

## Branching

See [BRANCHING.md](https://github.com/jenreh/appkit-user/blob/main/BRANCHING.md) for the repository branch naming policy.
