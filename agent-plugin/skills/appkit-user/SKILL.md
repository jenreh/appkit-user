---
name: appkit-user
description: >
  appkit-user and appkit-auth usage patterns for Reflex and FastAPI apps: wiring the
  session guard, REST and JWT login, SPA backends, roles and permissions,
  AuthenticationConfiguration, OAuth providers, the authenticated_page decorator,
  login, password-reset and welcome pages, admin approval of new users, auth
  decorators, role gates and public event markers, auth database tables and the
  first administrator, and path prefix handling (cookie name, app_storage_key,
  redirect URLs). Use it whenever an app adds or changes login, logout, sessions,
  users or roles, reads the signed-in user, protects a page, event handler or
  REST route, builds a FastAPI backend with a login, tests guarded code, sets up auth tables or an Alembic migration,
  adds rx.LocalStorage fields, or is served below a frontend_path, even if
  appkit-user is not named.
metadata:
  author: jens-rehpoehler
  version: "2.0"
  license: MIT
---

# appkit-user

Authentication, sessions and user management for Python apps. Two packages with the
same version:

| Package | Content |
| --- | --- |
| `appkit-auth` | Users, sessions, roles, services, FastAPI routers. No Reflex |
| `appkit-user` | States, guards, components and pages for Reflex. Installs `appkit-auth` |

This describes version 2. In version 1 everything is in `appkit_user`:
[Migrate to 2.0](https://github.com/jenreh/appkit-user/blob/main/docs/user/migration-2.0.md)
lists the new place of each import.

## Which reference to read

Read the file for the task before writing code. Each one has complete examples.

| Task | Reference |
| --- | --- |
| Wire a new app, create tables, Alembic, encryption key, first administrator, session cleanup | [`references/setup.md`](references/setup.md) |
| YAML settings, OAuth providers, email, login throttle, proxy, forced reset | [`references/configuration.md`](references/configuration.md) |
| Protected, public, admin and profile pages, layouts, login, password-reset and welcome pages | [`references/pages.md`](references/pages.md) |
| Event handlers, REST routes, current user, roles, public events, admin approval | [`references/access-control.md`](references/access-control.md) |
| API without Reflex, SPA backend, REST or JWT login, permissions, services | [`references/fastapi.md`](references/fastapi.md) |
| Links, assets, redirects, storage keys or OAuth below a `frontend_path` | [`references/path-prefix.md`](references/path-prefix.md) |
| Tests for guarded handlers, REST routes, users or a path prefix | [`references/testing.md`](references/testing.md) |

## Rules that always apply

- **The server is the security boundary.** UI gates and `admin_only` only hide
  content. Every handler or REST route that touches protected data checks on the
  server: `@is_authenticated`, `@requires_admin` or `RequiredSession`.
- **Everything is private by default.** A route or event runs without a session
  only if it is listed in `public_routes` or marked public.
- **Pages with a login use `@authenticated_page(route=..., template=...)`**, not
  `@rx.page`. The app owns the layout.
- **Browser storage keys go through `app_storage_key()`**, because apps on one
  origin share `localStorage`.
- **Routes stay app relative** in `public_routes`, `rx.redirect` and `rx.link`.
  The path prefix is added for you.
- **Don't rebuild what the package ships**: `auth_*` tables, admin seeding, key
  generation and login throttling.

## Example: a protected feature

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

| Instead of | Write |
| --- | --- |
| `@rx.page(route="/notes")` for a page with a login | `@authenticated_page(route="/notes", template=app_template)` |
| `requires_admin(...)` or `admin_only=True` as the only check | Also `@requires_admin` on the handler, `RequiredSession` on the route |
| `@is_authenticated` on a `def` handler | `async def`; a sync handler raises `TypeError` at import |
| A REST route without `RequiredSession`, because the app has a guard | `user: RequiredSession`; the page guard lets `/api` pass |
| `user_id` taken from the event or the request body | The user from `UserSession` or `RequiredSession` |
| `public_routes: [/pricing]` alone | Repeat the default routes; the list replaces them |
| `public_routes: [/knai/login]` | `/login`; routes are matched without the prefix |
| `rx.redirect(public_path("/login"))` | `rx.redirect("/login")` |
| `self.router.url.path == "/login"` | `strip_public_prefix(self.router.url.path) == "/login"` |
| `rx.LocalStorage(name="filter")` | `rx.LocalStorage(name=app_storage_key("filter"))` |
| `redirect_url: https://x/oauth/github/callback` | Leave it unset; it is derived with the prefix |
| `op.create_table("auth_users", ...)` or `op.add_column("auth_users", ...)` | Nothing; the start of the app creates and upgrades `auth_*` ([setup.md](references/setup.md#database-tables)) |
| `user_repo`, entities or own SQL on `auth_*` | `get_user_service()` from `appkit_auth.wiring` ([fastapi.md](references/fastapi.md#services)) |
| An admin account or password hash in a migration | `uv run appkit-user bootstrap-admin` |
