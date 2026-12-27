# Passkeys

Users can sign in with a passkey after adding one to their account. They first
sign in with an existing method, open their profile and choose **Passkey
hinzufügen**. Each account can have several passkeys.

## Enable passkeys

Configure passkeys in the same authentication section used by both packages:

```yaml
app:
  authentication:
    server_url: https://app.example.com
    server_port: 443
    passkeys:
      rp_id: app.example.com
      rp_name: My app
```

Without `passkeys`, the login button and profile controls are hidden and the REST
endpoints refuse passkey operations. No extra package or JavaScript CDN is needed.

| Setting inside `passkeys` | Default | Meaning |
| --- | --- | --- |
| `rp_id` | required | Stable hostname for the passkeys, without scheme, port or path |
| `rp_name` | required | App name shown by the browser |
| `origins` | configured frontend origin | Exact origins allowed to complete WebAuthn operations |
| `challenge_lifetime_seconds` | `300` | Lifetime of a pending request, between 30 and 600 seconds |
| `signal_unknown` | `true` | Let the browser remove a passkey that a login doesn't know. See [Deleted passkeys](#deleted-passkeys) |

New passkeys use the first algorithm that the authenticator supports: ML-DSA-65,
ES384, ES256, EdDSA or RS256. The algorithm is stored with each passkey.

