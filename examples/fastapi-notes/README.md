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

## Sign in

Open <http://localhost:8000> and sign in with these values:

- Email address: `erin@example.com`
- Password: `Demo-Password-1` <!-- betterleaks:allow -->

All demo users have the password `Demo-Password-1`.

If the login says that the email address or the password is wrong, run
`uv run python -m notes_api.seed` again. It gives all demo users this password, also users
that an older version of the seed created with another password.

## Run the tests

```sh
uv run pytest
```
