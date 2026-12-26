# Upgrade an app from 1.x to 2.0

## Contents

- [What changed](#what-changed)
- [Find what to change](#find-what-to-change)
- [Imports](#imports)
- [From repositories to services](#from-repositories-to-services)
- [Database and Alembic](#database-and-alembic)
- [Command and secrets](#command-and-secrets)
- [Behavior that changed](#behavior-that-changed)
- [Check the result](#check-the-result)

## What changed

Version 2 moved everything that works without Reflex into the package `appkit-auth`. A
Reflex app still installs `appkit-user`, which brings the same version of `appkit-auth`
along. The configuration file, the database and open sessions stay valid. Pages,
components, decorators and `AuthenticationConfiguration` keep their names in `appkit_user`.

It needs Python 3.14 and appkit-commons 2.0. Set `requires-python = ">=3.14"` and the
version in `.python-version` and the Dockerfile before you upgrade the packages.

## Find what to change

The old paths are gone. An `ImportError` stops at the first one, so search for all of them
at once, also in tests, where `patch("appkit_user...")` has them as text:

```bash
grep -rnE "appkit_user\.(authentication\.(backend|session_validation|login_throttle|password_policy|http_guard|startup)|public_path|cli)|appkit_commons\.public_path|from appkit_user\.(authentication|configuration) import|_repo\b|appkit-user (init-db|bootstrap)|mn-(admin|db)-" . --include="*.py" --include="*.y*ml" --include="*.toml" --include="*.sh" --include="*.md" --include="Dockerfile*" --exclude-dir=.venv
```

Not every line has to change. The tables below say which ones do.

## Imports

| Name | 1.x, in `appkit_user` | 2.0, in `appkit_auth` |
| --- | --- | --- |
| `RequiredSession`, `require_session` | `authentication`, `authentication.http_guard` | `fastapi` |
| `SessionStatus`, `SessionValidationResult`, `SessionValidator` | `authentication`, `authentication.session_validation` | `sessions` |
| `User`, `UserCreate` | `authentication.backend.models` | `users` |
| `is_pending_approval` | `authentication.session_validation` | `users` |
| `DefaultUserRoles` | `authentication.backend.database` | `users` |
| `get_name_from_email` | `authentication.backend.database.user_repository` | `users` |
| `EMAIL_REGEX` | `authentication.backend.services.password_reset_service` | `users` |
| `PasswordResetType` | `authentication.backend.types` | `passwords` |
| `PasswordResetService`, `RequestResetOutcome`, `ConfirmResetOutcome`, `ChangePasswordOutcome` | `authentication.backend.services` | `passwords` |
| `PASSWORD_REGEX`, `MIN_PASSWORD_LENGTH` and the rest of the policy | `authentication.password_policy` | `users.password_policy` |
| `create_user_tables`, `drop_user_tables`, `init_user_database`, `UserEntity` and the other entities | `authentication.backend.database` | `database` |
| `SessionCleanupService` | `authentication.backend.services` | `cleanup` |
| `get_password_reset_service` | `authentication.backend.services` | `wiring` |
| `get_email_service`, `EmailProviderBase`, `MockEmailProvider` and the other email classes | `authentication.backend.services` | `mail.providers` |
| `generate_pkce_pair` | `authentication.backend.services` | `oauth.provider` |
| `LoginThrottle` | `authentication.login_throttle` | `login` |
| `bootstrap_admin`, `build_admin`, `BootstrapError` | `authentication.backend.services.admin_bootstrap` | `bootstrap` |
| `OAuthProvider`, `GithubOAuthConfig`, `PasswordResetConfig`, `LoginRateLimitConfig` and the other classes for OAuth, email, password reset and the login limit | `configuration` | `configuration` |
| `safe_redirect_path` | `authentication.session_validation` | `public_path` |
| `public_path`, `public_url`, `strip_public_prefix`, `public_prefix`, `app_slug` | `appkit_commons.public_path` | `public_path` |

These stay in `appkit_user`, in another module: `LOGIN_ROUTE`, `is_public_route`,
`is_route_allowed_for_pending`, `is_session_filter_enabled`, `is_state_gating_enabled`,
`public_state_patterns` and `welcome_route` move from `authentication.session_validation` to
`authentication.route_access`.

These don't change: `add_session_guard`, `install_session_filter`, `UserSession`,
`LoginState`, `app_storage_key`, the decorators, `authenticated_page`, the page factories
and `appkit_user.configuration.AuthenticationConfiguration`.

## From repositories to services

The rules for users moved from the repositories into services. A service opens its own
database session, commits it, and returns `User` objects instead of entities. So remove the
`async with get_asyncdb_session()` around the call:

```python
# app/approve_all.py
from appkit_auth.wiring import get_user_service


async def approve_all(user_ids: list[int]) -> None:
    for user_id in user_ids:
        await get_user_service().approve(user_id)
```

| 1.x | 2.0, from `appkit_auth.wiring` |
| --- | --- |
| `user_repo.find_by_id` | `get_user_service().get`. It raises `UserNotFoundError` (`appkit_auth.users`) instead of returning `None`; a route turns it into 404 |
| `user_repo.find_all_paginated` | `get_user_service().list_users` |
| `user_repo.create_new_user` | `get_user_service().create` with a `UserCreate` |
| `user_repo.update_from_model` | `get_user_service().update` with a `UserUpdate` that has only the changed fields |
| `user_repo.update_password` | `get_user_service().update` with `UserUpdate(password=...)` |
| `user_repo.approve` | `get_user_service().approve`, which returns the approved `User` |
| `user_repo.find_by_email_and_password`, `get_login_status_by_credentials`, `validate_user_for_login` | `get_login_service().authenticate` |
| `user_repo.get_or_create_oauth_user`, `resolve_oauth_user`, `OAuthService` | `get_oauth_login_service()` |
| `session_repo` | `get_session_service()` and `get_session_validator()` |
| `password_reset_token_repo`, `password_history_repo`, `password_reset_request_repo` | `get_password_reset_service()` |
| `get_login_throttle` | `get_login_service()`, which counts failed logins |
| `schedule_pending_user_notification` | `get_approval_notifier().schedule` |
| `session_cookie_name()` | `get_auth_config().effective_session_cookie_name` from `appkit_auth.configuration` |

Fields have other names than in the entities: `User.user_id` was `UserEntity.id`.
`ConfirmResetResult` is gone: `confirm_reset` returns the outcome. `PASSWORD_MISMATCH` and
`ERROR` are gone too, so compare two passwords in the form, and expect an exception if the
database fails.

## Database and Alembic

- Change the import to `from appkit_auth.database import create_user_tables,
  drop_user_tables` in **every** revision, also in old ones. Alembic imports all of them.
- Don't write a new revision. The app creates and upgrades `auth_*` itself when it starts,
  and records the revision in `auth_schema_version`. The database user needs the right to
  change tables for this, or `auto_migrate: false`
  ([setup.md](setup.md#behavior-to-know)).
- Pass `include_name=is_app_name` and `include_object=is_app_object` in `alembic/env.py`
  ([setup.md](setup.md#app-with-alembic)).

## Command and secrets

The command `appkit-user` is gone. `appkit-auth` has the same commands. Change it in
scripts, Dockerfiles and pipelines.

`bootstrap-admin` reads other secrets now: `app-admin-email` and `app-admin-password`
instead of `mn-admin-email` and `mn-admin-password`. It reads them only while no active
administrator exists, so in production it does nothing. Rename them for new installations.

**Keep the encryption key.** `init-db-key` writes `app-db-encryption-key` now, not
`mn-db-encryption-key`. An existing app goes on with `encryption_key:
secret:mn-db-encryption-key` and needs no new key. If you rename the secret, keep its value:
with another key, nobody can read the stored OAuth tokens.

Keep `oauth_providers` and their secrets as they are, and leave `redirect_url` unset. The
callback addresses don't change, so users who sign in with GitHub or Microsoft keep their
accounts.

## Behavior that changed

- **Writes from other origins get 403 `origin_refused`.** A `POST`, `PUT`, `PATCH` or
  `DELETE` with the session cookie needs an `Origin` of the app or one from
  `trusted_origins`. Behind a proxy, `server_url` and `server_port` have to be the public
  address.
- **The `Authorization` header comes first.** `RequiredSession` then ignores the cookie. A
  proxy with a password of its own must remove this header.
- **`detail` of a 401 or 403 is an object**: `{"code": "not_authenticated", "message":
  "..."}`. Change clients and tests that compare it with a text.
- **A route with `RequiredSession` plus `if not user.is_admin` becomes `RequiredAdmin`**,
  which asks the database, so a lost right counts at once. Tests override `require_admin`
  for it.
- **Login, session and email messages come from the logger `appkit_auth`.** Add it to
  `logging.yaml` next to `appkit_user`.
- A checkout as a source needs both names in `[tool.uv.sources]`: `appkit-auth` and
  `appkit-user`, each `{ workspace = "<path to the checkout>" }`.

## Check the result

1. Search again with the command above.
2. Import the app, e.g. `uv run python -c "import app.app"`, and run the tests. A test
   that runs the real session check needs registered settings: add
   `pytest_plugins = ["appkit_commons.testing"]` to `conftest.py` if it is missing
   ([testing.md](testing.md#settings)).
3. `uv run alembic history`, if the app uses Alembic. It imports every revision.
4. Start the app on a copy of the database first.

With more background:
[Migrate to 2.0](https://github.com/jenreh/appkit-user/blob/main/docs/user/migration-2.0.md).
