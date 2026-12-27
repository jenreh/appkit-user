# Passkey support

Status: implemented, and extended later. The login now also suggests passkeys in the
email field, changes need a recent sign-in, and users can turn their password off.
The guide describes the current behavior. See the [passkey guide](../user/passkeys.md) for setup and usage.

## Requested behavior

Add a passkey login button as the first entry in the existing list of SSO buttons.
The user explicitly chose that placement and requires users to add, delete and
change multiple passkeys on their own profile page. The remaining choices below
are proposed implementation decisions.

## Login and enrollment

When passkeys are configured, show "Mit Passkey anmelden" above Google, Apple,
Microsoft and GitHub, using the existing button appearance and a fingerprint icon. Show
the alternative login section even when no OAuth provider is configured. Keep the
password form and the order of the other provider buttons.

Clicking the button opens the browser's passkey prompt. The user chooses an
account there without first entering an email address. On success, use the
existing session adoption and redirect behavior. Cancellation clears the loading
indicator and allows another attempt. Unsupported browsers show a fixed, helpful
message and allow the existing login choices.

Signed-in users manage multiple passkeys from a new section on their own profile
page. They can add a passkey with a display name, list all their saved passkeys,
change an existing passkey's display name and delete an individual passkey. Show
creation and last-use dates where available. After a successful action, refresh
the list and show its result. A failed action retains the list and the user's
unsaved name so they can retry.

Changing a passkey means renaming its display name. It does not edit its credential
ID, public key or owning account. To replace a passkey, the user adds a new one and
then deletes the old one. Enrollment associates a passkey with the current user;
it does not create an account. Existing password and OAuth login remain available
for recovery, and removing the last passkey is allowed. Do not remove passwords
or unlink providers as part of this feature.

## Configuration and dependencies

Add optional `authentication.passkeys` settings to the shared configuration.
Omitting them disables passkey login, enrollment and the new UI. Configuration
requires a stable relying-party hostname (`rp_id`) and a display name (`rp_name`).
It accepts an explicit list of allowed WebAuthn origins, defaulting to the
configured frontend origin, and a challenge lifetime defaulting to five minutes.
Use the configured frontend address for a separate SPA deployment.

Validate the hostname and origins, including their relationship. Permit HTTPS and
local HTTP development on localhost. A URL path or port is not part of `rp_id`.
Document that apps sharing a hostname need coordinated RP settings and that
changing the RP ID can make existing passkeys unusable. Do not infer a production
RP ID or trusted WebAuthn origin from request headers.

Use the maintained Python `webauthn` package as a normal dependency of appkit-auth.
Resolve the version when adding it with `uv add --package appkit-auth webauthn`,
and commit the lockfile. Delegate verification to the library. Use the native
browser WebAuthn API through a small JavaScript helper shared by the Reflex
components, with explicit JSON and binary conversion. Do not require an app to
host a CDN script.

