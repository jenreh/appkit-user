# Path prefix

Several apps can share one domain, e.g. `https://example.com/crm` and
`https://example.com/wiki`. Each app then runs below its own path. They also share
the cookies and the local storage of the browser, so the names must differ.

Set the path in the Reflex settings, e.g. in `rxconfig.py`:

```python
config = rx.Config(app_name="demo", frontend_path="/crm")
```

appkit-user reads this value and derives the rest from it:

| What | Without a prefix | With `/crm` |
| --- | --- | --- |
| Session cookie | `reflex_session` | `crm_session` |
| Keys in the local storage | `_auth_token` | `crm__auth_token` |
| OAuth callback | `https://example.com/oauth/github/callback` | `https://example.com/crm/oauth/github/callback` |
| Links in emails | `https://example.com/...` | `https://example.com/crm/...` |

Build the frontend again when you change the path, because the names are part of it.

## In your own code

`appkit_user.public_path` has helpers for addresses:

| Function | Result with `/crm` |
| --- | --- |
| `public_path("/img/logo.svg")` | `/crm/img/logo.svg` |
| `public_url("https://example.com", "/api/x")` | `https://example.com/crm/api/x` |
| `strip_public_prefix("/crm/login")` | `/login` |
| `public_prefix()` | `/crm` |

- Use `public_path` for images, plain links and calls to your REST routes.
- Don't use it in `rx.link`, `rx.redirect` or for the route of a page. Reflex adds
  the prefix there.
- Write `public_routes` without the prefix.

Give your own keys in the local storage the prefix as well:

```python
import reflex as rx
from appkit_user.authentication.states import app_storage_key


class SettingsState(rx.State):
    theme: str = rx.LocalStorage(name=app_storage_key("theme-choice"))
```
