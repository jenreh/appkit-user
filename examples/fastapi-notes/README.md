# FastAPI example with a JavaScript frontend

This app has a REST API made with FastAPI and a frontend made with plain JavaScript that
needs a login. It uses `appkit-auth` and an SQLite database with dummy data.

[The documentation](https://github.com/jenreh/appkit-user/blob/main/docs/examples/fastapi.md) explains how the app is built, how the login
and the checks work, and how to use the parts in your own project.

## Start the app

```sh
cd examples/fastapi-notes
uv run appkit-auth init-db-key
uv run python -m notes_api.seed
uv run uvicorn notes_api.main:app
```

In the root of the repository, `task example:fastapi` does the same with one command.

## Sign in

Open <http://localhost:8000> and sign in with these values:

- Email address: `erin@example.com`
- Password: `Demo-Password-1` <!-- betterleaks:allow -->

All demo users have the password `Demo-Password-1`.

If the login says that the email address or the password is wrong, run
`uv run python -m notes_api.seed` again. It gives all demo users this password, also users
that an older version of the seed created with another password.

## Let another app call the API

Another service has no user. It signs in as itself with the OAuth 2.0 client
credentials grant. Register it as an administrator, then ask for a token:

```sh
uv run appkit-auth login ada@example.com
uv run appkit-auth clients create reporting --permission note:read
curl -u "<client_id>:<client_secret>" -d grant_type=client_credentials \
  http://localhost:8000/api/auth/client/token
curl -H "Authorization: Bearer <access_token>" http://localhost:8000/api/notes/count
```

Only `/api/notes/count` accepts apps, because it uses `require_caller`. All other
routes answer an app with 401.

## Try passkeys

After signing in, open **Profile**. Give a passkey a name and choose **Add passkey**.
Follow the browser prompt. You can add several passkeys, rename them and delete them,
one by one or all at once, from this view. To replace one, add its replacement before deleting the old one.

Sign out, then choose the fingerprint button **Sign in with a passkey**.

Add the passkey in this app, also if you already added one in the Reflex example. Both
run on `localhost`, so the browser offers the passkeys of both, but each app has its own
database and accepts only its own. Give them different names in your password manager, if
it lets you, to tell them apart.

The example is configured for `http://localhost:8000`. Uvicorn prints `127.0.0.1`, where
browsers refuse these passkeys, so the app redirects that address to `localhost`. If you change the port, update
`server_port` and `passkeys.origins` in `configuration/config.yaml`. For another host,
also change `passkeys.rp_id` to its hostname and use HTTPS. Passkeys registered for
`localhost` will not work on another host.

## Run the tests

```sh
uv run pytest
```
