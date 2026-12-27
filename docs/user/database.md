# Database

appkit-auth stores its data in the database that you configure for
[appkit-commons](https://github.com/jenreh/appkit-commons/blob/main/docs/user/database.md).
You need an asynchronous driver, e.g. `psycopg` for PostgreSQL or `aiosqlite`
for SQLite.

| Table | Content |
| --- | --- |
| `auth_users` | Users, their password hash and their roles |
| `auth_sessions` | Active sessions, and refresh tokens of [JWTs](fastapi.md#jwt) |
| `auth_oauth_accounts` | Linked OAuth accounts |
| `auth_oauth_states` | OAuth logins in progress |
| `auth_password_reset_tokens` | Open reset links |
| `auth_password_reset_requests` | Reset requests, to limit them |
| `auth_password_history` | Earlier password hashes |
| `auth_login_throttle` | Failed logins, to limit them |
| `auth_schema_version` | Revision of the tables above |

## Create and upgrade the tables

In a Reflex app you have nothing to do. When the app starts, `install_session_filter(app)`
creates the tables, or upgrades them to the installed version. A FastAPI app does the same
with [`user_database_lifespan`](fastapi.md#3-write-the-app). The app answers requests only
after that. If the upgrade fails, nothing is changed and the
app does not start.

![At the start the app compares the database with its revision. Outdated tables are upgraded in one transaction if auto_migrate is on. If it is off or the upgrade fails, the app does not start](../diagrams/database-upgrade.svg)

You can run the same upgrade by hand, for example before you create the first
administrator:

```sh
uv run appkit-auth init-db
```

Without Reflex, the command is called `appkit-auth`.

Several processes can start at the same time. One of them upgrades the tables,
and the others wait.

> [!IMPORTANT]
> The database user of the app needs the right to create and change tables. If it
> must not have this right, [turn the upgrade off](#upgrade-in-the-deployment).

Register your own lifespan tasks after `install_session_filter(app)` if they use
these tables, because Reflex runs the tasks in the order of their registration.

### Tables from an earlier version

Tables that were created before appkit-user recorded revisions are compared with
the expected ones at the first start:

| Found | What happens |
| --- | --- |
| Everything matches | The revision is recorded |
| A table, a column or an index is missing | It is added and logged |
| A small difference, e.g. a shorter text column or a missing `ON DELETE` rule | It is logged as a warning and stays |
| A wrong column type, or a missing required column without a default | Nothing is changed. The app lists the differences and does not start |

Your own columns and indexes in these tables are kept. SQLite can't add a missing
`created`, `updated`, `last_login` or `changed_at` column, so the app does not
start in that case either.

The comparison sees only the structure. If an earlier version stored session IDs
without hashing them, these users have to log in again.

### Upgrade in the deployment

Turn the upgrade at the start off:

```yaml
app:
  authentication:
    auto_migrate: false
```

Then run `uv run appkit-auth init-db` in every deployment, with a database user
that may change tables. The app still checks the tables when it starts, and it does
not start if they are out of date.

### Go back to an earlier version

Tables are never downgraded. An appkit-user version that does not know the recorded
revision refuses to start, so restore a backup of the database or install the newer
version again.

## Use Alembic in your app

Your own revisions and the ones of appkit-user don't affect each other. appkit-user
uses `auth_schema_version`, and your app uses `alembic_version`.

Pass both filters to Alembic in your `env.py`. `is_app_name` skips the auth tables
before reflection, avoiding PostgreSQL SERIAL sequence messages and unnecessary
database queries. `is_app_object` also excludes auth tables in your metadata, so
`alembic revision --autogenerate` does not propose changes to them:

```python
from appkit_auth.database import is_app_name, is_app_object

context.configure(
    connection=connection,
    target_metadata=target_metadata,
    include_name=is_app_name,
    include_object=is_app_object,
)
```

If you already have an `include_name` or `include_object` function, return `False`
from it when the corresponding AppKit filter does. Both filters exclude only the
tables owned by appkit-auth, including `auth_schema_version`. They leave your
app's tables and Alembic logging unchanged. Using only `is_app_object` still
excludes auth tables from generated revisions, but reflects them first.

### Tables with a foreign key to auth_users

`alembic upgrade` needs `auth_users` before it can create a table that refers to
it. Create the tables in a revision that runs earlier:

```python
from alembic import op
from appkit_auth.database import create_user_tables, drop_user_tables


def upgrade() -> None:
    create_user_tables(op.get_bind())


def downgrade() -> None:
    drop_user_tables(op.get_bind())
```

`create_user_tables` creates only missing tables and never changes one. If you have
this revision already, keep it as it is.

> [!CAUTION]
> `drop_user_tables` deletes all users and their data. It fails while tables of
> your app still refer to `auth_users`.

### Revisions that create auth tables themselves

Some apps have older revisions that create `auth_*` tables with `op.create_table`.
Keep them, and run `alembic upgrade head` before the app starts. Otherwise
appkit-user creates the tables first, and your revisions fail because the tables
exist.

## Encryption key

Encrypted columns use the key from the database settings:

```yaml
app:
  database:
    encryption_key: secret:app-db-encryption-key
```

`uv run appkit-auth init-db-key` writes a new key to `.env`. It keeps an existing
key. In production, store the key in your
[secret store](https://github.com/jenreh/appkit-commons/blob/main/docs/user/secrets.md)
and keep a backup.

## First administrator

There is no default account. Set the secrets `app-admin-email` and
`app-admin-password`, then run `uv run appkit-auth bootstrap-admin`. It creates
the administrator only if there is no active one, so it can run on every
deployment. The password has to be changed at the first login.
