# Passkeys

Read this when enabling passkey login or changing passkey enrollment and profile
management. The shared implementation is in appkit-auth; the Reflex controls are
in appkit-user.

## Configure both packages

```yaml
app:
  authentication:
    server_url: https://app.example.com
    server_port: 443
    passkeys:
      rp_id: app.example.com
      rp_name: My app
```

`passkeys` defaults to `None`, which disables the feature. Both configurations
accept `PasskeyConfig` from `appkit_auth.configuration`. `rp_id` is a stable
hostname, without scheme, path or port. `rp_name` is the app name shown by the
browser. Optional `origins` contains exact allowed WebAuthn origins, defaulting to
the configured frontend origin. `challenge_lifetime_seconds` defaults to 300 and
accepts 30 to 600.

Use HTTPS in production. For local Reflex development, set `rp_id: localhost` and
`origins: [http://localhost:3000]`. For a separate SPA, set `frontend_url` or
explicit WebAuthn origins and configure the existing REST CORS settings. An RP ID
change can invalidate saved credentials. Path prefixes isolate the app's sessions
and storage keys, but do not create a separate WebAuthn domain.

`signal_unknown` defaults to `true`: a login with a passkey that the server doesn't
know fails with `unknown_credential`, and the browser can remove that passkey. Set it
to `false` if another app with its own database uses the same `rp_id`. The profile
page reports the remaining passkeys with the Signal API, also after a deletion.

## Reflex

`login_form` has one step and never looks an email address up, so nobody can test
which accounts exist. The email field suggests saved passkeys (conditional UI), and
**Mit Passkey anmelden** is the first entry of the SSO list.

`authenticated_page` includes `passkey_prompt()`, which suggests a passkey after a
password login and asks for a review after a password reset. Add it yourself to
pages with another decorator
(`appkit_user.authentication.components.passkey_prompt`).

`user_profile_view()` includes the passkey section and the switch to sign in with
passkeys only. For a custom profile, include `passkey_profile_section()` and, while
`PasskeyProfileState.passkey_only`, `password_enable_section()` from
`appkit_user.user_management.components.passkeys`.

The public handlers are `LoginState.offer_passkey_autofill`,
`LoginState.login_with_passkey` and `LoginState.finish_passkey_login`. Use the
existing components and service instead of writing new public handlers or SQL.

## FastAPI and SPA

```python
from appkit_auth.fastapi import passkey_router

app.include_router(passkey_router, prefix="/api")
```

The router adds these paths below `/api/auth`:

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/passkeys/login/options` | Get a browser-bound request ID and options |
| POST | `/passkeys/login/verify` | Submit `request_id` and `credential`; set the normal session cookie |
| GET | `/passkeys` | List the current user's passkeys |
| GET | `/passkeys/accepted` | Get the argument of `signalAllAcceptedCredentials` |
| POST | `/passkeys/register/options` | Begin enrollment for the current session |
| POST | `/passkeys/register/verify` | Submit `request_id`, `credential` and `name` |
| PATCH | `/passkeys/{passkey_id}` | Rename with `{"name": "Work laptop"}` |
| DELETE | `/passkeys/{passkey_id}` | Delete one credential of the current user |
| DELETE | `/passkeys` | Delete all credentials of the current user |
| POST | `/passkeys/review/keep` | Keep the passkeys after a password reset |
| POST | `/passkeys/password/disable` | Sign in with passkeys only |
| POST | `/passkeys/password/enable` | Set `{"new_password": "..."}` again |

Keep cookies across the options and verification requests. Registration also
requires the same current session at completion. Management accepts normal
session cookies and opaque bearer session tokens, not JWT access tokens or
refresh tokens. Do not mount REST login routes beside the Reflex login.

Options and credential responses use base64url strings for binary values. Convert
them when using native `navigator.credentials.create()` or `.get()`. The package
ships its own Reflex browser helper; it needs no CDN. See the
[implementation guide](https://github.com/jenreh/appkit-user/blob/main/docs/user/passkeys.md)
for conversion code and BPMN diagrams.

## Shared service and security

`get_passkey_service()` from `appkit_auth.wiring` raises `PasskeyError("disabled")`
when passkeys are not configured. Its API is:

- `begin_registration(session_token, browser)` and
  `complete_registration(session_token, browser, request_id, credential, name)`.
- `accepted_credentials(session_token)` for the browser's Signal API.
- `list_passkeys(session_token)`, `account(session_token)`,
  `rename(session_token, passkey_id, name)`, `delete(session_token, passkey_id)`,
  `delete_all(session_token)` and `keep_passkeys(session_token)`.
- `disable_password(session_token)` and
  `enable_password(session_token, new_password)`.
- `begin_login(browser, client="")` and
  `complete_login(request_id, browser, credential, client="")`.

The options result has `request_id` and `options`. Registration and listing return
`PasskeyInfo`, which exposes the ID, name and dates, not the public key. Login
returns the existing `LoginResult`. Use a stable browser binding per browser,
keep the pending request ID on the server when possible, and supply the actual
client address for login limits.

Adding or deleting a passkey and turning the password off or on need a session
started in the last 10 minutes (`reauthentication_required`). The password can go
only after one passkey login and with a synced or a second passkey. `User` has
`passkey_only` and `passkey_review`. A password set by an administrator, a forced
reset or `appkit-auth enable-password <email>` restores the password login; a reset
email does not. Changes are reported by email.

The service validates current sessions for profile operations and checks account
status again before login. Inactive and unapproved users receive no session. A
forced password reset uses the existing reset process. WebAuthn verification
requires the configured RP ID, origin, challenge and user verification. Matching
challenges are consumed in their own transaction before verification, including
failed completions. A challenge can be accepted only once.

The package owns `auth_passkey_users`, `auth_passkeys` and
`auth_passkey_challenges`. Startup revisions `0002` and `0003` create them and add
two columns to `auth_users`. Use the normal startup upgrade; do not create or alter
these in the app's migrations. Cleanup removes expired challenges.
