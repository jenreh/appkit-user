# Reflex apps

The package `appkit-user` gives a [Reflex](https://reflex.dev) application a login, sessions
and a user administration. You need Python 3.14 or newer. This page takes you
from installation to a first app with a login and an admin page.

For an API without Reflex, use [`appkit-auth`](fastapi.md).

The [Reflex example](../examples/reflex.md) is a finished app with roles and a layout of its
own.

![Install, configure, write the app, create the tables and the administrator, start](../diagrams/info-quickstart-reflex.svg)

## 1. Install

Create a project and add the packages. `aiosqlite` is the driver for the SQLite
database of this example.

```sh
uv init --bare demo
cd demo
uv add appkit-user aiosqlite
```

Two features need more packages. Add them as extras, e.g.
`uv add "appkit-user[resend]"`.

| Extra | You need it for |
| --- | --- |
| `resend` | [Emails](passwords.md#send-emails) through Resend |
| `azure` | Emails through Azure Communication Services |

appkit-user builds on three packages:

- `appkit-auth` has the login, the sessions and the users. It comes from the same
  repository and always has the same version.
- [appkit-commons](https://github.com/jenreh/appkit-commons) reads the configuration and
  opens the database.
- appkit-mantine has the user interface components.

## 2. Add a configuration file

Create `configuration/config.yaml`:

```yaml
profile: local
app:
  version: "0.1.0"
  name: demo
  logging: logging.yaml
  database:
    type: sqlite
    url: sqlite+aiosqlite:///demo.db
    encryption_key: secret:app-db-encryption-key
  authentication:
    server_url: http://localhost
    server_port: 3000
    email_provider:
      provider: mock
```

`server_url` and `server_port` are the address your users see. The `mock`
provider writes emails to the log, so you don't need a mail service yet.

## 3. Load the settings

Create an empty file `demo/__init__.py`, and `demo/configuration.py`:

```python
from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.registry import service_registry
from appkit_user.configuration import AuthenticationConfiguration


class AppConfig(ApplicationConfig):
    authentication: AuthenticationConfiguration


service_registry().configure(AppConfig)
```

appkit-user reads its settings when you import it, so they have to be loaded
first. Reflex reads `rxconfig.py` before your app, which makes it the right place:

```python
import reflex as rx

import demo.configuration  # noqa: F401  loads the settings first

config = rx.Config(app_name="demo")
```

## 4. Write the app

Create `demo/demo.py`:

```python
import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication import add_session_guard, install_session_filter
from appkit_user.authentication.components import logout_button
from appkit_user.authentication.states import UserSession
from appkit_user.authentication.templates import authenticated_page
from appkit_user.user_management.components import users_table
from appkit_user.user_management.pages import (
    create_login_page,
    create_password_reset_confirm_page,
    create_password_reset_request_page,
    create_welcome_page,
)
from appkit_user.user_management.states import UserState

create_login_page(rx.page)
create_password_reset_request_page(rx.page)
create_password_reset_confirm_page(rx.page)
create_welcome_page(rx.page)


@authenticated_page(route="/", title="Home")
def home() -> rx.Component:
    return mn.stack(mn.title("Hello ", UserSession.user.name), logout_button())


@authenticated_page(
    route="/admin/users",
    title="Users",
    admin_only=True,
    on_load=UserState.load_users,
)
def users() -> rx.Component:
    return users_table()


app = rx.App(api_transformer=add_session_guard)
install_session_filter(app)
```

The last two lines switch on the [guards](access.md). Don't leave them out.

The pages show `assets/img/appkit_logo.svg` and `assets/img/appkit_logo_dark.svg`.
Add your own files with these names, or the browser shows a broken image. You can
also [pass other paths](pages.md#logos).

## 5. Create the database and the administrator

Write the email address and the first password of the administrator to `.env` in
your project folder. The password needs 12 characters with an upper case letter,
a lower case letter, a digit and a special character.

```sh
app-admin-email=<your email address>
app-admin-password=<a first password>
```

Then run the setup commands:

```sh
uv run appkit-auth init-db-key
uv run appkit-auth init-db
uv run appkit-auth bootstrap-admin
```

They create the encryption key in `.env`, the tables and the administrator. You
can run them again, because they keep what exists.

> [!WARNING]
> Keep `.env` out of Git, and back up `app-db-encryption-key`. Nobody can read the
> encrypted columns without it.

## 6. Start the app

```sh
uv run reflex run
```

Open <http://localhost:3000>. You are sent to the login page. After the first
login you have to set a new password, and then you log in with it. The user
table is at `/admin/users`.

## Next steps

- [Give the pages your own layout and logo](pages.md)
- [Protect event handlers and REST routes](access.md)
- [Let users sign in with GitHub or Microsoft](oauth.md)
- [Approve new users and give them roles](users.md)
- [Decide what a role may do](roles.md)
- [Read the checklist before you deploy](https://github.com/jenreh/appkit-user/blob/main/SECURITY.md)
