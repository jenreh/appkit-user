# Reflex example

This app is made with Reflex. It has a login, a user table, a profile and two roles. It uses
`appkit-user` and an SQLite database with dummy data.

[The documentation](https://github.com/jenreh/appkit-user/blob/main/docs/examples/reflex.md) explains how the app is built, how the login
and the checks work, and how to use the parts in your own project.

## Start the app

```sh
cd examples/reflex-notes
uv run appkit-auth init-db-key
uv run python -m notes_app.seed
uv run reflex run
```

Open <http://localhost:3000>. Sign in as `erin@example.com`, who may write notes, or as
`ada@example.com`, who is the administrator. The password is the entry `demo-password` in
the file `.env`. The command for the dummy data creates it at random.

## Run the tests

```sh
uv run pytest
```
