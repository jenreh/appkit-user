<div align="center">

# appkit-auth

  **Login, sessions, roles and user management for FastAPI apps**

  ![Version](https://img.shields.io/badge/version-1.24.0-blue)
  [![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/jenreh/appkit-user/blob/main/LICENSE.md)
  [![Python](https://img.shields.io/badge/python-3.14%2B-orange)](https://www.python.org)

  [Quick start](#quick-start) • [FastAPI apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/fastapi.md) • [Single-page apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/spa.md) • [Roles and permissions](https://github.com/jenreh/appkit-user/blob/main/docs/user/roles.md)

</div>

---

## Features

- Login with a password, or with GitHub, Microsoft Entra ID or Google
- Sessions in your database, with a cookie for browsers or a bearer token for other clients
- JWT access tokens with a refresh token, if you need them
- Roles and permissions, which you declare in code and check in your routes
- Routers for login, password reset, OAuth and the administration of users
- Protection against requests from pages of other origins, and a limit for failed logins
- Password reset emails through Resend or Azure Communication Services
- The `appkit-auth` command, which creates the tables, the encryption key and the first administrator

It does not need [Reflex](https://reflex.dev). For a Reflex app use
[appkit-user](https://pypi.org/project/appkit-user/), which adds pages, components and
guards.

## Quick start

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

This is only an excerpt.
[FastAPI apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/fastapi.md) has
the complete app with its settings.

> [!NOTE]
> The texts of the emails are in German. You can use your own templates.

## Security

See [SECURITY.md](https://github.com/jenreh/appkit-user/blob/main/SECURITY.md) for the
secure defaults and the checklist to go through before a deployment.
