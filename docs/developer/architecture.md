# Architecture

This repository has two packages, which are always released together with the same version.

![appkit-user has the pages, components, states and guards. appkit-auth has the FastAPI routers, the command line, the services and the repositories. appkit-user, the routers and the command line call the services](../diagrams/modules.svg)

| Package | Content |
| --- | --- |
| `appkit-auth` | Everything that works without Reflex, with an adapter for FastAPI |
| `appkit-user` | Reflex states, guards, components and pages |

## appkit-auth

The code is divided by topic. Each topic has the same layers.

| Module | Responsibility |
| --- | --- |
| `users` | Users, their administration and approval |
| `sessions` | Creates, checks and ends sessions |
| `passwords` | Password rules, resets and changes |
| `login` | Login with a password, and the limit for failed logins |
| `oauth` | Login with an OAuth provider |
| `passkeys` | WebAuthn registration, login and credential management |
| `access` | Roles and their permissions |
| `tokens` | JWTs and refresh tokens |
| `clients` | Apps that sign in without a user |
| `mail` | Sends emails |
| `database` | Tables and their revisions |
| `unit_of_work` | One transaction with all repositories |
| `wiring` | Builds the services from the settings |
| `fastapi` | Routers and dependencies |
| `startup`, `cleanup`, `bootstrap`, `cli` | Upgrade at the start, cleanup job, first administrator, command line |
| `configuration`, `public_path` | Settings, addresses below a path prefix |

| File in a topic | Responsibility |
| --- | --- |
| `domain.py` | Types and rules without access to the database or the network |
| `services.py` | One method for each thing that a caller can do. It owns the transaction |
| `repositories.py`, `adapters.py`, `provider.py` | Access to the database and to other systems |

A service says in a `Protocol` what it needs, and gets it in its constructor. So it knows
neither SQLAlchemy nor FastAPI nor Reflex, and a test can pass a replacement.

Services return `User` objects and results such as `LoginOutcome`, never entities. The
caller decides what a result means. `fastapi` turns it into a status code, and the states
turn it into a message or a redirect.

All entities are in `database`, because they refer to each other and share one chain of
revisions.

## appkit-user

| Module | Responsibility |
| --- | --- |
| `configuration` | The settings of appkit-auth and the ones for Reflex |
| `authentication/session_filter` | Event guard |
| `authentication/http_guard` | Page guard |
| `authentication/route_access` | Decides which routes are public |
| `authentication/decorators` | `is_authenticated` and `requires_admin` for handlers |
| `authentication/access` | Markers for public and admin states |
| `authentication/states` | `LoginState` and `UserSession` |
| `authentication/components`, `templates`, `pages` | Forms, `authenticated_page`, OAuth callback pages |
| `user_management` | User table, user profile and page functions |
| `testing` | Test helper for apps with a path prefix |

The command line is a third adapter next to FastAPI and Reflex, in `appkit_auth/cli`.
`cli/admin.py` checks the session of an administrator before it calls a service. Only
`login` and `logout` run without one.

States hold the variables of a page, call a service and show its result. They contain no
rules and no database access.

The import of `appkit_user` tells appkit-auth to read the path prefix from the Reflex
settings.

## Import rules

`task lint` and CI check these rules with
[import-linter](https://import-linter.readthedocs.io). They are in the `pyproject.toml` in
the top folder.

- appkit-auth never imports Reflex, `appkit_mantine`, `appkit_ui` or `appkit_user`.
- The topics import each other in one direction, e.g. `login` may import `users`, but
  `users` not `login`.
- `domain.py` and `services.py` import no framework and no database.
- Routers and states use the services and not the repositories.

If a rule fails, change the import and not the rule. A CI job also installs only
appkit-auth and runs its tests without Reflex.

## One check for all guards

`SessionValidator` is the only place that decides whether a session is valid. The
guards differ only in what they do with the answer. If the database can't be
reached, the validator reports an error and every guard refuses the request.

The event guard decides by the handler that an event wants to run. It does not
trust the address of the page, because the browser sends that address and can
change it.

The event guard remembers a valid session for at most
`session_monitor_interval_seconds`. The decorators ask the database on every call.

## Database revisions

`init_user_database` in `schema.py` is the only upgrade routine. It runs in one
transaction and behind a lock, so a failed upgrade changes nothing.

The entities describe the newest schema, and a new database is created from them.
The revisions in `appkit_auth/database/migrations/versions` run only on existing
databases. To change a table:

1. Change the entity.
2. Add a file `rev_<number>_<name>.py` with the next number as `revision` and the
   previous one as `down_revision`.
3. Write `upgrade()` by hand, for SQLite and PostgreSQL. A `downgrade()` is not
   needed.

Check in the revision whether the change is there already. Apps may have a database
in which `create_user_tables` created only some of the tables. Those follow the
entities, although the database has no record yet.

A test compares an upgraded database with a new one and fails if you forget one of
the steps. Never change `rev_0001_initial_schema.py`. Databases without a record are
compared with it.

## Import order

`authentication/states` reads the settings when it is imported, because the names
of the cookie and of the storage keys are part of the Reflex state class. An app
therefore has to register `AuthenticationConfiguration` first.

`authentication` imports its exports on first use. You can import `appkit_auth` and
`appkit_user.configuration` at any time.

## JWTs and sessions

A refresh token is a row in `auth_sessions`, like a session. Its text starts with `rt.`,
and the session check refuses such a token. So everything that ends the sessions of a user
also ends the refresh tokens.

An access token is checked without the database. Routes for administrators and the
password change ask the database nevertheless, because a lost right has to count there at
once.

A client app has no row in `auth_sessions`. Its token names no user and has no `sid`, so
the check of a user token refuses it, and the check of a client token refuses a user
token. Only `require_client` and `require_caller` accept it.

## Assets

The wheel of appkit-auth contains the email templates. The logos and the icons of the
OAuth buttons are in no wheel, so the app has to supply them.

## Passkeys

The [passkey guide](../user/passkeys.md#registration-in-this-implementation) shows
registration and login as BPMN diagrams. Both adapters call `PasskeyService`.

An account that signs in with passkeys only has `passkey_only` set and no password
hash. So the password login needs no extra check. Every path that sets a password
clears the flag, except the reset link, which refuses such an account.
Its library adapter verifies WebAuthn responses and its repository consumes
challenges atomically before verification. Profile operations validate the
current session and restrict changes to its owner.
