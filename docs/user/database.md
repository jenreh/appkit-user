# Database

appkit-user stores its data in the database that you configure for
[appkit-commons](https://github.com/jenreh/appkit-commons/blob/main/docs/user/database.md).
You need an asynchronous driver, e.g. `psycopg` for PostgreSQL or `aiosqlite`
for SQLite.

| Table | Content |
| --- | --- |
| `auth_users` | Users, their password hash and their roles |
| `auth_sessions` | Active sessions |
| `auth_oauth_accounts` | Linked OAuth accounts |
| `auth_oauth_states` | OAuth logins in progress |
| `auth_password_reset_tokens` | Open reset links |
| `auth_password_reset_requests` | Reset requests, to limit them |
| `auth_password_history` | Earlier password hashes |
| `auth_login_throttle` | Failed logins, to limit them |

## Create the tables

Choose one of these ways for each database.

### Without Alembic

Run `uv run appkit-user init-db` in your project folder, or call it from your
code after the settings are registered:

```python
from appkit_user.authentication.backend.database import init_user_database

await init_user_database()
```

### With Alembic

Add one revision to your app:

```python
from alembic import op
from appkit_user.authentication.backend.database import (
    create_user_tables,
    drop_user_tables,
)


def upgrade() -> None:
    create_user_tables(op.get_bind())


def downgrade() -> None:
    drop_user_tables(op.get_bind())
```

> [!CAUTION]
> `drop_user_tables` deletes all users and their data. It fails while tables of
> your app still refer to `auth_users`.

Both ways create only the missing tables. They never change an existing table. If
a new version of appkit-user adds a column, write a migration for it. That
migration should check whether the column is missing, because a new database
already gets it from `create_user_tables`.

## Encryption key

Encrypted columns use the key from the database settings:

```yaml
app:
  database:
    encryption_key: secret:mn-db-encryption-key
```

`uv run appkit-user init-db-key` writes a new key to `.env`. It keeps an existing
key. In production, store the key in your
[secret store](https://github.com/jenreh/appkit-commons/blob/main/docs/user/secrets.md)
and keep a backup.

## First administrator

There is no default account. Set the secrets `mn-admin-email` and
`mn-admin-password`, then run `uv run appkit-user bootstrap-admin`. It creates
the administrator only if there is no active one, so it can run on every
deployment. The password has to be changed at the first login.
