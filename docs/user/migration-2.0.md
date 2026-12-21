# Migrate to 2.0

Version 2.0 splits appkit-user into two packages:

- `appkit-auth` has everything that works without Reflex, e.g. the tables, the sessions
  and the [FastAPI routers](fastapi.md).
- `appkit-user` has the states, guards, components and pages for Reflex.

A Reflex app still installs `appkit-user`, which brings the same version of `appkit-auth`
along. You have to change some imports. Your configuration file, your database and the
sessions of your users stay valid. The pages, events, components and decorators of
`appkit_user` keep their names.

Version 2.0 needs Python 3.14 and appkit-commons 2.0 or newer. Version 1.24.0 also ran
on Python 3.13. Change the version before you upgrade the packages, in each place that
names it:

- `requires-python` in `pyproject.toml`, e.g. `">=3.14"`
- `.python-version`
- the base image of your Dockerfile, e.g. `python:3.14-slim`
- the Python version of your CI pipelines

## 1. Change the imports

The old paths are gone, so a path that you miss raises an `ImportError`.

| Before, in `appkit_user` | Now, in `appkit_auth` |
| --- | --- |
| `authentication`: `RequiredSession`, `require_session` | `fastapi` |
| `authentication.http_guard`: `RequiredSession`, `require_session` | `fastapi` |
| `authentication`: `SessionStatus`, `SessionValidationResult`, `SessionValidator` | `sessions` |
| `authentication.backend.models`: `User`, `UserCreate` | `users` |
| `authentication.backend.types`: `PasswordResetType` | `passwords` |
| `authentication.backend.database`: entities, `UserSchemaError`, `create_user_tables`, `drop_user_tables`, `init_user_database`, `check_user_database`, `is_app_object` | `database` |
| `authentication.backend.database`: `DefaultUserRoles` | `users` |
| `authentication.backend.database.user_repository`: `get_name_from_email` | `users` |
| `authentication.backend.services`: `SessionCleanupService` | `cleanup` |
| `authentication.backend.services`: `PasswordResetService`, `RequestResetOutcome`, `ConfirmResetOutcome`, `ChangePasswordOutcome` | `passwords` |
| `authentication.backend.services`: `get_password_reset_service` | `wiring` |
| `authentication.backend.services`: `get_email_service`, `EmailServiceFactory`, `EmailProviderBase`, `ResendEmailProvider`, `AzureEmailProvider`, `MockEmailProvider` | `mail.providers` |
| `authentication.backend.services`: `generate_pkce_pair` | `oauth.provider` |
| `authentication.backend.services.password_reset_service`: `EMAIL_REGEX` | `users` |
| `authentication.backend.services.admin_bootstrap`: `bootstrap_admin`, `build_admin`, `BootstrapError` | `bootstrap` |
| `authentication.login_throttle`: `LoginThrottle` | `login` |
| `authentication.password_policy`: all names | `users.password_policy` |
| `authentication.session_validation`: `SessionStatus`, `SessionValidationResult`, `SessionValidator` | `sessions` |
| `authentication.session_validation`: `is_pending_approval` | `users` |
| `authentication.session_validation`: `safe_redirect_path` | `public_path` |
| `authentication.startup`: `user_database_lifespan` | `startup` |
| `cli`: `main` | `cli` |
| `configuration`: the classes for OAuth, email, password reset and the login limit | `configuration` |
| `public_path`: all names | `public_path` |

These names stay in `appkit_user` but have another module:

| Before | Now |
| --- | --- |
| `authentication.session_validation`: `LOGIN_ROUTE`, `is_public_route`, `is_route_allowed_for_pending`, `is_session_filter_enabled`, `is_state_gating_enabled`, `public_state_patterns`, `welcome_route` | `authentication.route_access` |

`AuthenticationConfiguration` stays in `appkit_user.configuration`. Register it as before.

In 1.24.0, the functions of `public_path` were in `appkit_commons.public_path`. They are in
`appkit_auth.public_path` now.

Search for the old paths in your tests too, because `patch("appkit_user…")` has them as text.

## 2. Replace the repository for users

The rules for users are no longer in `user_repo`. A service has them now. It opens its own
database session and returns `User` objects instead of entities.

Before:

```python
async with get_asyncdb_session() as session:
    entity = await user_repo.find_by_id(session, user_id)
    await user_repo.approve(session, user_id)
```

Now:

```python
from appkit_auth.wiring import get_user_service

user = await get_user_service().get(user_id)
await get_user_service().approve(user_id)
```

