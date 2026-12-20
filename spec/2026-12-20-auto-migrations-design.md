# Automatic database migrations for appkit-user

Date: 2026-12-20. Status: draft, waiting for approval.

## Why

Today `agent-plugin/skills/appkit-user/references/setup.md` offers three ways to
create the tables: `appkit-user init-db`, `await init_user_database()` and an
Alembic revision that calls `create_user_tables`. All three create missing
tables and never alter one, so every schema change is a migration that each app
writes or copies. After this change, a user bumps appkit-user, starts the app,
and the database is up to date.

## Decisions

- appkit-user ships numbered migrations and applies them when the app starts.
- A database without a migration record is compared with the expected schema
  before anything is changed.

## Non-goals

- Migrating the app's own tables.
- Downgrades.
- Removing revisions that apps already have. Their history stays as it is.

## Design

### What happens to the three ways

| Today | After |
| --- | --- |
| `init_user_database()` creates missing tables | It becomes the one upgrade routine: create, compare or migrate, as described below. The app start calls it. |
| `appkit-user init-db` | Unchanged command, now also upgrades. No new command. |
| `create_user_tables(connection)` in an app revision | Same signature, still only creates missing tables. When it creates all of them, it also records the newest revision. |
| `drop_user_tables(connection)` | Also drops the record. |

Apps that already have a `create_user_tables` revision keep it and change
nothing in it. `alembic upgrade --sql` writes the record along with the tables.

### Migrations

- Alembic becomes a runtime dependency.
- Revisions live inside the `appkit_user` package and are part of the wheel.
- The record of applied revisions is kept in `auth_schema_version`, separate from
  the app's `alembic_version`.
- Revision 1 is the current schema, written out explicitly, so that it stays
  fixed when the entities change later.
- A new database is created from the entities by `create_user_tables`, as today,
  and recorded at the newest revision. Revisions only run on existing databases.
- A test fails when an upgraded database differs from a newly created one.

### When they run

- `install_session_filter(app)`, which every app already calls, registers a
  Reflex lifespan task. No app code changes to switch this on.
- A setting turns it off. With it off, the app refuses to start on an outdated
  schema.
- `appkit-user init-db` runs the same upgrade by hand.
- A lock lets only one process migrate: an advisory lock on PostgreSQL, a write
  transaction on SQLite. The others wait.
- A failed upgrade is rolled back and the app does not start.

### Databases without a record

| Found | Action |
| --- | --- |
| No `auth_*` tables | `create_user_tables`, which records the newest revision. |
| Matches revision 1 | Record revision 1, then run later revisions. |
| Only tables, columns or indexes are missing | Log them, add them, record revision 1. |
| Anything that would need data to be converted or dropped, e.g. a wrong column type, or a missing required column without a default | Change nothing, list the differences, do not start. |

Extra columns and indexes, and names of indexes and constraints, are ignored.
Differences that do no harm (a missing `ON DELETE` rule, a shorter string) are
logged as warnings.

A comparison cannot see data changes. A database that never hashed its session
ids keeps rows that no longer match, so those users log in again.

### What apps have to know

- The database user of the app needs the right to create and change tables. Where
  it has none, turn the setting off and run `appkit-user init-db` in the
  deployment with another user.
- Apps with Alembic autogenerate add a filter that appkit-user exports, once, to
  their `env.py`. Without it, autogenerate keeps proposing changes to `auth_*`.
- An app with its own foreign keys to `auth_users` keeps its
  `create_user_tables` revision, so that the table exists when `alembic upgrade`
  needs it.
- An app whose own revisions create `auth_*` tables must run `alembic upgrade`
  before it starts for the first time on an empty database, or those revisions
  fail.

## Tests

- SQLite and PostgreSQL.
- Each row of the table above.
- A database built by the existing appkit revisions is adopted without loss.
- Two processes starting at once.
- Requests are not served before the upgrade has finished, and a failed upgrade
  stops the start. Check how Reflex lifespan tasks behave before relying on it.

## Documentation and release

Update `docs/user/database.md`, the command line page and
`agent-plugin/skills/appkit-user/references/setup.md` (its "Behavior to know"
section changes), then
run `task skill:sync`. Release as a breaking change, because apps whose database
user cannot change tables have to act.

## Calls made while writing this

1. "If the lock is not present" is read as "if the database has no migration
   record".
2. After the comparison, missing things are added without asking. Anything else
   stops the start.
3. Alembic is the migration engine.
4. On by default, started by `install_session_filter`.
5. The release is marked as breaking.
