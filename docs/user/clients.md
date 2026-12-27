# Apps without a user

Another app can call your API as itself, e.g. a nightly job or another service. There is
no user and no login page. This is the OAuth 2.0 **client credentials grant**
([RFC 6749, section 4.4](https://www.rfc-editor.org/rfc/rfc6749#section-4.4)).

You register the app once and give it a client id and a secret. It trades them for an
access token that works for 5 minutes, and sends that token with each request.

![The other app sends its client id and secret. Your API refuses them or issues an access token. The app calls a route with the token, and your API runs the route or answers 401 or 403](../diagrams/client-credentials.svg)

## 1. Add the settings and the router

The tokens are JWTs, so you need the [`jwt` settings](fastapi.md#jwt):

```yaml
app:
  authentication:
    jwt:
      signing_key: secret:app-jwt-signing-key
      audience: demo-api
```

```python
from appkit_auth.fastapi import client_token_router, clients_router

app.include_router(client_token_router, prefix="/api")  # the token endpoint
app.include_router(clients_router, prefix="/api")  # manage apps over HTTP
```

The app does not start if `client_token_router` is included and the settings are missing
or the key is unusable. In a Reflex app, include `client_token_router` in the FastAPI app
that you pass to `api_transformer`, next to your other routes.

## 2. Open routes for apps

An app gets [permissions](roles.md), not roles. No route accepts an app until you say so:

```python
from typing import Annotated

from appkit_auth.fastapi import require_caller, require_client
from appkit_auth.tokens import ClientPrincipal
from appkit_auth.users import User
from fastapi import Depends


@app.get("/api/reports")
async def reports(
    caller: Annotated[
        User | ClientPrincipal, Depends(require_caller("report:read"))
    ],
) -> list[str]: ...


@app.post("/api/imports")
async def imports(
    client: Annotated[ClientPrincipal, Depends(require_client("report:write"))],
) -> None: ...
```

| Dependency | Who may call the route |
| --- | --- |
| `require_caller("report:read")` | Users with the permission, and apps with it |
| `require_client("report:read")` | Only apps with the permission |

`ClientPrincipal` has `client_id`, `permissions` and `expires_at`. All other
dependencies, e.g. `RequiredSession` or `require_permission`, answer an app with 401.

> [!IMPORTANT]
> An app has no `user_id`. A route that accepts both has to check which one it got before
> it reads data of a user.

## 3. Register the app

The permissions have to be [declared by a role](roles.md#declare-the-roles) of your app.
There are three ways, and each needs an administrator:

| Where | How |
| --- | --- |
| Command line | `appkit-auth clients create <name> --permission report:read`, see [Command line](cli.md#manage-apps) |
| HTTP | `POST /clients` of `clients_router` |
| Reflex page | [`clients_table()`](pages.md#apps-without-a-user) |

The secret is shown once. Only its hash is stored. If it is lost or leaked, create a new
one. The old secret stops working at once.

| Route of `clients_router` | What it does |
| --- | --- |
| `GET /clients`, `GET /clients/{client_id}` | Lists or shows apps |
| `POST /clients` | Registers an app. The answer has its `client_secret` |
| `PATCH /clients/{client_id}` | Changes `name`, `permissions` or `is_active` |
| `POST /clients/{client_id}/secret` | Creates a new secret |
| `DELETE /clients/{client_id}` | Deletes an app |
| `GET /permissions` | Lists the permissions that an app can get |

## 4. Get a token

The app sends its id and secret with HTTP Basic, or as the form fields `client_id` and
`client_secret`:

```sh
curl -u "$CLIENT_ID:$CLIENT_SECRET" -d grant_type=client_credentials \
  http://localhost:8000/api/auth/client/token
```

```json
{"access_token": "…", "token_type": "bearer", "expires_in": 299, "scope": "report:read"}
```

```sh
curl -H "Authorization: Bearer $ACCESS_TOKEN" http://localhost:8000/api/reports
```

There is no refresh token. The app asks for a new token when the old one expires. With
`scope` it can ask for fewer permissions than it has, separated by spaces.

Most OAuth libraries do all of this if you give them the address of the token endpoint.

## Errors of the token endpoint

The answers follow [RFC 6749, section 5.2](https://www.rfc-editor.org/rfc/rfc6749#section-5.2),
e.g. `{"error": "invalid_client"}`, so they differ from the errors of the other routes.

| Status | `error` | Reason |
| --- | --- | --- |
| 401 | `invalid_client` | Unknown id, wrong secret or disabled app |
| 400 | `invalid_scope` | The app asked for a permission that it does not have |
| 400 | `unsupported_grant_type` | `grant_type` is not `client_credentials` |
| 400 | `invalid_request` | No `grant_type`, or the secret was sent twice |
| 429 | `invalid_client` | Too many failed attempts. `Retry-After` says how long to wait |

Failed attempts count with the [login limit](configuration.md), per client id and per
address. So someone who knows a client id can lock that app out for a while.

> [!IMPORTANT]
> A token is checked without the database. If you disable or delete an app, or change its
> permissions, the tokens that it already has work until they expire. Keep
> `access_token_minutes` short.
