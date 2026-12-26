# Setting up an app

The first half wires a Reflex app. [Database tables](#database-tables) and everything
after it apply to FastAPI apps too, whose wiring is in
[fastapi.md](fastapi.md#wiring-without-reflex).

## Contents

- [Setting up an app](#setting-up-an-app)
  - [Contents](#contents)
  - [Install](#install)
  - [Settings before the first import](#settings-before-the-first-import)
  - [Layouts](#layouts)
  - [Wiring](#wiring)
  - [Database tables](#database-tables)
    - [App with Alembic](#app-with-alembic)
    - [Behavior to know](#behavior-to-know)
  - [First administrator and encryption key](#first-administrator-and-encryption-key)
  - [Session cleanup](#session-cleanup)

## Install

```bash
uv add appkit-user aiosqlite   # or psycopg instead of aiosqlite for PostgreSQL
```

Emails through Resend or Azure need an extra: `appkit-user[resend]` or
`appkit-user[azure]`. `appkit-auth` has the same extras.

## Settings before the first import

`appkit_user.authentication.states` reads its settings at import, because the
cookie and storage names are fixed there. Register them in a module that
`rxconfig.py` imports: Reflex reads that file before the app.

```yaml
# configuration/config.yaml
profile: local
app:                                 # version, name and logging are required
  version: "0.1.0"
  name: demo
  logging: logging.yaml
  database:
    type: sqlite
    url: sqlite+aiosqlite:///demo.db   # needs aiosqlite; psycopg for PostgreSQL
    encryption_key: secret:app-db-encryption-key
  authentication:
    server_url: http://localhost       # the address users see
    server_port: 3000
    email_provider:
      provider: mock                   # writes emails to the log
```

```python
# app/configuration.py
from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.registry import service_registry
from appkit_user.configuration import AuthenticationConfiguration


class AppConfig(ApplicationConfig):
    authentication: AuthenticationConfiguration


service_registry().configure(AppConfig)
```

```python
# rxconfig.py
import reflex as rx

import app.configuration  # noqa: F401  registers the settings first

config = rx.Config(app_name="app")
```

All other settings: [configuration.md](configuration.md).

## Layouts

The app owns two kinds of layout. They have different signatures:

| Layout | Signature | Used by |
| --- | --- | --- |
| Template | `(content) -> rx.Component` | `@authenticated_page(template=...)` |
| Page decorator factory | `(route, title, on_load) -> decorator` | `create_login_page` and the other page factories |

```python
# app/components/templates.py
from collections.abc import Callable
from typing import Any

import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication.components import logout_button


def app_template(content: rx.Component) -> rx.Component:
    """Layout of the signed-in pages: navbar left, content right."""
    return mn.app_shell(
        mn.app_shell.navbar(
            mn.nav_link(label="Home", href="/"),
            logout_button(),
            p="md",
        ),
        mn.app_shell.main(content),
        navbar={"width": 220, "breakpoint": "sm"},
    )


def default_layout(
    route: str | None = None,
    title: str | None = None,
    on_load: Any = None,
) -> Callable[[Callable[[], rx.Component]], rx.Component]:
    """Layout of the pages without a navbar: login, password reset, welcome."""

    def decorator(content: Callable[[], rx.Component]) -> rx.Component:
        @rx.page(route=route, title=title, on_load=on_load)
        def page() -> rx.Component:
            return rx.theme(
                rx.center(content(), min_height="100vh"), has_background=True
            )

        return page

    return decorator
```

`rx.page` itself also works as a page decorator factory, e.g.
`create_login_page(rx.page)`.

## Wiring

Two lines wire the whole guard: `add_session_guard` covers page loads in
production, `install_session_filter` covers WebSocket events. Keep both.

```python
# app/app.py
import reflex as rx
from appkit_user.authentication import add_session_guard, install_session_filter
from appkit_user.authentication.pages import (  # noqa: F401  registers routes
    github_oauth_callback_page,
)
from appkit_user.user_management.pages import (
    create_login_page,
    create_password_reset_confirm_page,
    create_password_reset_request_page,
    create_welcome_page,
)
from fastapi import FastAPI

from app.components.templates import default_layout
from app.notes import notes_page, router as notes_router  # noqa: F401
from app.pages.users import users_page  # noqa: F401  registers the page

create_login_page(default_layout)  # logo paths are app relative; prefixed internally
create_password_reset_request_page(default_layout)
create_password_reset_confirm_page(default_layout)
create_welcome_page(default_layout)  # required unless approval is off

api_app = FastAPI()
api_app.include_router(notes_router)

app = rx.App(api_transformer=[api_app, add_session_guard])
install_session_filter(app)
```

- Without own REST routes, `api_transformer=add_session_guard` is enough.
- Keep the order: each entry wraps the ones before it. Middleware that corrects
  the scheme behind a proxy goes last, so that the guard sees the real scheme.
- The page guard doesn't run in development, where Vite serves the pages. It also
  lets `/api` pass, so every REST route needs its own check
  ([access-control.md](access-control.md#rest-routes)).
- Leave out the import from `authentication.pages` if the app has no OAuth provider.
  Importing the module registers the callback routes of all providers.
- The page factories are described in
  [pages.md](pages.md#login-password-reset-and-welcome-pages).
- The login pages load `/img/appkit_logo.svg` and `/img/appkit_logo_dark.svg` from
  the app's `assets/`. The package doesn't ship them. Pass `logo=` and
  `logo_dark=` for other files.

## Database tables

Never write table definitions, migrations of `auth_*` tables, seed scripts or key
generators in the app. `install_session_filter(app)` in a Reflex app, and
`user_database_lifespan()` in a [FastAPI app](fastapi.md#wiring-without-reflex), create
the tables and upgrade them when the app starts. A failed upgrade changes nothing and stops the
start. `init-db` runs the same upgrade by hand, e.g. before `bootstrap-admin`:

```bash
uv run appkit-auth init-db-key       # app-db-encryption-key -> .env, keeps existing
uv run appkit-auth init-db           # creates or upgrades auth_* tables; repeatable
uv run appkit-auth bootstrap-admin   # after the tables exist; safe to repeat
```

In code, call `await init_user_database()`
(`appkit_auth.database`) after the service registry is
configured.

### App with Alembic

Pass both filters in `alembic/env.py`. `is_app_name` skips auth tables before
reflection, avoiding PostgreSQL SERIAL sequence messages. `is_app_object` also
excludes auth tables in the app's metadata. Without the filters, autogenerate
keeps proposing changes to `auth_*`:

```python
from appkit_auth.database import is_app_name, is_app_object

context.configure(
    connection=connection,
    target_metadata=target_metadata,
    include_name=is_app_name,
    include_object=is_app_object,
)
```

If the app already has either hook, return `False` when the corresponding AppKit
filter does. Keep both hooks: `include_name` filters only reflected objects.

Only an app with its own foreign keys to `auth_users` needs a revision, so that the
table exists when `alembic upgrade` refers to it. Importing the helpers needs no
registered configuration or encryption key.

```python
# alembic/versions/0001_appkit_user.py
from alembic import op
from appkit_auth.database import create_user_tables, drop_user_tables


def upgrade() -> None:
    create_user_tables(op.get_bind())


def downgrade() -> None:
    drop_user_tables(op.get_bind())  # deletes all users and their data
```

### Behavior to know

- The database user needs the right to create and change tables. Where it has none,
  set `authentication.auto_migrate: false` and run `init-db` in the deployment with
  another user. The app then refuses to start on outdated tables.
- Keep existing revisions that call `create_user_tables`. It creates missing tables
  and never alters one; the start of the app does the upgrade.
- If revisions of the app create `auth_*` tables with `op.create_table`, run
  `alembic upgrade head` before the app starts or `init-db` runs, or they fail.
- The applied revision is recorded in `auth_schema_version`, not in
  `alembic_version`. Never edit it.
- Tables without a record are compared first. Missing tables, columns and indexes
  are added. A wrong type or a missing required column raises `UserSchemaError`,
  which lists the differences. Fix those by hand.
- In a Reflex app, register lifespan tasks that use the tables after
  `install_session_filter(app)`.
- `alembic upgrade --sql` works; it writes all tables because it cannot check.
- `drop_user_tables` also drops tables that existed before the revision, and fails
  while app tables still reference `auth_users`.

## First administrator and encryption key

`init-db-key` writes the encryption key (above). `bootstrap-admin` reads
`app-admin-email` and `app-admin-password` and creates an admin only while no active
one exists. The password needs 12 characters with upper case, lower case, a digit
and a special character, and is changed at first login. In code:
`appkit_auth.bootstrap.bootstrap_admin()`.

```sh
# .env (keep it out of Git)
app-admin-email=<email address>
app-admin-password=<first password>
```

## Session cleanup

Expired sessions are refused, but their rows stay. `SessionCleanupService` deletes
them and stale login-throttle rows. Start it with the scheduler of appkit-commons:

```python
# app/lifespan.py
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from appkit_auth.cleanup import SessionCleanupService
from appkit_commons.scheduler import PGQueuerScheduler  # PostgreSQL, extra "pgqueuer"


@asynccontextmanager
async def lifespan() -> AsyncGenerator[None]:
    scheduler = PGQueuerScheduler()
    scheduler.add_service(SessionCleanupService(interval_minutes=30))
    await scheduler.start()
    yield
    await scheduler.shutdown()
```

In a Reflex app, register it with `app.register_lifespan_task(lifespan)`, after
`install_session_filter(app)`. In a FastAPI app, start the scheduler inside
`user_database_lifespan()` instead.
