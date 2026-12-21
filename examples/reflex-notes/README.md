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

## Sign in

Open <http://localhost:3000> and sign in with these values:

- Email address: `erin@example.com`
- Password: `Demo-Password-1` <!-- betterleaks:allow -->

All demo users have the password `Demo-Password-1`.

If the login says that the email address or the password is wrong, run
`uv run python -m notes_app.seed` again. It gives all demo users this password, also users
that an older version of the seed created with another password.

## Run the tests

```sh
uv run pytest
```