| Before | Now |
| --- | --- |
| `user_repo.find_by_id` | `get_user_service().get`. It raises `UserNotFoundError` instead of returning `None` |
| `user_repo.find_all_paginated` | `get_user_service().list_users` |
| `user_repo.create_new_user` | `get_user_service().create` |
| `user_repo.update_from_model` | `get_user_service().update` with a `UserUpdate`. Fields that you leave out stay as they are |
| `user_repo.update_password` | `get_user_service().update` with `UserUpdate(password=…)` |
| `user_repo.approve` | `get_user_service().approve` |
| `user_repo.find_by_email_and_password`, `get_login_status_by_credentials`, `validate_user_for_login` | `get_login_service().authenticate` |
| `user_repo.get_or_create_oauth_user`, `resolve_oauth_user` | `get_oauth_login_service().complete` |
| `session_repo` | `get_session_service()` and `get_session_validator()` |
| `password_reset_token_repo`, `password_history_repo`, `password_reset_request_repo` | `get_password_reset_service()` |
| `OAuthService` | `get_oauth_login_service()` |
| `get_login_throttle` | `get_login_service()`, which counts the failed logins |
| `schedule_pending_user_notification` | `get_approval_notifier().schedule` |
| `session_cookie_name()` | `get_auth_config().effective_session_cookie_name` |

All functions with `get_` are in `appkit_auth.wiring`, except for `get_auth_config`, which
is in `appkit_auth.configuration`. The repositories still exist, but they are internal and
can change in every version.

`ConfirmResetResult` is gone, because `confirm_reset` returns the outcome itself. The
outcomes `PASSWORD_MISMATCH` and `ERROR` are gone too. Compare the two passwords in your
form, and expect an exception if the database fails.

## 3. Change your Alembic files

Change the import in `env.py` and in every revision that creates the tables, also in old
ones. Alembic imports all revisions, so one old import stops every command:

```python
from appkit_auth.database import create_user_tables, drop_user_tables, is_app_object
```

You need no new revision, because the tables are the same. At the first start, the app
adds the table `auth_schema_version`, where it notes the version of the tables.

## 4. Check your REST routes

- **Writes from other origins are refused.** A `POST`, `PUT`, `PATCH` or `DELETE` with the
  session cookie gets `403` if its `Origin` header is neither the address of the app nor in
  the new setting `trusted_origins`. Add the address of a frontend that runs somewhere
  else. Check also that `server_url` and `server_port` are the public address if a proxy
  is in front of the app.
- **The `Authorization` header comes first.** If a request has one, `RequiredSession`
  ignores the cookie. If your proxy asks for a password, it must remove this header.
- **Errors have another form.** `detail` of a `401` or `403` from `RequiredSession` is now
  an object:

  ```json
  {"detail": {"code": "not_authenticated", "message": "Missing or invalid session."}}
  ```

## 5. Change your logging

The messages of the login, the sessions and the emails now come from the logger
`appkit_auth`. If your `logging.yaml` has an entry for `appkit_user`, add the same one for
`appkit_auth`.

## 6. Change the name of the command

The command `appkit-user` is gone. `appkit-auth` has the same commands and comes with
`appkit-user`. Change it in your scripts, Dockerfiles and pipelines:

```sh
uv run appkit-auth init-db
```

It can also [manage users and roles](cli.md#manage-users) now.

The setup commands use other names for their secrets:

| Command | Before | Now |
| --- | --- | --- |
| `bootstrap-admin` reads | `mn-admin-email`, `mn-admin-password` | `app-admin-email`, `app-admin-password` |
| `init-db-key` writes | `mn-db-encryption-key` | `app-db-encryption-key` |

Rename the two admin secrets where you create new installations. In an existing
installation, `bootstrap-admin` does nothing, because it reads the secrets only while no
active administrator exists.

> [!WARNING]
> Keep your encryption key. Your configuration names it in `encryption_key`, e.g.
> `secret:mn-db-encryption-key`, and that keeps working. Don't run `init-db-key` for an
> existing database, and keep the value if you rename the secret. With another key, nobody
> can read the stored OAuth tokens.

## 7. Only for a local checkout

If your project uses a checkout of appkit-user as its source, name both packages. The
checkout is a uv workspace now:

```toml
[tool.uv.sources]
appkit-auth = { workspace = "../appkit-user" }
appkit-user = { workspace = "../appkit-user" }
```

## What else is different

- If an administrator edits a user, the picture and the mark for a forced password reset
  stay. Earlier versions deleted both.
- An OAuth login is refused if the provider sends no id for the account.
- If a provider sends an unusable answer, the user sees a fixed text. The details are in
  the log.
