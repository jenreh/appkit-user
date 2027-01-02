<div align="center">

# appkit-auth

  **Authentication for [FastAPI](https://fastapi.tiangolo.com) apps, with login, sessions, roles and users**

  ![Version](https://img.shields.io/badge/version-2.4.0-blue)
  [![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/jenreh/appkit-user/blob/main/LICENSE.md)
  [![Python](https://img.shields.io/badge/python-3.14%2B-orange)](https://www.python.org)

  [Quick start](#quick-start) • [FastAPI apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/fastapi.md) • [Single-page apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/spa.md) • [Roles and permissions](https://github.com/jenreh/appkit-user/blob/main/docs/user/roles.md)

</div>

---

## Features

- Login with a password, passkey, GitHub, Microsoft Entra ID or Google
- [Passkey registration and management](https://github.com/jenreh/appkit-user/blob/main/docs/user/passkeys.md) with multiple credentials per user, and sign-in with passkeys only
- Sessions in your database, with a cookie for browsers or a bearer token for other clients
- JWT access tokens with a refresh token, if you need them
- [Other apps sign in as themselves](https://github.com/jenreh/appkit-user/blob/main/docs/user/clients.md) with a client id and secret (OAuth 2.0 client credentials)
- Roles and permissions, which you declare in code and check in your routes
- Routers for login, password reset, OAuth and the administration of users
- Protection against requests from pages of other origins, and a limit for failed logins
- Password reset emails through Resend or Azure Communication Services
- The `appkit-auth` command, which creates the tables, the encryption key and the first administrator, and manages users and roles

![A browser sends a cookie, a script a bearer token and another client a JWT. The dependency checks it and runs your route, or answers 401 or 403](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/fastapi.svg)

In a single-page app, the session is in a cookie that scripts can't read:

![The browser signs in and gets a cookie. It sends the cookie with each request, and the API looks up the session in the database. The app prolongs the session while the user works. The logout deletes the session and the cookie](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/spa.svg)

You declare the roles in code, and a route asks for a permission:

![Ada has the role editor with the permissions report:write and report:read. Ben has the role viewer with only report:read. So Ada may read and change a report, and Ben may only read it](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/roles.svg)

## Is your app made with Reflex?

Then use [appkit-user](https://pypi.org/project/appkit-user/). It adds pages, components and
guards for [Reflex](https://reflex.dev), and installs appkit-auth too.

![A FastAPI app uses appkit-auth. A Reflex app uses appkit-user, which uses appkit-auth. appkit-auth stores the users and sessions in your database](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/packages.svg)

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
