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

Open <http://localhost:8000>. Sign in as `erin@example.com`, who may write notes, or as
`ada@example.com`, who is the administrator. The password is the entry `demo-password` in
the file `.env`. The command for the dummy data creates it at random.

## Run the tests

```sh
uv run pytest
```
