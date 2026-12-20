# Access control

## Contents

- [UI gates and handler decorators](#ui-gates-and-handler-decorators)
- [Current user and roles in a handler](#current-user-and-roles-in-a-handler)
- [REST routes](#rest-routes)
- [Event access markers](#event-access-markers-appkit_userauthenticationaccess)
- [Admin approval of new users](#admin-approval-of-new-users)
- [Mistakes to avoid](#mistakes-to-avoid)

## UI gates and handler decorators

```python
# app/reports.py
from collections.abc import AsyncGenerator
from typing import Any

import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication import decorators as auth
from appkit_user.authentication.components import (
    requires_admin,
    requires_authenticated,
    requires_role,
)


class ReportState(rx.State):
    @rx.event
    @auth.is_authenticated  # no session: redirect to login
    async def save(self) -> AsyncGenerator[Any]:
        yield rx.toast.info("Saved")

    @rx.event
    @auth.requires_admin  # same name as the UI gate, so import the module
    async def purge(self) -> AsyncGenerator[Any]:
        yield rx.toast.info("Deleted")


def report_actions() -> rx.Component:
    return mn.group(
        requires_admin(mn.button("Delete all", on_click=ReportState.purge)),
        requires_role(mn.text("For editors"), role="editor"),
        requires_authenticated(
            mn.button("Save", on_click=ReportState.save),
            fallback=mn.text("Please sign in"),  # always pass it, see below
        ),
    )
```

- UI gates hide markup; they are not authorization. Every handler or REST route
  that reads or writes protected data checks on the server.
- Both decorators check the session in the database on every call. They only
  guard `async` handlers; on a synchronous one they raise `TypeError` at import.
- `requires_authenticated` without `fallback` raises `ChildrenTypeError` when the
  page is built.
- `requires_role` looks only at the roles. An admin without the role doesn't see
  the content.

## Current user and roles in a handler

There is no role decorator. Guard the handler with `@is_authenticated`, which also
refreshes `UserSession.user`, then check the role:

```python
# app/drafts.py
from typing import Any

import reflex as rx
from appkit_user.authentication.decorators import is_authenticated
from appkit_user.authentication.states import UserSession


class DraftState(rx.State):
    published_by: int = 0

    @rx.event
    @is_authenticated
    async def publish(self) -> Any:
        session = await self.get_state(UserSession)
        user = session.user
        if not (user.is_admin or "editor" in user.roles):
            return rx.toast.error("You need the editor role")
        self.published_by = user.user_id  # never take the id from the client
```

## REST routes

`RequiredSession` reads the session cookie and gives the route the signed-in user.
It answers 401 without a valid session and 403 while the user waits for approval.
The page guard lets every path below `/api` pass, so a route without
`RequiredSession` is open to everyone.

```python
# app/api.py
from typing import Annotated

from appkit_user.authentication import RequiredSession
from appkit_user.authentication.backend.models import User
from fastapi import APIRouter, Depends, HTTPException

router = APIRouter()


@router.get("/api/me")
async def me(user: RequiredSession) -> dict[str, str]:
    return {"name": user.name}


def require_admin_user(user: RequiredSession) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admins only")
    return user


@router.delete("/api/reports/{report_id}", status_code=204)
async def delete_report(
    report_id: int, admin: Annotated[User, Depends(require_admin_user)]
) -> None: ...
```

## Event access markers (`appkit_user.authentication.access`)

`SessionFilter` decides by the handler an event targets. The page path comes
from the client and can be faked, so it never opens a handler.

```python
# app/access_examples.py
from collections.abc import AsyncGenerator
from typing import Any

import reflex as rx
from appkit_user.authentication import decorators as auth
from appkit_user.authentication.access import admin_state, public_event, public_state


@admin_state  # only admins run any handler of it or its substates
class ReportAdminState(rx.State):
    @rx.event
    @auth.requires_admin  # still guard every async handler
    async def delete_report(self, report_id: int) -> AsyncGenerator[Any]:
        yield rx.toast.info("Deleted")


class LandingState(rx.State):
    email: str = ""

    @rx.event
    @public_event  # runs without a session, e.g. on a public landing page
    def set_email(self, value: str) -> None:
        self.email = value


@public_state  # every handler public; only for states that read no data
class FaqState(rx.State):
    open_item: str = ""

    @rx.event
    def toggle(self, item: str) -> None:
        self.open_item = "" if self.open_item == item else item
```

- Put markers below `@rx.event`.
- `@public_state` doesn't cover substates, `@admin_state` does.
- A complete public page: [pages.md](pages.md#public-page-with-its-own-handlers).
- A state that cannot import appkit-user goes into `public_states` instead
  (`- my_app.pages.landing.*`). appkit_mantine states are public built in.
- A non-public event on a public route is dropped without a redirect and
  logged as a warning. That warning names the handler to mark.
- `session_filter_state: false` restores the old route check; then only the
  decorators protect events sent with a faked path.

## Admin approval of new users

With `require_admin_approval` on, new OAuth users are created with
`is_verified=False` and no roles. Only an admin verifies them
(`UserState.approve_user` / `user_repo.approve`); an OAuth login never sets
`is_verified` itself. Active admins get an email per new pending user
(`schedule_pending_user_notification`).

`is_pending_approval(user)` and `is_route_allowed_for_pending(path)`
(`appkit_user.authentication.session_validation`) are the shared checks:

| Caller | Pending user gets |
| --- | --- |
| `SessionFilter` and the page guard | redirect to `welcome_route` |
| `require_session` | 403 |
| `@is_authenticated` | redirect to `welcome_route` |
| `@requires_admin` | denial |

Register the welcome page
([pages.md](pages.md#login-password-reset-and-welcome-pages)) or set
`require_admin_approval: false`. Turn it off only if everyone in the user directory
may enter, e.g. with your own `tenant_id`.

To approve in code, use the repository instead of setting `is_verified`. It also
gives the user the default role:

```python
# app/approve.py
from appkit_commons.database.session import get_asyncdb_session
from appkit_user.authentication.backend.database.user_repository import user_repo


async def approve(user_id: int) -> bool:
    async with get_asyncdb_session() as session:
        return await user_repo.approve(session, user_id) is not None
```

## Mistakes to avoid

| Mistake | Do instead |
| --- | --- |
| UI gate (`requires_admin`) or `admin_only=True` as the only check | `@requires_admin` / `RequiredSession` on the server |
| Admin state without a class marker | `@admin_state` on the class, so sync setters are covered too |
| Route in `public_routes` for a page with its own handlers | Also mark those handlers public |
| Setting `is_verified=True` during login | Only admins approve (`user_repo.approve`) |
