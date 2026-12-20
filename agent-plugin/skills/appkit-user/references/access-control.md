# Access control in a Reflex app

## Contents

- [UI gates and handler decorators](#ui-gates-and-handler-decorators)
- [Current user, roles and permissions in a handler](#current-user-roles-and-permissions-in-a-handler)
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
            fallback=mn.text("Please sign in"),
        ),
    )
```

- UI gates hide markup; they are not authorization. Every handler or REST route
  that reads or writes protected data checks on the server.
- Both decorators check the session in the database on every call. They only
  guard `async` handlers; on a synchronous one they raise `TypeError` at import.
  Handlers with arguments, e.g. `async def archive(self, item_id: int)`, work too.
- `requires_role` looks only at the roles. An admin without the role doesn't see
  the content.

## Current user, roles and permissions in a handler

There is no decorator for a role or a permission. Guard the handler with
`@is_authenticated`, which also refreshes `UserSession.user`, then ask the policy that
declares the [roles of the app](fastapi.md#roles-and-permissions):

```python
# app/drafts.py
from typing import Any

import reflex as rx
from appkit_auth.wiring import get_access_policy
from appkit_user.authentication.decorators import is_authenticated
from appkit_user.authentication.states import UserSession


class DraftState(rx.State):
    published_by: int = 0

    @rx.event
    @is_authenticated
    async def publish(self) -> Any:
        session = await self.get_state(UserSession)
        user = session.user
        if not get_access_policy().allows(user, "report:write"):
            return rx.toast.error("You may not publish reports")
        self.published_by = user.user_id  # never take the id from the client
```

Administrators hold every declared permission, but no role they weren't given: `requires_role`
and `require_role` refuse an admin without the role. To show a button to everyone who may
use it, set a state var from the same `allows` check in `on_load` and use `rx.cond`.
Import the module with the roles in `app.py`, or nobody holds one. An app without permissions checks
`user.is_admin or "editor" in user.roles` instead.

## REST routes

`RequiredSession` reads the session cookie and gives the route the signed-in user.
It answers 401 without a valid session and 403 while the user waits for approval, or if
a page of an unknown origin writes with the cookie (`trusted_origins`). More dependencies,
also for permissions: [fastapi.md](fastapi.md#protect-routes).
The page guard lets every path below `/api` pass, so a route without
`RequiredSession` is open to everyone.

```python
# app/api.py
from appkit_auth.fastapi import RequiredAdmin, RequiredSession
from fastapi import APIRouter

router = APIRouter()


@router.get("/api/me")
async def me(user: RequiredSession) -> dict[str, str]:
    return {"name": user.name}


@router.delete("/api/reports/{report_id}", status_code=204)
async def delete_report(report_id: int, admin: RequiredAdmin) -> None: ...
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
(`UserState.approve_user` / `UserService.approve`); an OAuth login never sets
`is_verified` itself. Active admins get an email per new pending user.

`is_pending_approval(user)` (`appkit_auth.users`) and `is_route_allowed_for_pending(path)`
(`appkit_user.authentication.route_access`) are the shared checks:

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

To approve in code, use the service instead of setting `is_verified`. It also
gives the user the default role:

```python
# app/approve.py
from appkit_auth.users import UserNotFoundError
from appkit_auth.wiring import get_user_service


async def approve(user_id: int) -> bool:
    try:
        await get_user_service().approve(user_id)
    except UserNotFoundError:
        return False
    return True
```

## Mistakes to avoid

| Mistake | Do instead |
| --- | --- |
| UI gate (`requires_admin`) or `admin_only=True` as the only check | `@requires_admin` / `RequiredSession` on the server |
| Admin state without a class marker | `@admin_state` on the class, so sync setters are covered too |
| Route in `public_routes` for a page with its own handlers | Also mark those handlers public |
| Setting `is_verified=True` during login | Only admins approve (`UserService.approve`) |
