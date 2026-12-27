# Reflex example

This app is made with Reflex. It has a login, a user table, a table of
apps that call an API without a user, a profile and two roles. It uses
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

In the root of the repository, `task example:reflex` does the same with one command.

## Sign in

Open <http://localhost:3000> and sign in with these values:

- Email address: `erin@example.com`
- Password: `Demo-Password-1` <!-- betterleaks:allow -->

All demo users have the password `Demo-Password-1`.

If the login says that the email address or the password is wrong, run
`uv run python -m notes_app.seed` again. It gives all demo users this password, also users
that an older version of the seed created with another password.

## Manage users and apps

Erin is an editor, so the header shows no administration. Sign out and sign in as
`ada@example.com`, the administrator, with the same password. The header then has two
more links:

| Link | Address | What you can do |
| --- | --- | --- |
| **Users** | `/admin/users` | Add, change and delete users, give them roles, and approve Nora |
| **Apps** | `/admin/clients` | Register [apps without a user](https://github.com/jenreh/appkit-user/blob/main/docs/user/clients.md), choose their permissions, create new secrets and delete them |

The seed registers the app `Reporting`. To see a secret, create a new one with the key
button. This example only manages the apps. The
[FastAPI example](https://github.com/jenreh/appkit-user/tree/main/examples/fastapi-notes) also gives them tokens
and has a route that they can call.

## Try passkeys

After signing in, open **Profile**. In **Passkeys**, enter a name and choose
**Passkey hinzufügen**. Follow the browser prompt. You can add several passkeys,
rename them and delete them here. To replace one, add its replacement before
deleting the old one.

Sign out. The email field now suggests the passkey; the fingerprint button
**Mit Passkey anmelden** works too. In **Profile** you can then turn the password
off.

`configuration/config.yaml` allows `http://localhost:3000` for development and
`http://localhost:8010` for `uv run reflex run --env prod`. If you use another port,
update `passkeys.origins` to the address shown in the browser. For another host,
also change `passkeys.rp_id` to its hostname and use HTTPS. Passkeys registered for
`localhost` will not work on another host.

## Run the tests

```sh
uv run pytest
```
