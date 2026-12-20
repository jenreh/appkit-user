# Configuration

The settings are in the `authentication` section of `configuration/config.yaml`.
The class is `appkit_user.configuration.AuthenticationConfiguration`.

```yaml
app:
  authentication:
    server_url: https://app.example.com
    server_port: 443
```

`server_url` and `server_port` are required. The package
[appkit-commons](https://github.com/jenreh/appkit-commons/blob/main/docs/user/configuration.md)
loads the file. Its documentation explains profiles, environment variables and
`secret:` values.

> [!IMPORTANT]
> Register the settings before you import `appkit_user.authentication.states` or
> a module that uses it. [Get started](index.md#3-load-the-settings) shows how.

## Address

| Setting | Default | Meaning |
| --- | --- | --- |
| `server_url` | required | Address of the app as your users see it |
| `server_port` | required | Its port. `0` and the default port of the scheme are left out of links |

The links in emails and the OAuth callback addresses are built from these two
values and the [path prefix](path-prefix.md).

## Sessions

| Setting | Default | Meaning |
| --- | --- | --- |
| `session_timeout` | `25` | Minutes without use until a session ends |
| `auth_token_refresh_delta` | `10` | Minutes after which a page in use renews its session |
| `session_monitor_interval_seconds` | `60` | How often an open page checks its session |
| `session_cookie_name` | derived | Name of the session cookie |
| `session_cookie_secure` | `true` | Send the cookie only over HTTPS. Browsers make an exception for `localhost` |
| `storage_key_prefix` | derived | Prefix of the keys in the local storage of the browser |

The two derived values come from the [path prefix](path-prefix.md).

## Access

| Setting | Default | Meaning |
| --- | --- | --- |
| `public_routes` | login, password reset and OAuth callbacks | Routes that need no session |
| `protected_routes` | `[]` | Routes that need a session although a public route matches |
| `public_states` | `[]` | States whose handlers need no session, as dotted class paths |
| `session_filter_enabled` | `true` | Switches the page and event guards on or off |
| `session_filter_state` | `true` | Decide by the handler of an event instead of its page |

The lists accept the wildcard `*`, e.g. `/blog/*`. Setting `public_routes`
replaces the default, so repeat the default routes in your list:

```yaml
app:
  authentication:
    public_routes:
      - /login
      - /password-reset
      - /password-reset/confirm
      - /oauth/*/callback
      - /blog/*
```

[Access rules](access.md) explains these settings.

## Database

| Setting | Default | Meaning |
| --- | --- | --- |
| `auto_migrate` | `true` | Create and [upgrade the tables](database.md#create-and-upgrade-the-tables) when the app starts. If it is off, the app does not start on outdated tables |

## New users

| Setting | Default | Meaning |
| --- | --- | --- |
| `require_admin_approval` | `true` | New OAuth users wait until an administrator approves them |
| `welcome_route` | `/welcome` | Page that waiting users see |
| `user_admin_route` | `/admin/users` | Link in the email to the administrators |
| `oauth_providers` | `[]` | See [OAuth login](oauth.md) |

## Passwords and emails

| Setting | Default | Meaning |
| --- | --- | --- |
| `email_provider` | none | See [send emails](passwords.md#send-emails) |
| `password_reset.token_expiry_minutes` | `30` | How long a reset link works |
| `password_reset.max_requests_per_hour` | `3` | Reset requests per email address |
| `password_reset.templates_dir` | none | Folder with your own email templates |
| `login_rate_limit.enabled` | `true` | Limit failed password logins |
| `login_rate_limit.max_attempts` | `5` | Failed logins per email address |
| `login_rate_limit.max_attempts_per_client` | `20` | Failed logins per client address |
| `login_rate_limit.window_minutes` | `15` | Time in which failed logins are counted |
| `login_rate_limit.lockout_minutes` | `15` | How long further logins are refused |