The [WebAuthn API documentation](https://developer.mozilla.org/en-US/docs/Web/API/Web_Authentication_API)
describes the browser calls and secure-context requirement. The
[Python registration documentation](https://duo-labs.github.io/py_webauthn/registration.html)
describes server verification and the credential fields to persist.

## Shared services and storage

Add a `passkeys` topic in appkit-auth. Its domain types and service use injected
ports, a clock and the existing unit of work. Put library calls in an adapter and
database operations in a repository. Wire it through `get_passkey_service()`.
Neither the service nor appkit-auth imports Reflex. Declare the new topic at the
dependency level above login and OAuth, whose results it reuses, preserving the
existing import restrictions.

Persist three kinds of data in new auth tables:

- One stable, random, opaque WebAuthn user handle per account, unique in the app.
  An email change does not change this handle.
- Credentials with unique credential ID, owning user, public key, signature
  counter, transports, device and backup metadata, display name and timestamps.
- Short-lived challenges with a random identifier, challenge bytes, operation,
  browser binding, optional user and session binding, and expiry.

Enforce ownership and uniqueness in the database. Delete passkeys and user handles
when their user is deleted. Remove expired challenges through the existing cleanup
mechanism, and bound unfinished challenges per browser. Store no private key or
biometric data.

Add revision `0002` for existing SQLite and PostgreSQL databases, leaving revision
`0001` unchanged. Register the tables with the schema creation and comparison code.
An upgraded database must have the same schema as a fresh one. Respect
`auto_migrate: false` when a database needs the revision.

## Authentication rules

Require discoverable credentials and user verification for enrollment and login.
Use no attestation requirement tied to a particular device vendor. Exclude the
user's existing credentials from registration options.

Generate unpredictable challenges on the server. Bind registration to the current
user and validated session. Bind login to the browser that requested it. Validate
operation, expiry and binding before accepting a completion. Consume challenges
atomically, so concurrent submissions cannot create two sessions or credentials.
Reject a replay after success and require a new attempt after a failed completion.
Challenge consumption must persist even when verification fails.

Verify the expected challenge, RP ID, exact allowed origin, credential and user
verification through the library. Discover the account from the stored credential,
and compare the returned user handle to its saved handle. Never select an owner
from an untrusted request user ID. Update the signature counter and backup metadata
under concurrency control before creating a session. Support authenticators whose
counter stays at zero using the library's verification rules.

Recheck the user from the database before enrollment, renaming, removal and session
creation.
Refuse inactive or unapproved users. Preserve the existing forced password reset
requirement rather than allowing passkeys to bypass it. Once a valid credential
identifies such a user, return the existing password reset outcome and use its
existing confirmation page. Do not expose account status before credential
verification.

Apply the existing configured login limits to passkey attempts, with a client limit
before credential verification. Use generic errors for unknown and invalid
credentials. Bound request sizes and display name length. Never log credential
payloads, challenges, session tokens or library errors containing client data.

Listing, enrollment, renaming and deletion require a current, approved session
checked on the server. Every management action is limited to the session user's
own passkeys. A passkey ID alone never authorizes an operation. Treat enrollment
as a protected profile action, in the same way as other authenticated account
operations; adding a separate recent-login mechanism is outside this change.

## Framework adapters

Expose an optional FastAPI `passkey_router`, with endpoints relative to `/auth`:

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/passkeys/login/options` | Start a discoverable login |
| POST | `/passkeys/login/verify` | Verify and set the existing session cookie |
| GET | `/passkeys` | List the signed-in user's credentials |
| POST | `/passkeys/register/options` | Start enrollment for the current user |
| POST | `/passkeys/register/verify` | Finish enrollment for the current user |
| PATCH | `/passkeys/{passkey_id}` | Change the current user's passkey display name |
| DELETE | `/passkeys/{passkey_id}` | Remove the current user's credential |

Use existing session response and error conventions and no-store headers.
Apply existing origin checks to writes. Keep the login browser binding in a short
lived HttpOnly cookie with the configured secure policy and an app-specific name.
Registration must also match the session that began it. Document router mounting
and CORS for SPA apps. This feature issues normal sessions; adding a passkey JWT
exchange endpoint is outside its scope.

Reflex uses the same service through dedicated handlers and calls the existing
`UserSession` adoption path after login. Keep pending challenge identifiers and
browser binding in private server state, and revalidate the session on protected
completion handlers. Mark only login handlers public. Profile handlers use the
existing authenticated decorator and never trust a user ID supplied by the UI.
Do not install the REST login router beside Reflex login or create a second
cookie mechanism there.

Keep URLs and browser storage names compatible with the app path prefix. Handle
browser cancellation, timeout, malformed responses, unsupported WebAuthn and
backend errors using fixed UI messages. Always release loading state.

## Tests and documentation

Work test-first. Cover successful enrollment and login, multiple credentials,
listing, renaming and deleting individual passkeys, including the last one. Check
that renaming preserves the credential ID and public key and that other users
cannot list, rename or delete another account's passkeys. Cover inactive and
unapproved accounts, forced resets, disabled configuration,
malformed responses and wrong challenge, origin, RP ID or user handle. Cover
expired, wrong-operation, wrong-browser and wrong-session challenges and concurrent
replay. Test real library verification with valid and invalid generated fixtures
in addition to service fakes.

Test repository uniqueness and atomic consumption, cleanup, SQLite upgrades and
PostgreSQL upgrades when a test server is available. Test FastAPI protection and
cookie behavior. Test Reflex handler access, session adoption, error cleanup and
profile list refresh after adding, renaming and deleting passkeys. Check that failed
profile actions preserve the entered name. Test the passkey button appearing first,
including configurations without OAuth.
Use a browser virtual authenticator to exercise enrollment, logout and passkey
login if the local browser test setup supports it. Record any manual device check
still needed.

Update user configuration, login and profile documentation and the package READMEs.
Add public API usage to the published agent plugin and run `task skill:sync`.
Register new documentation in `docs/pypress.json`. Run `task lint`, `task test`
and relevant example checks, keeping coverage at or above 80%.

## Choices left to implementation

The builder chooses internal type and method names, table column types and indexes,
the JavaScript packaging mechanism supported by the installed Reflex version,
and test fixture construction after checking the matching documentation. The
button placement, shared service boundary, security checks and default-disabled
configuration above are part of the proposed behavior.
