# OAuth login

Users can sign in with an account they already have. The login page shows one
button for each provider in your configuration, next to the form for a password.

> [!NOTE]
> This page is about Reflex apps and `appkit-user`. A FastAPI app needs only step 2 and
> [another callback address](fastapi.md#oauth-login).

![The user chooses a provider and signs in there. The app checks the answer and the confirmed email address. A new user waits for approval and a known user gets a session](../diagrams/oauth-login.svg)

| Provider | `provider` | Where you register your app |
| --- | --- | --- |
| GitHub | `github` | [Developer settings](https://github.com/settings/developers) |
| Microsoft Entra ID | `azure` | [Entra admin center](https://entra.microsoft.com) |
| Google | `google` | [Google Cloud console](https://console.cloud.google.com/apis/credentials) |

## 1. Register your app at the provider

The provider asks for a callback address. Use this one:

```text
<address of your app>/oauth/<provider>/callback
```

For GitHub on your computer this is
`http://localhost:3000/oauth/github/callback`. With a
[path prefix](path-prefix.md), the prefix comes before `/oauth`.

## 2. Add the provider

Store the client id and the client secret as secrets, e.g. in `.env`, and add the
provider to `configuration/config.yaml`:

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
        tenant_id: <id of your tenant>
```

Don't set `redirect_url`. appkit-user builds the callback address from
`server_url`, `server_port` and the path prefix. It has to be the same address
that you registered.

## 3. Register the callback pages

Import the page of each provider in your app module. The import adds the route:

```python
from appkit_user.authentication.pages import (  # noqa: F401
    azure_oauth_callback_page,
    github_oauth_callback_page,
)
```

The page for Google is `google_oauth_callback_page`.

## 4. Add the icons

The buttons load their icons from the `assets/icons/` folder of your app. The
package does not contain these files.

| Provider | Light mode | Dark mode |
| --- | --- | --- |
| GitHub | `GitHub_light.svg` | `GitHub_dark.svg` |
| Microsoft | `microsoft.svg` | `microsoft_dark.svg` |
| Google | `google.svg` | `google_dark.svg` |

## Who may sign in

- A new user has to wait for an administrator. See
  [Approve new users](users.md#approve-new-users).
- The provider has to confirm the email address of the user. Otherwise the login
  is refused.
- If there is already a user with the same email address, the OAuth account is
  linked to it. This only happens if the provider confirms that the person owns
  the address.

## Microsoft Entra ID

`tenant_id` is `common` by default, which allows accounts from every company. Set
the id of your own tenant if only your colleagues should sign in.

With `common`, a login is not linked to an existing user with the same email
address, because the administrator of any other tenant can enter that address.
The login is linked only if the token has the claim `xms_edov`, which says that
the domain is verified.

Set `is_public_client: true` if you registered a public client, which has no
client secret. `client_secret` is still a required setting, so leave it empty
with `client_secret: ""`.

## Apple

The settings also accept the provider `apple`, but don't offer it to your users
yet. Apple sends its answer as a POST request when an app asks for the email
address. The callback page can't read that, and nobody has tested the login
against Apple.

## Next steps

- [Approve new users](users.md#approve-new-users)
- [Add passkeys](passkeys.md)
