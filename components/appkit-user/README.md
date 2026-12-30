<div align="center">

# appkit-user

  **User management for [Reflex](https://reflex.dev) apps, with login pages, guards and an admin page**

  ![Version](https://img.shields.io/badge/version-2.1.3-blue)
  [![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/jenreh/appkit-user/blob/main/LICENSE.md)
  [![Python](https://img.shields.io/badge/python-3.14%2B-orange)](https://www.python.org)

  [Quick start](#quick-start) • [User guide](https://github.com/jenreh/appkit-user/blob/main/docs/user/reflex.md) • [Developer guide](https://github.com/jenreh/appkit-user/blob/main/docs/developer/index.md) • [Branching](#branching)

</div>

---

Is your app made with FastAPI and not with Reflex? Then use
[appkit-auth](https://pypi.org/project/appkit-auth/). It has the same login and users as
REST routes, and appkit-user builds on it.

![A FastAPI app uses appkit-auth. A Reflex app uses appkit-user, which uses appkit-auth. appkit-auth stores the users and sessions in your database](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/packages.svg)

## Features

- Login with a password, passkey, GitHub, Microsoft Entra ID or Google
- [Passkey registration and management](https://github.com/jenreh/appkit-user/blob/main/docs/user/passkeys.md) with multiple credentials per user, and sign-in with passkeys only
- Guards for pages, Reflex event handlers and REST routes that check the session in the database
- Administrators approve new OAuth users before they get access
- Ready-made pages and components for login, password reset, user administration and the user profile
- Limits for failed logins and password reset requests
- Password reset emails through Resend or Azure Communication Services
- The `appkit-user` command, which creates the tables, the encryption key and the first administrator
- Support for several apps on one domain, each below its own path

![The browser loads pages, sends events and calls REST routes. Each way has its own guard, and all guards check the session in the database](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/overview.svg)

## Quick start

```sh
uv add appkit-user
```

Add the settings to `configuration/config.yaml`:

```yaml
app:
  database:
    encryption_key: secret:app-db-encryption-key
  authentication:
    server_url: http://localhost
    server_port: 3000
```

Create the encryption key, the tables and the first administrator:

```sh
uv run appkit-auth init-db-key
uv run appkit-auth init-db
uv run appkit-auth bootstrap-admin
```

Add the login page, a protected page and the guards to your app:

```python
import appkit_mantine as mn
import reflex as rx
from appkit_user.authentication import add_session_guard, install_session_filter
from appkit_user.authentication.states import UserSession
from appkit_user.authentication.templates import authenticated_page
from appkit_user.user_management.pages import create_login_page

create_login_page(rx.page)


@authenticated_page(route="/", title="Home")
def home() -> rx.Component:
    return mn.title("Hello ", UserSession.user.name)


app = rx.App(api_transformer=add_session_guard)
install_session_filter(app)
```

This is only an excerpt. [Reflex apps](https://github.com/jenreh/appkit-user/blob/main/docs/user/reflex.md) has the complete app with all files.

> [!NOTE]
> The texts of the pages, components and emails are in German.

## Agent skill

This repository is a plugin marketplace with one plugin, `appkit-user`, which teaches
coding agents how to use the package. The plugin lives in `agent-plugin/` and follows the
[Agent Plugins](https://agent-plugins.org) standard. In Claude Code:

```text
/plugin marketplace add jenreh/appkit-user
/plugin install appkit-user@appkit-user
```

## Documentation

- The [user guide](https://github.com/jenreh/appkit-user/blob/main/docs/user/index.md) covers installation, configuration, access rules, OAuth, user administration, emails, sessions, the database, path prefixes, the CLI and testing.
- [Migrate to 2.0](https://github.com/jenreh/appkit-user/blob/main/docs/user/migration-2.0.md) lists what to change in an app that uses an earlier version.
- The [developer guide](https://github.com/jenreh/appkit-user/blob/main/docs/developer/index.md) covers the checkout, the architecture and releases.

## Security

See [SECURITY.md](https://github.com/jenreh/appkit-user/blob/main/SECURITY.md) for the secure defaults and the checklist to go through before a deployment.

## Branching

See [BRANCHING.md](https://github.com/jenreh/appkit-user/blob/main/BRANCHING.md) for the repository branch naming policy.
