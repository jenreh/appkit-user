# Access rules

A browser reaches a Reflex app in three ways. Each way has its own guard, and all of
them look the session up in the database.

![Page loads, events and REST routes pass different guards. Without a session, a page load goes to the login page, an event does not run and a REST route answers 401](../diagrams/access.svg)

> [!NOTE]
> This page is about Reflex apps and `appkit-user`. In a FastAPI app, each route
> [has its own dependency](fastapi.md#protect-your-routes).

| Guard | Protects | Switched on by |
| --- | --- | --- |
| Page guard | Page loads in production | `rx.App(api_transformer=add_session_guard)` |
| Event guard | Every event of every state | `install_session_filter(app)` |
| `RequiredSession` | One REST route | A parameter of the route |

```python
from appkit_user.authentication import add_session_guard, install_session_filter

app = rx.App(api_transformer=add_session_guard)
install_session_filter(app)
```

The event guard is the most important one, because a Reflex page gets its data
through events. The page guard only works when Reflex serves the pages itself, as
it does in production with one port. It does not run in development.

## Public pages

Everything needs a session unless you open it. Add the route of a public page to
`public_routes` in the [configuration](configuration.md#access).

This lets visitors load the page. Its own event handlers stay closed until you
mark them:

```python
import reflex as rx
from appkit_user.authentication.access import public_event, public_state


class NewsletterState(rx.State):
    email: str = ""

    @rx.event
    @public_event
    def set_email(self, value: str) -> None:
        self.email = value


@public_state
class FaqState(rx.State):
    """Every handler of this state runs without a session."""
```

Use `public_state` only for a state that reads no protected data. If the state
cannot import appkit-user, add its class path to `public_states`, e.g.
`my_app.pages.landing.*`.

> [!TIP]
> If nothing happens when a visitor clicks a button on a public page, look at the
> log. The guard writes a warning with the name of the handler it stopped.

## Event handlers

The event guard makes sure that there is a session. The decorators also check the
session in the database on every call, so a user who was signed out or locked is
refused at once. Use them on every handler that reads or changes protected data:

```python
from collections.abc import AsyncGenerator
from typing import Any

import reflex as rx
from appkit_user.authentication.access import admin_state
from appkit_user.authentication.decorators import is_authenticated, requires_admin


class NoteState(rx.State):
    @rx.event
    @is_authenticated
    async def save(self) -> AsyncGenerator[Any]:
        yield rx.toast.info("Saved")


@admin_state
class ReportState(rx.State):
    @rx.event
    @requires_admin
    async def delete_report(self, report_id: int) -> AsyncGenerator[Any]:
        yield rx.toast.info("Deleted")
```

- Put the decorators below `@rx.event`.
- They need an `async` handler. On another handler they raise a `TypeError` when
  you import the module.
- `admin_state` closes all handlers of a state and its substates to other users,
  including those that are not `async`.

## REST routes

Add a `RequiredSession` parameter to a FastAPI route. It is the signed-in user:

```python
from appkit_auth.fastapi import RequiredSession
from fastapi import APIRouter

router = APIRouter()


@router.get("/api/me")
async def me(user: RequiredSession) -> dict[str, str]:
    return {"name": user.name}
```

The route answers `401` without a valid session, and `403` if the user still
waits for approval. `detail.code` says [which error](fastapi.md#errors) it is.

There are more dependencies, e.g. `RequiredAdmin` for administrators and
`require_permission` for a [permission](roles.md). [FastAPI apps](fastapi.md#protect-your-routes)
lists them.

A route that changes something also refuses requests from pages of another address.
Add the address of a frontend that does not belong to the app to
[`trusted_origins`](configuration.md#address).

> [!WARNING]
> The page guard lets every path below `/api` pass. A route without
> `RequiredSession` is open to everyone.

## Parts of a page

These components show their content only to some users:

```python
import appkit_mantine as mn
from appkit_user.authentication.components import (
    requires_admin,
    requires_authenticated,
    requires_role,
)

requires_admin(mn.text("For administrators"))
requires_role(mn.text("For editors"), role="editor")
requires_authenticated(mn.text("Welcome back"), fallback=mn.text("Please sign in"))
```

Everyone else sees the `fallback`, or nothing if you leave it out. The components
only hide parts of the page and protect no data. Check the same right in the
handler or in the REST route.

> [!NOTE]
> `requires_admin` exists twice. The one in `authentication.components` is a
> component, and the one in `authentication.decorators` protects a handler.

## Next steps

- [Declare roles and permissions](roles.md)
- [Manage users](users.md)