An origin includes the scheme and, when needed, the port. It has no path. For a
separate frontend, configure `frontend_url` or set `passkeys.origins` explicitly.
REST requests from that frontend also need the existing
[CORS settings](spa.md#settings). Those settings and WebAuthn origins serve
separate purposes.

Passkeys need HTTPS. Local development on `localhost` may use HTTP:

```yaml
app:
  authentication:
    server_url: http://localhost
    server_port: 3031
    passkeys:
      rp_id: localhost
      rp_name: My app local
      origins:
        - http://localhost:3000
```

> [!NOTE]
> Keep `rp_id` stable. Changing it can make saved passkeys unusable. Apps on the
> same hostname must coordinate their RP settings. A path prefix does not create
> a separate WebAuthn domain, although the packages keep their sessions, browser
> bindings and credential records separate.

## Login and profile in Reflex

The login form has one step. The server is never asked whether an email address has
a passkey, because the answer would tell anyone who has an account.

- **Suggestion in the email field.** The browser lists the saved passkeys there, next
  to saved passwords. Picking one signs the user in without typing anything.
- **Mit Passkey anmelden.** The fingerprint button is for browsers without
  suggestions, for security keys and for a passkey on a phone.
- **Email address and password**, for everyone else.

After a password login, a user without a passkey is asked once per browser to add
one. `authenticated_page` includes this dialog. With your own page decorator, add
`passkey_prompt()` from `appkit_user.authentication.components.passkey_prompt`.

The existing `user_profile_view()` includes the passkey section. A user can add
several passkeys, see their creation and last-use dates, rename them and delete
them. Renaming changes only the display name. Deleting a record here prevents
future logins with that credential; it does not remove the copy from a device or a
password manager. Existing sessions keep their normal lifetime.

If your app builds its own profile, include `passkey_profile_section()` and
`password_enable_section()` from
`appkit_user.user_management.components.passkeys`.

## Deleted passkeys

The browser lists the passkeys that its passkey provider stores, not those in your
database. The app uses the WebAuthn Signal API to keep the two in step:

- The profile page reports the passkeys that the user still has, when it loads and
  after a deletion. The provider can then hide the others.
- A login with a passkey that the server doesn't know fails with
  `unknown_credential`, and the provider can remove it.

The provider decides what to do, and not every browser has the API, so a deleted
passkey can still show up.

> [!WARNING]
> Set `signal_unknown: false` if another app with its own database uses the same
> `rp_id`, e.g. two apps on `localhost`. Otherwise a login in one app can remove a
> passkey of the other.

## Recent sign-in

Adding or deleting a passkey and turning the password off or on need a session that
was started in the last 10 minutes. Using a session does not extend this time. So a
stolen, older session can't add a passkey of its own. Users who are told to sign in
again sign out, sign in and repeat the action.

Each of these changes is also reported by email, if an
[email provider](configuration.md) is configured.

## Sign in with passkeys only

A passkey can't be phished, but a password next to it still can. Users can turn
the password off in their profile. This needs:

- one successful login with a passkey, which shows that it works, and
- a backup: a passkey that is synced by its provider, or a second passkey.

Turning it off removes the password hash, invalidates open reset links and ends all
other sessions. The login form answers like it does for a wrong password. A reset
request sends a notice instead of a link. The last backup can't be deleted while the
password is off. OAuth logins of the account keep working.

| Who | How to restore the password login |
| --- | --- |
| User, still signed in | Set a new password in the profile |
| Administrator | Set a password or force a password reset for the user |
| Operator, e.g. for the only administrator | `uv run appkit-auth enable-password <email>`, then use the reset email |

> [!NOTE]
> The [command line](cli.md) signs in with a password. An administrator without one
> can't use `appkit-auth login`.

## After a password reset

Somebody who had the password may have added a passkey. After a reset, the user is
asked to keep the passkeys or to remove all of them.

## Registration in this implementation

![A signed-in user adds a passkey on their profile. The server binds a challenge to the browser and session. The authenticator creates the credential, and the server verifies the response before saving its public key](../diagrams/passkey-registration.svg)

`PasskeyService.begin_registration()` checks the current session and creates a
random challenge. The database keeps the pending operation and its browser and
session bindings. The account receives a stable random WebAuthn user handle,
independent of its email address.

The browser calls `navigator.credentials.create()`. The authenticator creates
the credential and asks the user to verify their presence, e.g. with the device's
fingerprint reader or PIN. The private key is managed by the authenticator or
passkey provider. The app receives the public credential and the registration
response.

`complete_registration()` consumes the matching, unexpired challenge in a
separate transaction before verification. It delegates verification to the
`webauthn` library, including the RP ID, exact configured origin and user
verification. It checks the session again, then saves the public credential with
its owner and display name. A completion can be accepted only once.

## Login in this implementation

![The user selects passkey login. The server issues a browser-bound challenge. The authenticator signs it after user verification, and the shared service checks the response and account before issuing the existing session](../diagrams/passkey-login.svg)

The login page asks for a challenge when it loads, so `begin_login()` has its own
limit, ten times `login_rate_limit.max_attempts_per_client`. A failed answer counts
as a failed login of the client. `begin_login()` creates a browser-bound challenge. The browser calls `navigator.credentials.get()` without
an email address or a list of account-specific credentials. The authenticator
lets the user select an account and returns a signed response.

`complete_login()` consumes the challenge, finds the saved credential and checks
its user handle. The library verifies the signature and the expected WebAuthn
values. The service updates the credential's counter and last-use information
using a conditional update that refuses a concurrent stale result. It then reads
the account and issues a normal session.

An inactive or unapproved account receives no session. A forced password reset
still leads to the existing reset process. Account status is returned only after
a credential has been verified. A failed verification requires a new challenge.
Expired challenges are removed by the existing cleanup job.

Both framework adapters call this shared service. Reflex keeps pending request
IDs in private server state and adopts successful logins through `UserSession`.
The REST adapter binds requests to an app-specific HttpOnly cookie and uses the
existing session cookie on success.

## FastAPI and single-page apps

Mount the optional router beside the existing authentication routers:

```python
from appkit_auth.fastapi import passkey_router

app.include_router(passkey_router, prefix="/api")
```

| Method | Path below `/api/auth` | Purpose |
| --- | --- | --- |
| POST | `/passkeys/login/options` | Start login and receive `request_id` and `options` |
| POST | `/passkeys/login/verify` | Submit `request_id` and the browser's `credential`; set the normal session cookie |
| GET | `/passkeys` | List the signed-in user's credentials |
| GET | `/passkeys/accepted` | Get the argument of `signalAllAcceptedCredentials` |
| POST | `/passkeys/register/options` | Start registration for the current session |
| POST | `/passkeys/register/verify` | Submit `request_id`, `credential` and `name` |
| PATCH | `/passkeys/{passkey_id}` | Change the display name with `{"name": "Work laptop"}` |
| DELETE | `/passkeys/{passkey_id}` | Delete one credential of the current user |
| DELETE | `/passkeys` | Delete all credentials of the current user |
| POST | `/passkeys/review/keep` | Keep the passkeys after a password reset |
| POST | `/passkeys/password/disable` | Sign in with passkeys only |
| POST | `/passkeys/password/enable` | Set `{"new_password": "..."}` again |

The user of a session response has `passkey_only` and `passkey_review`. A refused
change answers with `reauthentication_required` (403), or with `untested`,
`backup_required` or `last_passkey` (409). For suggestions in the email field, give
it `autocomplete="username webauthn"` and call `navigator.credentials.get()` with
`mediation: "conditional"`, as the
[example](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/frontend/passkeys.js)
does. All tabs of a browser share one pending challenge, so only the newest tab can
complete its suggestion.

Use requests with credentials so the same browser binding cookie is sent when
completing an operation. Registration must also use the session that began it.
The management endpoints accept a normal session cookie or opaque session bearer
token. JWT access tokens and refresh tokens are not accepted for management.

Options use WebAuthn's JSON representation with base64url strings. Convert binary
fields for the native browser API and encode the response before sending it back.
The Reflex adapter's
[browser helper](https://github.com/jenreh/appkit-user/blob/main/components/appkit-user/src/appkit_user/authentication/passkeys.js)
shows both conversions. A SPA can use the same conversion pattern with its own
request handling. The endpoints return the existing error format and no-store
headers. The login verification endpoint returns the existing session response;
it does not issue JWTs.
