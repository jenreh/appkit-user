# Serving below a path prefix (shared origin)

## Contents

- [What is derived from the prefix](#what-is-derived-from-the-prefix)
- [Routes, links and redirects](#routes-links-and-redirects)
- [Browser storage keys](#browser-storage-keys)
- [OAuth redirect URLs](#oauth-redirect-urls)

Read this before writing links, asset URLs, redirects, browser storage keys, or OAuth
redirect URLs in an app that may run below a `frontend_path`.

Several apps can share one origin (e.g. `https://x/knai`, `https://x/alloq`).
In a Reflex app one setting drives it, `reflex.frontend_path`. Export and backend must
use the same value. A FastAPI app names the prefix itself,
[see below](#routes-links-and-redirects); the parts about Reflex, `rxconfig.py` and
browser storage don't concern it.

```yaml
# configuration/config.yaml, or config.<profile>.yaml with PROFILES=<profile> set
reflex:
  frontend_path: /knai   # leave out for the site root
  trusted_proxy_hops: 1  # number of proxies in front of the app, default 0
```

The setting has no effect until `rxconfig.py` passes it to Reflex:

```python
import reflex as rx
from appkit_commons.configuration.configuration import Configuration, ReflexConfig
from appkit_commons.registry import service_registry

import app.configuration  # noqa: F401  registers the settings first

# The section is optional, and without it ReflexConfig is not registered
settings = service_registry().get(Configuration).reflex or ReflexConfig()

config = rx.Config(
    app_name="app",
    frontend_path=settings.frontend_path,
    trusted_proxy_hops=settings.trusted_proxy_hops,
)
```

## What is derived from the prefix

| What | Site root | Below `/knai` | Override |
| --- | --- | --- | --- |
| Session cookie | `reflex_session` | `knai_session` | `authentication.session_cookie_name` |
| Storage prefix | `""` | `knai_` | `authentication.storage_key_prefix` (`[A-Za-z0-9_]*`) |
| Auth token key | `_auth_token` | `knai__auth_token` | via storage prefix |
| OAuth state key | `_oauth_state` | `knai__oauth_state` | via storage prefix |
| Post-login redirect key | `login_redirect_to` | `knai_login_redirect_to` | via storage prefix |
| `AuthenticationConfiguration.public_base_url` | `https://x` | `https://x/knai` | not doubled if `server_url` ends in `/knai` |
| OAuth `redirect_url` | `<public_base_url>/oauth/<provider>/callback` | same, carries `/knai` | `oauth_providers[].redirect_url` |

Read the cookie name with `get_auth_config().effective_session_cookie_name`
(`appkit_auth.configuration`); don't
hardcode it. Apps sharing one Redis also need distinct `app_name`s or Redis DBs.

## Routes, links and redirects

- Page routes in `rx.link(href=...)`, `rx.redirect(...)` and page decorators stay
  app relative. React Router adds the prefix; `public_path()` there doubles it.
- Everything the browser or server resolves without React Router gets the prefix:
  asset `src`, raw HTML `href`, HTTP redirects in ASGI middleware
  (`public_path(LOGIN_ROUTE)`), REST/API URLs,
  URLs handed to JS or external services. Use `public_path()` (path) or
  `public_url()` (absolute URL).
- `self.router.url.path` carries the prefix and is client controlled. Compare
  routes through `strip_public_prefix()`; never authorize on it.

The helpers are in `appkit_auth.public_path`. In version 1 they were in
`appkit_commons.public_path`.

Without Reflex, name the prefix before the settings are loaded. The cookie name and the
addresses in emails depend on it:

```python
# demo/configuration.py, above service_registry().configure(...)
from appkit_auth.public_path import use_public_prefix

use_public_prefix(lambda: "/knai")
```

In a Reflex app:

```python
# app/prefix_examples.py
from typing import Any

import reflex as rx
from appkit_auth.public_path import (
    public_path,  # "/img/logo.svg" -> "/knai/img/logo.svg"; URLs unchanged
    public_url,  # public_url(base, "/api/x") -> "<base>/knai/api/x"
    strip_public_prefix,  # "/knai/login" -> "/login" (router.url.path carries it)
    public_prefix,  # "/knai" or ""
    app_slug,  # "knai" or ""
)


class DownloadState(rx.State):
    @rx.event
    def go_to_login(self) -> Any:
        if strip_public_prefix(self.router.url.path) == "/login":
            return None
        return rx.redirect("/login")  # app relative: React Router adds the prefix


def download_link(diagram_id: int) -> rx.Component:
    return rx.fragment(
        rx.image(src=public_path("/img/logo.svg")),
        rx.el.a("Download", href=public_path(f"/api/diagrams/{diagram_id}/xml")),
        rx.link("Login", href="/login"),  # app relative as well
    )
```

## Browser storage keys

**Every browser storage key in any app or package uses `app_storage_key()`:**

```python
# app/storage_examples.py
import json
from typing import Any

import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication.states import app_storage_key

# One constant for writer and reader, so that they can't drift apart
RESULT_STORAGE_KEY = app_storage_key("my-result")


class ResultState(rx.State):
    result: str = rx.LocalStorage(name=RESULT_STORAGE_KEY, sync=True)

    @rx.event
    def write_from_js(self) -> Any:  # e.g. in an OAuth popup
        key, value = json.dumps(RESULT_STORAGE_KEY), json.dumps("done")
        return rx.call_script(f"localStorage.setItem({key}, {value})")


def sidebar() -> rx.Component:
    return mn.scroll_area.stateful(
        mn.text("Content"), persist_key=app_storage_key("navbar_scroll_area")
    )
```

Rules:

- Never a literal `rx.LocalStorage(name="...")`, `rx.SessionStorage(name="...")`,
  `rx.Cookie(name="...")` or `localStorage.setItem("...")`.
- Names are resolved at import time and baked into the frontend export. Re-export
  after changing `frontend_path` or the prefix settings. Leftover unprefixed keys
  in the browser come from older builds or other apps and are harmless.
- Reflex-owned keys cannot be prefixed: sessionStorage `token`, localStorage
  `theme` / `last_compiled_theme`, `react-router-scroll-positions`.

## OAuth redirect URLs

- `redirect_url` defaults to `<public_base_url>/oauth/<provider>/callback`, or to the
  address of `oauth_router` in a FastAPI app.
  **Leave it unset.** An explicit value is used verbatim and skips the prefix;
  the callback then lands outside the app ("The server is configured with a
  public base URL of /knai/ ...").
- Register the prefixed callback at the provider. GitHub accepts any subpath of
  the registered URL, so registering the origin root covers all prefixes.
- MCP OAuth (appkit-assistant) uses its own callback `/assistant/mcp/callback`
  and handoff key `app_storage_key("mcp-oauth-result")`.

Tests: [testing.md](testing.md#path-prefix).
