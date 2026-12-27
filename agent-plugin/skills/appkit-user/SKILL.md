---
name: appkit-user
description: >
  Login, passkeys, sessions, roles and user management with appkit-auth (FastAPI) and
  appkit-user (Reflex): session guard, REST, JWT and OAuth login, SPA backends,
  permissions, authentication settings, authenticated_page, login, password-reset and
  welcome pages, admin approval, auth decorators, auth database tables, the first
  administrator, path prefixes, the appkit-auth command line, and the move from
  appkit-user 1.x to 2.0. Use it whenever an app adds or changes login, logout,
  sessions, users or roles, reads the signed-in user, protects a page, event handler
  or REST route, builds a FastAPI backend with a login, tests guarded code, sets up
  auth tables or an Alembic migration, adds rx.LocalStorage fields, is served below a
  frontend_path, or fails on an import from appkit_user, even if no package is named.
  Use it too when the user asks to list, create, approve, deactivate or delete users
  of such an app, or to give or take roles.
metadata:
  author: jens-rehpoehler
  version: "2.0"
  license: MIT
---

# appkit-user

Authentication, sessions and user management for Python apps, in two packages with the
same version. The framework of the app decides which one it needs:

| App | Install | Import from | Start with |
| --- | --- | --- | --- |
| FastAPI, also as the backend of an SPA | `uv add appkit-auth` | `appkit_auth` | [`references/fastapi.md`](references/fastapi.md) |
| Reflex | `uv add appkit-user`, which brings `appkit-auth` along | Both, see below | [`references/setup.md`](references/setup.md) |

`appkit_auth` has everything that works without Reflex: users, sessions, roles, services,
tables, REST dependencies and routers. `appkit_user` has only what needs Reflex: states,
guards, decorators, components and pages. So a Reflex app imports `RequiredSession` from
`appkit_auth.fastapi` and `UserSession` from `appkit_user.authentication.states`.

This describes version 2, which needs Python 3.14. In version 1 everything was in
`appkit_user`. If the installed version is 1.x, or code imports
`appkit_user.authentication.backend`, `user_repo` or `appkit_commons.public_path`, read
[`references/migration.md`](references/migration.md) first.

## Which reference to read

Read the file for the task before writing code. Each one has complete examples.

