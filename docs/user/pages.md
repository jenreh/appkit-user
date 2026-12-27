# Pages and layouts

appkit-user has functions that create the pages every login needs. You decide how
they look and which pages of your own need a login.

> [!NOTE]
> This page is about Reflex apps and `appkit-user`. `appkit-auth` has no pages.

## Protected pages

Use `authenticated_page` instead of `rx.page` for every page that needs a login:

```python
import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication.templates import authenticated_page


def app_template(content: rx.Component) -> rx.Component:
    return mn.app_shell(
        mn.app_shell.navbar(mn.text("My app")),
        mn.app_shell.main(content),
        navbar={"width": 220, "breakpoint": "sm"},
    )


@authenticated_page(route="/reports", title="Reports", template=app_template)
def reports() -> rx.Component:
    return mn.text("Only for signed-in users")
```

| Argument | Meaning |
| --- | --- |
| `route` | Address of the page. Always set it |
| `title`, `description`, `meta` | Title and meta tags |
| `template` | Function that puts the content into your layout |
| `admin_only` | Show the content only to administrators |
| `script_tags` | Scripts to load on the page |
| `on_load` | One event handler or a list that runs when the page opens |

The decorator adds a check that runs while the page is open. It sends the user to
the login page when the session ends, and it renews the session while the user
works.

> [!WARNING]
> `admin_only` hides the content, but the `on_load` handlers still run for every
> signed-in user. Protect these handlers with
> [`requires_admin`](access.md#event-handlers) too.

## Login, password reset and welcome

| Function | Route | Page |
| --- | --- | --- |
| `create_login_page` | `/login` | Login form with the OAuth buttons |
| `create_password_reset_request_page` | `/password-reset` | Form to ask for a reset link |
| `create_password_reset_confirm_page` | `/password-reset/confirm` | Form to set a new password |
| `create_welcome_page` | `/welcome` | Message for users who wait for approval |

They are in `appkit_user.user_management.pages`. The first argument is the layout
of the page. It is a function that takes `route`, `title` and `on_load` and
returns a page decorator. `rx.page` works as it is. Write your own to add a
background or a footer:

```python
from collections.abc import Callable
from typing import Any

import reflex as rx
from appkit_user.user_management.pages import create_login_page


def public_layout(
    route: str | None = None,
    title: str | None = None,
    on_load: Any = None,
) -> Callable[[Callable[[], rx.Component]], rx.Component]:
    def decorator(content: Callable[[], rx.Component]) -> rx.Component:
        @rx.page(route=route, title=title, on_load=on_load)
        def page() -> rx.Component:
            return rx.box(content(), background="var(--gray-2)")

        return page

    return decorator


create_login_page(public_layout)
```

`create_welcome_page` also takes `content`, a function that returns your own
text. Add `logout_button()` from `appkit_user.authentication.components` to it, so
that the user can sign out.

## Apps without a user

`clients_table()` lets administrators register [apps](clients.md), choose their
permissions, create new secrets and delete them:

```python
from appkit_user.user_management.components import clients_table
from appkit_user.user_management.states import ClientState


@authenticated_page(
    route="/admin/clients",
    title="Apps",
    template=app_layout,
    admin_only=True,
    on_load=ClientState.load_clients,
)
def clients_page() -> rx.Component:
    return clients_table()
```

## Logos

The login and password pages show `/img/appkit_logo.svg` in light mode and
`/img/appkit_logo_dark.svg` in dark mode. The package does not contain these
files. Put them into `assets/img/` of your app, or pass other paths:

```python
create_login_page(public_layout, logo="/img/logo.svg", logo_dark="/img/logo_dark.svg")
```

The [emails](passwords.md#send-emails) use `/img/appkit_logo.svg` as well.

## Current user

`UserSession.user` from `appkit_user.authentication.states` is the signed-in user.
Use it in components:

```python
from appkit_user.authentication.states import UserSession

mn.text(UserSession.user.email)
```

The fields are `user_id`, `name`, `email`, `avatar_url`, `roles`, `is_active`,
`is_admin`, `is_verified` and `needs_password_reset`.

## Next steps

- [Protect handlers and routes](access.md)
- [Add the user table](users.md)
