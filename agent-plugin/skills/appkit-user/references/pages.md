# Pages of a Reflex app

## Contents

- [`@authenticated_page`](#authenticated_page)
- [Public page with its own handlers](#public-page-with-its-own-handlers)
- [Login, password-reset and welcome pages](#login-password-reset-and-welcome-pages)

## `@authenticated_page`

Use it for every page that needs a login. It registers the route, wraps the page
in `mn.theme_wrapper`, adds the session monitor (timeout detection) and the
`admin_only` gate, and appends the `LoadingState` reset to `on_load`
(`mn.with_loading_reset`). Do not stack it on `@rx.page`.

**Always pass `template`**, the app's layout function `(content) -> rx.Component`.
`app_template` in [setup.md](setup.md#layouts) is a complete one.

### User administration

`users_table()` is the complete view: search, filter for pending users, approval,
and the dialogs to add and edit users. The app supplies the route, the layout and
the roles.

```python
# app/roles.py
from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_commons.registry import service_registry

EDITOR_ROLE = RoleDefinition(
    name="editor",
    label="Editor",
    description="Can change reports",
    group="Reports",
    permissions=frozenset({"report:read", "report:write"}),
)
ALL_ROLES = [EDITOR_ROLE]

service_registry().register(AccessPolicy(ALL_ROLES))
```

Set `authentication.roles_module: app.roles`, so that the [command line](cli.md) knows the
roles too. What the permissions do: [fastapi.md](fastapi.md#roles-and-permissions).

```python
# app/pages/users.py
import reflex as rx
from appkit_user.authentication.templates import authenticated_page
from appkit_user.user_management.components import users_table
from appkit_user.user_management.states import UserState

from app.components.templates import app_template
from app.roles import ALL_ROLES


@authenticated_page(
    route="/admin/users",  # must match user_admin_route, the link in the admin email
    title="User administration",
    template=app_template,
    admin_only=True,
    on_load=[UserState.set_available_roles(ALL_ROLES), UserState.load_users],
)
def users_page() -> rx.Component:
    return users_table()
```

A server that hosts several apps passes them instead of the roles. The dialogs then list
the apps next to the roles of the selected app (with one app: only its roles):

```python
from appkit_user.user_management.apps import AppRoles

APPS = [
    # The checkbox of the app gives access_role, which has to be one of roles.
    AppRoles(name="Notes", access_role="notes_user", roles=NOTES_ROLES),
    AppRoles(name="Polls", access_role="polls_user", roles=POLLS_ROLES),
]
# on_load=[UserState.set_available_apps(APPS), UserState.load_users]
```

For a different arrangement, the parts are in
`appkit_user.user_management.components.user`: `add_user_button`, `add_user_modal`,
`edit_user_modal`, `search_user_input`, `pending_only_switch`, `user_table_view`.
Without the two modals on the page, the buttons open nothing.

### Client apps

`clients_table()` from `appkit_user.user_management.components` manages
[apps without a user](fastapi.md#apps-without-a-user). Put it on an `admin_only` page with
`on_load=ClientState.load_clients` (`appkit_user.user_management.states`). Register the
`AccessPolicy`, or there are no permissions to choose.

### Profile page and the current user

`UserSession.user` is the signed-in user for components. Its fields are `user_id`,
`name`, `email`, `avatar_url`, `roles`, `is_active`, `is_admin`, `is_verified` and
`needs_password_reset`.

```python
# app/pages/profile.py
import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication.states import UserSession
from appkit_user.authentication.templates import authenticated_page
from appkit_user.user_management.components import user_profile_view

from app.components.templates import app_template


@authenticated_page(route="/profile", title="Profile", template=app_template)
def profile_page() -> rx.Component:
    return mn.stack(
        mn.title("Hello ", UserSession.user.name),
        user_profile_view(),  # data of the user and the form to change the password
    )
```

### Content from a package

Content from a reusable package stays free of layout and routes. The app
registers it and supplies the template:

```python
# app/pages/reports.py
from appkit_user.authentication.templates import authenticated_page
from my_feature.pages import reports_content
from my_feature.states import ReportsState

from app.components.templates import app_template

reports_page = authenticated_page(
    route="/reports",
    title="Reports",
    template=app_template,
    on_load=ReportsState.load,
)(reports_content)
```

### Arguments

| Argument | Default | Meaning |
| --- | --- | --- |
| `route` | `None` | App relative URL, without `frontend_path`. Always pass it |
| `title` | `None` | Browser tab title |
| `description` | `None` | Meta description |
| `template` | bare `mn.app_shell` | `(content) -> rx.Component` layout. Always pass it |
| `admin_only` | `False` | Non-admins see `default_fallback()` inside the template |
| `meta` | `None` | Extra meta tags, added to `default_meta` (viewport) |
| `script_tags` | `None` | Script components for the page |
| `on_load` | `None` | One handler or a list, run in order |

### Behavior to know

- Pass `route` explicitly: without it the URL comes from the decorator's inner
  function name, not from your page function.
- A page is registered only when its module is imported. Import it in `app.py`
  (`from app.pages.users import users_page  # noqa: F401`).
- `SessionFilter` gates the route before any `on_load` handler runs; an
  unauthenticated visitor never reaches the page handlers. A route listed in
  `public_routes` is not gated, so do not list a protected page there. The page
  decorator does not guard anything itself: to protect one page under a public
  glob such as `/examples/*`, add its route to `protected_routes`.
- With `session_filter_state: true` (the default), a public route only lets
  the page load. The page's own handlers need `@public_event` or
  `@public_state`, or their state in `public_states` ([access-control.md](access-control.md)).
- `admin_only` only switches the rendered content. `on_load` still runs for
  non-admins, so guard admin handlers with `@auth.requires_admin` ([access-control.md](access-control.md)).
- A page decorator written by the app, such as a splash page without a login,
  reuses `default_meta` (`appkit_user.authentication.templates`), `session_monitor()`
  and `default_fallback()` (`appkit_user.authentication.components`).

## Public page with its own handlers

A page without a login needs two things: its route in `public_routes`, so that it
loads, and a marker on each of its handlers, so that they run. With only the first
one, the page opens but its buttons do nothing.

```yaml
app:
  authentication:
    public_routes:            # replaces the default, so repeat the first four
      - /login
      - /password-reset
      - /password-reset/confirm
      - /oauth/*/callback
      - /newsletter
```

```python
# app/pages/newsletter.py
import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication.access import public_event

from app.components.templates import default_layout


class NewsletterState(rx.State):
    done: bool = False

    @rx.event
    @public_event  # below @rx.event
    def subscribe(self, form_data: dict) -> None:
        # Anyone can send this event, so treat form_data as untrusted.
        self.done = "@" in form_data.get("email", "")


@default_layout(route="/newsletter", title="Newsletter")
def newsletter_page() -> rx.Component:
    return rx.cond(
        NewsletterState.done,
        mn.text("Thank you"),
        rx.form(
            mn.text_input(name="email", label="Email"),
            mn.button("Subscribe", type="submit"),
            on_submit=NewsletterState.subscribe,
        ),
    )
```

## Login, password-reset and welcome pages

The package builds these pages; the app registers them once
([setup.md](setup.md#wiring)).

- `create_login_page`, `create_password_reset_request_page` and
  `create_password_reset_confirm_page` take the app's page decorator factory as
  their first argument. It is called as `layout(route=..., title=..., on_load=...)`
  and returns a page decorator (`PageLayout` protocol in
  `appkit_user.user_management.pages`). `logo` and `logo_dark` are app relative.
- `create_welcome_page(layout, content=None, route=None, title="Willkommen")`
  registers the page that users awaiting approval are fenced to. `content` is a
  callable that builds the body (default `welcome_pending`); `logout_button()`
  from `appkit_user.authentication.components.welcome` signs out. Its `on_load`
  sends approved users home and anonymous ones to login. The route must match
  `welcome_route`.

```python
# app/components/welcome.py
import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication.components import logout_button
from appkit_user.authentication.states import UserSession


def app_welcome() -> rx.Component:
    return mn.card(
        mn.title("Welcome, ", UserSession.user.name, order=3),
        mn.text("An administrator is checking your account."),
        logout_button("Sign out"),  # otherwise the user is stuck on this page
    )
```

```python
create_login_page(default_layout, logo="/img/logo.svg", logo_dark="/img/logo_dark.svg")
create_welcome_page(default_layout, content=app_welcome, title="Welcome")
```

## Passkeys on the profile

When `authentication.passkeys` is configured, `user_profile_view()` includes the
passkey section. Users can add, rename and delete multiple credentials. For a
custom profile, use `passkey_profile_section()` from
`appkit_user.user_management.components.passkeys`.
[passkeys.md](passkeys.md) has configuration and security rules. The fingerprint
login button is the first SSO option in the existing login form.
