# Troubleshooting

Find the symptom in the tables below. Each row says why it happens and what to do.

## Setup and start

| Symptom | Reason and fix |
| --- | --- |
| A command or the app misses `app-db-encryption-key` | Run `uv run appkit-auth init-db-key` in the project folder |
| Importing `appkit_user` fails because there is no configuration | Register the settings first. In Reflex, import your `configuration` module in `rxconfig.py`. See [Load the settings](reflex.md#3-load-the-settings) |
| The app does not start after an update | The tables could not be upgraded, or `auto_migrate` is off. See [Database](database.md#create-and-upgrade-the-tables) |
| The app does not start with `jwt_router` or `client_token_router` | The `jwt` settings are missing or the key is unusable. See [JWT](fastapi.md#jwt) |
| `bootstrap-admin` creates nothing | A secret is missing, or there is an active administrator already. See [Command line](cli.md#set-up-a-project) |

## Login

| Symptom | Reason and fix |
| --- | --- |
| The login works, but the next call answers `401` | The browser did not keep the cookie. Use HTTPS, or `localhost` and not `127.0.0.1` |
| A call answers `403` with `origin_refused` | Add the address of the frontend to [`trusted_origins`](configuration.md#address) |
| A call answers `403` with `approval_pending` | An administrator has to [approve the user](users.md#approve-new-users) |
| The login answers `429` | There were too many [failed logins](passwords.md#failed-logins). Wait for the time in `Retry-After` |
| All users are locked at once | Your proxy hides the client addresses. See [Behind a proxy](fastapi.md#behind-a-proxy) |
| The OAuth provider shows an error about the callback address | The address at the provider differs from the one in [OAuth login](oauth.md#1-register-your-app-at-the-provider) |
| No reset email arrives | Check the [email provider](passwords.md#send-emails). The `mock` provider only writes to the log. No more than 3 emails are sent per hour and address |
| The browser refuses a passkey | Open the app under `localhost` or HTTPS and check [`rp_id` and `origins`](passkeys.md#enable-passkeys) |

## Reflex pages

| Symptom | Reason and fix |
| --- | --- |
| A click does nothing | The event guard stopped the handler and wrote a warning with its name to the log. See [Public pages](access.md#public-pages) |
| A logo or an icon is broken | The files are not part of the package. See [Logos](pages.md#logos) and [Add the icons](oauth.md#4-add-the-icons) |
| A page is open in development without a login | The page guard only runs in production. The event guard still protects the data. See [Access rules](access.md) |

The examples have their own lists for [FastAPI](../examples/fastapi.md#if-something-does-not-work)
and [Reflex](../examples/reflex.md#if-something-does-not-work).
