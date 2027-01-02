# Configuration

## Contents

- [Settings](#settings)
- [Settings of a Reflex app](#settings-of-a-reflex-app)
- [OAuth providers](#oauth-providers)
- [Client IP behind a proxy](#client-ip-behind-a-proxy)
- [Login throttle](#login-throttle)
- [Forced password reset](#forced-password-reset)

## Settings

These work in every app. `AuthConfiguration` and `AuthenticationConfiguration` read them:

```yaml
app:
  authentication:
    server_url: http://localhost # required
    server_port: 8080            # required; 0 or the scheme default is dropped
    # frontend_url: https://app.example.com  # frontend outside of this app
    trusted_origins: []          # other origins that may write with the cookie
    session_timeout: 25          # minutes
    roles_module: my_app.roles   # registers the AccessPolicy; read by the CLI only
    session_cookie_secure: true  # false only for non-TLS hosts other than localhost
    require_admin_approval: true # new OAuth users start without access
    user_admin_route: /admin/users  # link in the admin notification email
    # session_cookie_name: ""    # "" = derived from the path prefix
    auto_migrate: true           # create and upgrade auth_* tables at the start
    oauth_providers: []          # see below
    email_provider:              # sends reset and approval emails
      provider: resend           # resend | azure | smtp | mock
                                 # resend and azure need the extra of the same name
      from_email: noreply@example.com
      from_name: AppKit
      api_key: secret:my-resend-api-key
    email_login_approval:
      enabled: false             # mount email_approval_router on the host when enabled
      link_timeout_minutes: 5    # from the browser request, also limits approved sign-in
    password_reset:
      token_expiry_minutes: 30
      max_requests_per_hour: 3
      confirm_route: /password-reset/confirm  # page that the reset link opens
    login_rate_limit:
      enabled: true
      max_attempts: 5            # per normalized email within window_minutes
      max_attempts_per_client: 20  # per client IP (offices share one address)
      window_minutes: 15
      lockout_minutes: 15
    # jwt:                       # off by default, see fastapi.md
    #   signing_key: secret:app-jwt-signing-key
    #   audience: my-api
```

Only `server_url` and `server_port` are required. Write the others only to change
them. The SMTP provider takes `host`, `port` (defaults to 587), and `username`
and `password` as secret references. It requires certificate-verified STARTTLS. Set
`inline_favicon` to a local PNG if your email layout uses `favicon_url`.

## Settings of a Reflex app

Only `AuthenticationConfiguration` of appkit-user knows these. **Leave them out of a
FastAPI app**: `AuthConfiguration` refuses unknown settings, so the app would not start.

```yaml
app:
  authentication:
    auth_token_refresh_delta: 10 # minutes; active users are prolonged this often
    session_monitor_interval_seconds: 60
    welcome_route: /welcome      # where pending users are fenced to
    # storage_key_prefix: ""     # "" = derived from frontend_path, [A-Za-z0-9_]*
    public_routes:               # fnmatch globs, app relative; all else default-deny
      - /login
      - /password-reset
      - /password-reset/confirm
      - /oauth/*/callback
    protected_routes: []         # globs guarded even if a public_routes glob matches
    session_filter_enabled: true # kill switch for the guard
    session_filter_state: true   # gate WS events by handler, not route
    public_states: []            # dotted class paths of states public pages use
```

`public_routes` are matched against the route **without** the path prefix. Never
write `/knai/login` there. Your list replaces the default one, so repeat the four
routes above, or nobody can open the login page. What the access settings do is explained in
[access-control.md](access-control.md).

## OAuth providers

```yaml
app:
  authentication:
    oauth_providers:
      - provider: github
        client_id: secret:my-github-client-id
        client_secret: secret:my-github-client-secret
      - provider: azure
        client_id: secret:my-azure-client-id
        client_secret: secret:my-azure-client-secret
        tenant_id: <tenant id>   # default "common" allows every company
```

- Providers: `github`, `azure`, `google`. `apple` is accepted by the settings but
  its callback does not work reliably yet; don't offer it.
- **Leave `redirect_url` unset.** An explicit value skips the path prefix
  ([path-prefix.md](path-prefix.md#oauth-redirect-urls)).
- Azure public client (PKCE only): `is_public_client: true` and
  `client_secret: ""`.

The rest depends on the app:

| | Reflex | FastAPI |
| --- | --- | --- |
| Routes | Import `appkit_user.authentication.pages` in `app.py` ([setup.md](setup.md#wiring)) | Include `oauth_router` |
| Callback to register at the provider | `<public_base_url>/oauth/<provider>/callback` | `<public_base_url><prefix of the router>/auth/oauth/<provider>/callback` |
| Icons | The app's `assets/icons/`: `GitHub_light.svg`, `GitHub_dark.svg`, `microsoft.svg`, `microsoft_dark.svg`, `google.svg`, `google_dark.svg` | Belong to the frontend |

## Client IP behind a proxy

FastAPI: start uvicorn with `--proxy-headers --forwarded-allow-ips <address of the
proxy>`.

Reflex ignores `X-Forwarded-For` unless `trusted_proxy_hops` is set in the Reflex config, so `router.session.client_ip` is the proxy address by default.
Set it to the number of trusted proxies before using the client IP for logging or
rate limits. `router.headers.cookie` keeps every repeated cookie header; parse it
with `unquote` like the session cookie.

## Login throttle

`LoginService` in `appkit_auth.login` consults the throttle before checking the
password, for the Reflex login and for the REST routes. A
locked email or client is refused and no password check runs: with a toast in Reflex, with
429 `locked` and `Retry-After` in the REST routes. Only
`invalid_credentials` counts as a failure; success clears the email's counter.
Configure it with `login_rate_limit` instead of counting failures in the app.

Counters are rows in `auth_login_throttle` (SHA-256 keys, fixed window), so
workers and restarts share them.
`SessionCleanupService` prunes stale rows. Behind a proxy, set the
[client IP](#client-ip-behind-a-proxy) up, or all users share the proxy's bucket. In a
Reflex app, `rxconfig.py` has to pass `reflex.trusted_proxy_hops` on
([path-prefix.md](path-prefix.md)).

## Forced password reset

If the password is correct but `needs_password_reset` is set, no session is
created. The login issues an `ADMIN_FORCED` reset token. Reflex redirects to
`/password-reset/confirm?token=...`. The REST login answers 403
`password_reset_required` with the token in `reset_token`.

## Passkeys

Optional `passkeys` enables passkey login and profile management. It defaults to
`None`. Set `rp_id` and `rp_name`, and configure WebAuthn origins for your frontend.
Read [passkeys.md](passkeys.md) before enabling it or changing its settings.
