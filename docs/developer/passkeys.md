# How passkeys work

This page describes what happens when a user adds a passkey and when they sign in with it.
The [passkey guide](../user/passkeys.md) explains how to set passkeys up.

Both adapters, FastAPI and Reflex, call `PasskeyService`. The words used below are:

| Word | Meaning |
| --- | --- |
| Authenticator | The device or password manager that keeps the private key |
| Challenge | A random value that the server creates and that is accepted only once |
| RP ID | The hostname that a passkey belongs to |
| Credential | The stored public key of one passkey |

## Registration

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

## Login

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
