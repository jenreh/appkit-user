# Single-page apps

A single-page app (SPA) runs in the browser and gets its data from your API, e.g. an app
made with React or Vue. This page explains the login between the SPA and a
[FastAPI app](fastapi.md) with `appkit-auth`.

The session is in a cookie that scripts can't read. So a script that an attacker brings
into your page can't steal it. Don't use the bearer tokens or JWTs for an SPA, because
you would have to store them where scripts can read them.

![The browser signs in and gets a cookie. It sends the cookie with each request, and the API looks up the session in the database. The app prolongs the session while the user works. The logout deletes the session and the cookie](../diagrams/spa.svg)

## Where the SPA may run

| SPA | API | Works |
| --- | --- | --- |
| `https://example.com` | `https://example.com/api` | Yes |
| `https://app.example.com` | `https://api.example.com` | Yes, with the settings below |
| `http://localhost:5173` | `http://localhost:8000` | Yes, with the settings below |
| `https://example.com` | `https://example.org` | No. Browsers don't send the cookie to another site |

## Settings

If the SPA has another address than the API, tell the API about it:

```yaml
app:
  authentication:
    server_url: https://api.example.com
    server_port: 443
    frontend_url: https://app.example.com
    trusted_origins:
      - https://app.example.com
```

- `trusted_origins` lists the addresses whose pages may call the API with the cookie.
  Write scheme, host and port. Wildcards are refused.
- `frontend_url` is the start of the links in emails, and the browser returns there after
  an OAuth login.

`add_cors` allows the browser to make these calls. It reads `trusted_origins`:

```python
from appkit_auth.fastapi import add_cors, auth_router, oauth_router, password_router
from fastapi import FastAPI

import demo.configuration  # noqa: F401  loads the settings first

app = FastAPI()
add_cors(app)
app.include_router(auth_router, prefix="/api")
app.include_router(oauth_router, prefix="/api")
app.include_router(password_router, prefix="/api")
```

For development, put `http://localhost:5173` into a
[profile](https://github.com/jenreh/appkit-commons/blob/main/docs/user/configuration.md).
Open the SPA under `localhost` and not under `127.0.0.1`, because for a browser these
are two sites.

## Call the API

One function is enough for all calls. `credentials: "include"` makes the browser send
the cookie to the other address:

```js
const API = "http://localhost:8000/api";

async function api(method, path, body) {
  const response = await fetch(API + path, {
    method,
    credentials: "include",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.ok) {
    return response.status === 204 ? null : response.json();
  }
  const { detail } = await response.json();
  throw Object.assign(new Error(detail.message), { status: response.status, detail });
}
```

Every answer is JSON, also an error. Decide by `detail.code`, because the message may
change. [Errors](fastapi.md#errors) lists the codes.

You can create a typed client from the OpenAPI schema at `/openapi.json`. The names of the
operations, e.g. `auth_login`, stay the same.

## Start of the SPA

Ask who is signed in:

```js
async function currentSession() {
  try {
    return await api("GET", "/auth/me");
  } catch (error) {
    if (error.status === 401) return null; // show the login page
    throw error;
  }
}
```

```json
{
  "user": {
    "user_id": 1, "name": "Ada", "email": "ada@example.com", "avatar_url": "",
    "is_verified": true, "is_active": true, "is_admin": false,
    "needs_password_reset": false, "roles": ["editor"]
  },
  "permissions": ["report:read", "report:write"],
  "expires_at": "2026-12-20T10:25:00Z"
}
```

- If `is_verified` is `false`, the user still waits for an administrator. Show a page that
  says so. All other routes answer `403` with the code `approval_pending`.
- Use `permissions` to hide what the user can't do, e.g. a button. This protects nothing.
  The API has to check the same [permission](roles.md) in the route.

## Login with a password

```js
async function login(email, password) {
  try {
    return await api("POST", "/auth/login", { email, password }); // like /auth/me
  } catch (error) {
    const { detail } = error;
    if (!detail) throw error; // the API did not answer
    if (detail.code === "password_reset_required") {
      return showNewPasswordForm(detail.reset_token);
    }
    return showError(detail.code);
  }
}
```

| `code` | What to show |
| --- | --- |
| `invalid_credentials` | The email address or the password is wrong |
| `locked` | There were too many failed logins. The header `Retry-After` has the seconds to wait |
| `inactive` | An administrator has locked the account |
| `not_verified` | An administrator has to approve the account first |
| `password_reset_required` | A form for a new password. Send it with the `reset_token` to `/auth/password/reset-confirm`, then sign in again |

## Login with OAuth

`GET /auth/oauth/providers` lists the providers for your buttons. A button opens the
address in the same window, because the user signs in at the provider:

```js
function loginWith(provider) {
  const next = encodeURIComponent("/reports");
  window.location.href = `${API}/auth/oauth/${provider}/login?next=${next}`;
}
```

Afterwards the browser is at `next`, below `frontend_url`, and has the cookie. `next` can
only be a path of your SPA. After a failure the browser is at `/login?error=<code>`.

| `error` | Reason |
| --- | --- |
| `access_denied` | The user has cancelled the login |
| `email_not_confirmed` | The provider does not confirm the email address |
| `account_exists` | There is a user with this address already, and the provider does not confirm who owns it |
| `account_inactive` | An administrator has locked the account |
| `invalid_state` | The login took too long, or was started in another browser |
| `provider_error`, `login_failed` | Something else went wrong. The log of the API has the details |

## Forgotten password

1. Send `{"email": "…"}` to `/auth/password/reset-request`. The answer is always `202`, so
   nobody finds out which addresses are registered.
2. The link in the email leads to `<frontend_url>/password-reset/confirm?token=…`. You can
   change the path with `password_reset.confirm_route`.
3. Send `{"token": "…", "new_password": "…"}` to `/auth/password/reset-confirm`.

If a new password is too weak, the code is `invalid_password`. `rules` lists what is
missing, e.g. `["length", "digit"]`. The other values are `uppercase`, `lowercase` and
`special`.

## Keep the session alive

A session ends 25 minutes after the login, unless the SPA prolongs it. Do so while the
user works with the page:

```js
let active = false;
for (const name of ["pointerdown", "keydown"]) {
  window.addEventListener(name, () => (active = true));
}
setInterval(async () => {
  if (!active) return;
  active = false;
  await api("POST", "/auth/session/prolong").catch(() => showLogin());
}, 10 * 60 * 1000);
```

Every call can answer `401`, e.g. because an administrator has locked the user. Show the
login page then.

## Logout

`POST /auth/logout` ends the session and deletes the cookie. A password change ends all
sessions of the user, so show the login page after it.

## Protection against other sites

A page of another site could make the browser of your user send a request, and the
browser would add the cookie. `appkit-auth` refuses such a request with the code
`origin_refused`. It compares the header `Origin`, which browsers add to every request
that changes something, with the address of the API and `trusted_origins`.

This only covers `POST`, `PUT`, `PATCH` and `DELETE`. A `GET` route must therefore never
change anything.

## Before you deploy

- Serve the SPA and the API over HTTPS, and keep `session_cookie_secure` on.
- Remove the addresses of your development computers from `trusted_origins`.
- Go through the [checklist](https://github.com/jenreh/appkit-user/blob/main/SECURITY.md).