| Task | App | Reference |
| --- | --- | --- |
| New API, SPA backend, REST or JWT login, routers, services | FastAPI | [`references/fastapi.md`](references/fastapi.md) |
| New app, layouts, wiring of the guards | Reflex | [`references/setup.md`](references/setup.md) |
| Protected, public, admin and profile pages, login, password-reset and welcome pages | Reflex | [`references/pages.md`](references/pages.md) |
| Event handlers, own REST routes, current user, public events, admin approval | Reflex | [`references/access-control.md`](references/access-control.md) |
| Another app calls the API without a user (client credentials) | Both | [`references/fastapi.md`](references/fastapi.md#apps-without-a-user) |
| Declare roles and permissions | Both | [`references/fastapi.md`](references/fastapi.md#roles-and-permissions) |
| Tables, Alembic, encryption key, first administrator, session cleanup | Both | [`references/setup.md`](references/setup.md#database-tables) |
| Passkey login, enrollment, profile management or WebAuthn | Both | [`references/passkeys.md`](references/passkeys.md) |
| YAML settings, OAuth providers, email, login throttle, proxy | Both | [`references/configuration.md`](references/configuration.md) |
| Links, redirects, cookie name, storage keys or OAuth below a path prefix | Both | [`references/path-prefix.md`](references/path-prefix.md) |
| Tests for guarded handlers, REST routes, services or a path prefix | Both | [`references/testing.md`](references/testing.md) |
| Find, create, change, approve or delete users, give or take roles, from the shell | Both | [`references/cli.md`](references/cli.md) |
| Upgrade an app from 1.x to 2.0 | Reflex | [`references/migration.md`](references/migration.md) |

## Rules that always apply

- **The server is the security boundary.** Every REST route or event handler that touches
  protected data checks on the server. What the UI hides is not protected.
- **Take the user from the session**, never an id from the request or the event.
- **Rules about users are in services.** Call `get_user_service()` and the other functions
  of `appkit_auth.wiring`. Repositories and entities are internal, and writing to `auth_*`
  with SQL skips the password rules and leaves old sessions open.
- **Don't rebuild what the packages ship**: `auth_*` tables, admin seeding, key
  generation and login throttling.

In a FastAPI app:

- **Everything is open by default.** There is no guard for the whole app, so each route or
  router needs a dependency such as `RequiredSession`.

In a Reflex app:

- **Pages and events are private by default, REST routes are not.** A page or event runs
  without a session only if it is in `public_routes` or marked public. The guard lets
  `/api` pass, so a REST route needs `RequiredSession` here too.
- **Handlers check with `@is_authenticated` or `@requires_admin`.** UI gates and
  `admin_only` only hide content.
- **Pages with a login use `@authenticated_page(route=..., template=...)`**, not
  `@rx.page`. The app owns the layout.
- **Browser storage keys go through `app_storage_key()`**, because apps on one
  origin share `localStorage`.
- **Routes stay app relative** in `public_routes`, `rx.redirect` and `rx.link`.
  The path prefix is added for you.

## Example: a protected feature in a Reflex app

The same for FastAPI: [fastapi.md](references/fastapi.md#roles-and-permissions).

A page, its data and a REST route in an app that is already wired. Each entry
point has its own check, because each one can be called without the others.

```python
# app/notes.py
from collections.abc import AsyncGenerator
from typing import Any

import appkit_mantine as mn
import reflex as rx
from appkit_auth.fastapi import RequiredSession
from appkit_user.authentication.decorators import is_authenticated
from appkit_user.authentication.states import UserSession
from appkit_user.authentication.templates import authenticated_page
from fastapi import APIRouter

from app.components.templates import app_template

router = APIRouter()


class NotesState(rx.State):
    notes: list[str] = []

    @rx.event
    @is_authenticated  # below @rx.event; the handler must be async
    async def load(self) -> AsyncGenerator[Any]:
        session = await self.get_state(UserSession)
        self.notes = [f"First note of {session.user.name}"]
        yield


@authenticated_page(
    route="/notes", title="Notes", template=app_template, on_load=NotesState.load
)
def notes_page() -> rx.Component:
    return mn.stack(rx.foreach(NotesState.notes, mn.text))


@router.get("/api/notes")
async def list_notes(user: RequiredSession) -> list[str]:
    return [f"First note of {user.name}"]
```

Import the module in `app.py` and include `router` in the app's FastAPI app
([setup.md](references/setup.md#wiring)).

## Common mistakes

In every app:

| Instead of | Write |
| --- | --- |
| A REST route without a dependency | `user: RequiredSession` |
| `user_id` taken from the event or the request body | The user from `RequiredSession` or `UserSession` |
| `op.create_table("auth_users", ...)` or `op.add_column("auth_users", ...)` | Nothing; the start of the app creates and upgrades `auth_*` ([setup.md](references/setup.md#database-tables)) |
| `user_repo`, entities or own SQL on `auth_*` | `get_user_service()` from `appkit_auth.wiring` ([fastapi.md](references/fastapi.md#services)) |
| An admin account or password hash in a migration | `uv run appkit-auth bootstrap-admin` |
| `uv run appkit-user ...` | `uv run appkit-auth ...`; version 2 has only this command |
| `redirect_url: https://x/oauth/github/callback` | Leave it unset; it is derived with the prefix |

In a Reflex app:

| Instead of | Write |
| --- | --- |
| `@rx.page(route="/notes")` for a page with a login | `@authenticated_page(route="/notes", template=app_template)` |
| `requires_admin(...)` or `admin_only=True` as the only check | Also `@requires_admin` on the handler, `RequiredAdmin` on the route |
| `@is_authenticated` on a `def` handler | `async def`; a sync handler raises `TypeError` at import |
| `public_routes: [/pricing]` alone | Repeat the default routes; the list replaces them |
| `public_routes: [/knai/login]` | `/login`; routes are matched without the prefix |
| `rx.redirect(public_path("/login"))` | `rx.redirect("/login")` |
| `self.router.url.path == "/login"` | `strip_public_prefix(self.router.url.path) == "/login"` |
| `rx.LocalStorage(name="filter")` | `rx.LocalStorage(name=app_storage_key("filter"))` |
| `auth_router` or `oauth_router` next to the Reflex login | Leave them out; both write the same cookie |
