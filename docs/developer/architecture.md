# Architecture

![The pages use the components, the components use the states, and the states and guards use the session validation and the backend](../diagrams/modules.svg)

| Module | Responsibility |
| --- | --- |
| `configuration` | Settings classes |
| `public_path` | Addresses below a path prefix |
| `authentication/session_validation` | Looks a session up and decides whether it is valid |
| `authentication/session_filter` | Event guard |
| `authentication/http_guard` | Page guard and `RequiredSession` |
| `authentication/decorators` | `is_authenticated` and `requires_admin` for handlers |
| `authentication/access` | Markers for public and admin states |
| `authentication/states` | `LoginState` and `UserSession` |
| `authentication/login_throttle`, `password_policy` | Limits for failed logins, password rules |
| `authentication/components`, `templates`, `pages` | Forms, `authenticated_page`, OAuth callback pages |
| `authentication/backend/services` | OAuth, emails, password reset, cleanup, first administrator |
| `authentication/backend/database` | Tables and repositories |
| `user_management` | User table, user profile and page functions |
| `cli` | `appkit-user` |
| `testing` | Test helper for apps with a path prefix |

`states` and `decorators` import Reflex. `public_path` imports it only inside a
function, so that other programs can use it without loading Reflex.

## One check for all guards

`SessionValidator` is the only place that decides whether a session is valid. The
guards differ only in what they do with the answer. If the database can't be
reached, the validator reports an error and every guard refuses the request.

The event guard decides by the handler that an event wants to run. It does not
trust the address of the page, because the browser sends that address and can
change it.

The event guard remembers a valid session for at most
`session_monitor_interval_seconds`. The decorators ask the database on every call.

## Import order

`authentication/states` reads the settings when it is imported, because the names
of the cookie and of the storage keys are part of the Reflex state class. An app
therefore has to register `AuthenticationConfiguration` first.

`authentication` imports its exports on first use. `public_path` and
`configuration` can be imported at any time.

## Assets

The wheel contains the email templates. It does not contain the logos and the
icons of the OAuth buttons, so the app has to supply them.
