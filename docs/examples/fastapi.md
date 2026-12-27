# FastAPI example with a JavaScript frontend

This app has a REST API made with [FastAPI](https://fastapi.tiangolo.com) and a frontend
made with plain JavaScript. The frontend shows nothing before the login. The login, the
sessions and the user administration come from `appkit-auth`. The source code is in
[examples/fastapi-notes](https://github.com/jenreh/appkit-user/tree/main/examples/fastapi-notes).

## Start the app

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.14 or newer if you don't
have it.

```sh
git clone https://github.com/jenreh/appkit-user.git
cd appkit-user/examples/fastapi-notes
uv run appkit-auth init-db-key
uv run python -m notes_api.seed
uv run uvicorn notes_api.main:app
```

In the root of the repository, `task example:fastapi` does the same with one command.

1. `init-db-key` creates the key that encrypts some columns of the database. It writes the
   key to `.env`.
2. `notes_api.seed` creates the database `notes.db` with four users and three notes. All
   users get the password `Demo-Password-1`.
3. `uvicorn` starts the app.

The API has its own documentation at <http://localhost:8000/docs>.

To start again with fresh data, stop the app, delete `notes.db` and run `notes_api.seed`
again.

## Sign in

Open <http://localhost:8000> and sign in with these values:

- Email address: `erin@example.com`
- Password: `Demo-Password-1` <!-- betterleaks:allow -->

All demo users have the password `Demo-Password-1`.

If the login says that the email address or the password is wrong, run
`uv run python -m notes_api.seed` again. It gives all demo users this password, also users
that an older version of the seed created with another password.

## Let another app call the API

`GET /api/notes/count` uses `require_caller`, so another app may call it too. Register one
and ask for a token, as [Apps without a user](../user/clients.md) describes:

```sh
uv run appkit-auth login ada@example.com
uv run appkit-auth clients create reporting --permission note:read
curl -u "<client_id>:<client_secret>" -d grant_type=client_credentials \
  http://localhost:8000/api/auth/client/token
curl -H "Authorization: Bearer <access_token>" http://localhost:8000/api/notes/count
```

This example makes a new signing key at each start, so it needs no setup.

## Try passkeys

1. Sign in with your password and open **Profile** in the header.
2. Enter a name, such as `Work laptop`, and choose **Add passkey**. Follow the
   browser prompt to save the credential on your device or security key.
3. Add another passkey on another device. Both appear in the list. Use **Rename**
   to change a name or **Delete** to remove a passkey after confirmation.
4. Sign out and choose **Sign in with a passkey**, the fingerprint button in the
   list of other sign-in options. Choose your account in the browser prompt.

You do not need to enter an email address for passkey login. To replace a passkey,
add the replacement before deleting the old one.

The example sets `passkeys.rp_id` to `localhost` and allows the origin
`http://localhost:8000`. Open that address, including the hostname `localhost`.
Passkeys need a supported browser and an authenticator with user verification.
For deployment, change the RP ID to your hostname and set the allowed origin to
the exact HTTPS address of the frontend. See [Passkeys](../user/passkeys.md).

## Things to try

| Sign in as | What you see |
| --- | --- |
| `erin@example.com` | There is a form to add notes. Only Erin's own notes have a delete button. |
| `vic@example.com` | The notes are there, but no form to add one. |
| `nora@example.com` | The login is refused, because nobody has approved the account. |
| `ada@example.com` | All notes have a delete button. Below them is the list of users, where Ada can approve Nora. |

The frontend hides what a user can't do, but the API decides. To see this, sign in as Vic,
open the console of the browser and send a note without the form:

```js
await fetch("/api/notes", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ text: "Hello" }),
}).then((response) => response.json());
```

The answer has the code `permission_denied`, and no note is added.

## How it is built

![The browser calls the authentication, passkey, user and note routes with a cookie. The routers use the services of appkit-auth. The note routes first ask require_permission, then notes.py reads or writes the notes. The services and notes.py use the same SQLite file](../diagrams/example-fastapi-parts.svg)

The blue parts come from `appkit-auth`. Everything else belongs to this example. `main.py` also
sends the files of the frontend to the browser, so the page and the API have the same
address.

| File | What it does |
| --- | --- |
| [configuration/config.yaml](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/configuration/config.yaml) | The settings, e.g. the address of the app and the database |
| [notes_api/configuration.py](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/notes_api/configuration.py) | Loads the settings |
| [notes_api/roles.py](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/notes_api/roles.py) | Declares the roles and their permissions |
| [notes_api/notes.py](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/notes_api/notes.py) | The table of the notes, and the rule who may delete one |
| [notes_api/routes.py](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/notes_api/routes.py) | The routes of the notes, each with the permission it needs |
| [notes_api/main.py](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/notes_api/main.py) | Puts the parts together |
| [notes_api/seed.py](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/notes_api/seed.py) | Creates the dummy data |
| [frontend/api.js](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/frontend/api.js) | One function for all calls, and how it handles errors |
| [frontend/app.js](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/frontend/app.js) | The login form, profile with passkeys, notes and list of users |
| [frontend/passkeys.js](https://github.com/jenreh/appkit-user/blob/main/examples/fastapi-notes/frontend/passkeys.js) | Calls the browser's WebAuthn API and converts binary values to and from base64url |

## How it works

### Password login

![BPMN diagram of the login. The API looks up the session. If it is valid, the frontend loads the notes. Otherwise the user enters email and password, and the API checks them. It creates the session and sets the cookie, or the frontend shows the error](../diagrams/example-fastapi-login.svg)

The frontend asks `/api/auth/me` first, because the cookie of an earlier login may still
belong to a valid session. This is why you stay signed in after a reload.

The session is in a cookie with the attribute `HttpOnly`. The browser sends it with each
request, but scripts can't read it. So a script that an attacker brings into the page can't
steal the session.

### Passkey login and the profile

`main.py` mounts `passkey_router` at `/api`, beside `auth_router`. The frontend asks
`/api/auth/passkeys/login/options` for a challenge. `passkeys.js` passes the options
to `navigator.credentials.get()` and sends the signed response to
`/api/auth/passkeys/login/verify`. The API creates the same session cookie as
password login, so the notes and their permission checks work in the same way.

The Profile view asks for registration options while the user is signed in, then
calls `navigator.credentials.create()`. The API stores the public credential and
its name. The private key stays with the authenticator. List, rename and delete
requests use the current user's session.

The [passkey documentation](../user/passkeys.md#registration-in-this-implementation) shows both flows in
diagrams and lists the REST routes.

### A protected request

This is what happens before a note is deleted.

![BPMN diagram of the checks before a note is deleted. appkit-auth checks the origin, the session and the permission. The app finds the note and checks the author. A failed check ends with 403, 401 or 404](../diagrams/example-fastapi-request.svg)

`appkit-auth` does the first three checks. One parameter of the route is enough for
them:

```python
type NoteWriter = Annotated[User, Depends(require_permission(WRITE_NOTES))]


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(note_id: int, user: NoteWriter) -> None: ...
```

The last two checks are about your own data, so only your app can do them. This example
does it in `notes.py`.

### The end of a session

A session ends 25 minutes after it was last prolonged. While the user works with the page,
the frontend calls `/api/auth/session/prolong` every 10 minutes. If the session has ended,
the next call gets the code `not_authenticated`, and `api.js` shows the login again.

"Sign out" deletes the row in `auth_sessions` and the cookie. A copy of the cookie is then
useless too.

### A new user

![BPMN diagram of the approval. The login of a new user is refused with not_verified. An administrator approves the user. The API checks the administrator and sets is_verified. Then the user can sign in](../diagrams/example-fastapi-approval.svg)

The approval is for users who sign up by themselves with
[OAuth](../user/oauth.md). If an administrator creates a user, the user can be
approved from the start.

### The start of the app

`main.py` gives FastAPI a `lifespan`, which runs before the first request is answered:

1. Importing `notes_api.configuration` loads the settings, and `notes_api.roles` registers
   the roles.
2. `user_database_lifespan` creates the tables of `appkit-auth` or upgrades them to the
   installed version.
3. `create_note_table` creates the table of the notes. It comes second, because the notes
   refer to the users.

## Use it in your own project

1. Add the packages. `aiosqlite` is the driver for SQLite. The example gets `appkit-auth`
   from this checkout, so leave out the section `[tool.uv.sources]` of its
   `pyproject.toml`.

   ```sh
   uv add appkit-auth aiosqlite uvicorn
   ```

2. Copy `configuration/config.yaml` and `notes_api/configuration.py`. Set the name of your
   app and the address that your users type into the browser.
3. Copy `roles.py` and write your own roles into it. Name a permission after what it
   allows, e.g. `invoice:approve`. [Roles and permissions](../user/roles.md) has
   more about this.
4. Copy the `lifespan` and the calls of `include_router` from `main.py`.
5. Add `Depends(require_permission(...))` to each of your routes. FastAPI does not protect
   a route on its own, so a route without it is open to everyone.
6. Copy `api.js`, and keep the upper half of it. For passkeys, also copy `passkeys.js`
   and the login and profile handlers from `app.js`. Set the RP ID and origins for
   your frontend. If the frontend has another address than the API, read
   [Single-page apps](../user/spa.md) for the settings.
7. Leave out `seed.py`. Create the first administrator
   [with the command line](../user/fastapi.md#4-create-the-administrator-and-start-the-app).
   This user has to choose a new password at the first login, so your app also needs the
   `password_router` and [a form for it](../user/fastapi.md#the-first-login). This
   example has neither, because the demo users can keep their password.

Before other people use your app, do these things too:

- Go through the checklist in [SECURITY.md](https://github.com/jenreh/appkit-user/blob/main/SECURITY.md).
- Use [Alembic](../user/database.md) for your own tables. `create_note_table`
  creates a missing table, but it can't change one that exists.
- Keep `.env` out of Git and back up `app-db-encryption-key`.

## If something does not work

| Problem | Reason |
| --- | --- |
| The app or `notes_api.seed` stops and misses `app-db-encryption-key` | Run `uv run appkit-auth init-db-key` first, in the folder of the example. |
| The login says that the email address or the password is wrong | Use the password `Demo-Password-1`. If it still fails, run `uv run python -m notes_api.seed` again. |
| The login works, but the next call answers `401` | Open the app under `localhost`. A browser may refuse the cookie on another address without HTTPS. |
| A call answers `403` with `origin_refused` | The page has another address than `server_url` and `server_port`. Add it to [`trusted_origins`](../user/configuration.md#address). |
| The login answers `429` | There were too many failed logins. Wait for the time that the page shows. |
| The database can't be read after you deleted `.env` | The key is gone. Delete `notes.db`, then run `init-db-key` and `notes_api.seed` again. |
| Port 8000 is in use | Start `uvicorn` with `--port 8001`, change `server_port` in `config.yaml` and set `passkeys.origins` to `http://localhost:8001`. |
| The browser refuses a passkey | Open `http://localhost:8000`, use a supported browser and check `passkeys.rp_id` and `passkeys.origins`. Register a new passkey if the hostname changed. |
