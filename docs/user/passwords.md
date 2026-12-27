# Passwords and emails

This page explains which passwords are accepted, how users reset a forgotten password and
how the app sends emails.

## Password rules

A password has at least 12 characters, with an upper case letter, a lower case
letter, a digit and a special character. The rules also hold for a password that
an administrator sets. The last 6 passwords can't be used again. The database
holds only a hash of each password.

## Password reset

You need the two password pages from
[Pages and layouts](pages.md#login-password-reset-and-welcome) and an email
provider. The user enters an email address and gets a link. The link works once
and only for 30 minutes.

![The user asks for a reset link. The app always shows the same answer and sends the link only to a registered address within the limit. The user sets a new password, the app checks the link and the rules, saves it and ends all sessions](../diagrams/password-reset.svg)

The page always shows the same answer, so nobody can find out which addresses are
registered. After 3 requests per hour for one address, no more emails are sent.

A new password ends all sessions of the user, and every reset link that the user
has not used yet.

## Send emails

Choose one provider in `configuration/config.yaml`. Without a provider, the app
sends no emails.

### Resend

Install the extra with `uv add "appkit-user[resend]"`, or `"appkit-auth[resend]"` in an
app without Reflex.

```yaml
app:
  authentication:
    email_provider:
      provider: resend
      api_key: secret:my-resend-api-key
      from_email: noreply@example.com
      from_name: My app
```

### Azure Communication Services

Install the extra with `uv add "appkit-user[azure]"`, or `"appkit-auth[azure]"` in an app
without Reflex.

```yaml
app:
  authentication:
    email_provider:
      provider: azure
      connection_string: secret:my-email-connection-string
      from_email: noreply@example.com
      from_name: My app
```

### Mock

`provider: mock` sends nothing. It writes the receiver, the subject and the start
of the email to the log. Use it for development.

## Your own email templates

Set `password_reset.templates_dir` to a folder with your own files. If a file is
missing there, the one from the package is used.

| File | Email | Values |
| --- | --- | --- |
| `password_reset_user_initiated.html` | The user asked for a link | `user_name`, `reset_url`, `logo_url`, `year` |
| `new_user_pending_approval.html` | A new user waits for approval | `admin_name`, `user_name`, `user_email`, `admin_url`, `logo_url`, `year` |

The files are [Jinja](https://jinja.palletsprojects.com) templates. `logo_url` is
the public address of your app, so `{{ logo_url }}/img/logo.svg` is a file from
its `assets` folder.

## Failed logins

After 5 failed logins within 15 minutes, an email address is locked for 15
minutes. The same happens to a client address after 20 failed logins, because
the people of one office often share an address. You can change the numbers in
the [configuration](configuration.md#passwords-and-emails).

Each attempt counts before its password is checked, so many requests at the same
time can't try more passwords than the limit allows. A correct password takes the
attempt back.

> [!IMPORTANT]
> Behind a proxy, set `trusted_proxy_hops` in the settings of Reflex to the number
> of proxies. Otherwise all users have the address of the proxy and lock each
> other out. For FastAPI see [Behind a proxy](fastapi.md#behind-a-proxy).

## Next steps

- [Add passkeys](passkeys.md)
- [All email settings](configuration.md#passwords-and-emails)
