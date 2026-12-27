# Reflex example

This app is made with [Reflex](https://reflex.dev), so it is written in Python only. The
login page, the user administration, the profile and the guards come from `appkit-user`.
The app adds its own layout, a page with notes and two roles. The source code is in
[examples/reflex-notes](https://github.com/jenreh/appkit-user/tree/main/examples/reflex-notes).

## Start the app

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.14 or newer if you don't
have it.

```sh
git clone https://github.com/jenreh/appkit-user.git
cd appkit-user/examples/reflex-notes
uv run appkit-auth init-db-key
uv run python -m notes_app.seed
uv run reflex run
```

In the root of the repository, `task example:reflex` does the same with one command.

1. `init-db-key` creates the key that encrypts some columns of the database. It writes the
   key to `.env`.
2. `notes_app.seed` creates the database `notes.db` with four users and three notes. All
   users get the password `Demo-Password-1`.
3. `reflex run` builds the pages and starts the app. The first start takes longer, because
   Reflex downloads the packages for the browser.

To start again with fresh data, stop the app, delete `notes.db` and run `notes_app.seed`
again.

> [!NOTE]
> The pages of `appkit-user` are in German, e.g. the login and the user table. The pages of
> this example are in English.

## Sign in

Open <http://localhost:3000> and sign in with these values:

- Email address: `erin@example.com`
- Password: `Demo-Password-1` <!-- betterleaks:allow -->

All demo users have the password `Demo-Password-1`.

If the login says that the email address or the password is wrong, run
`uv run python -m notes_app.seed` again. It gives all demo users this password, also users
that an older version of the seed created with another password.

## Try passkeys

1. Sign in with your password and open **Profile** in the header.
2. In **Passkeys**, enter a name, such as `Work laptop`, and choose
   **Passkey hinzufügen**. Follow the browser prompt to save the credential.
3. Add another passkey on another device. Both appear in the list. You can rename
   them and delete them after confirmation. To replace one, add its replacement
   before deleting the old one.
4. Sign out and choose **Mit Passkey anmelden**, the first sign-in option with a
   fingerprint icon. Choose your account in the browser prompt.

The shared login page and `user_profile_view()` provide these controls when
`authentication.passkeys` is configured. The example needs no separate passkey
state or REST router. The browser uses WebAuthn, and the handlers use the same
service as the FastAPI example. See [Passkeys](../user/passkeys.md) for the
registration and login diagrams.

The RP ID is `localhost`. The allowed origins are `http://localhost:3000` for
development and `http://localhost:8010` for a local production run. Open the app
under `localhost`, using a browser and authenticator that support passkeys. For
deployment, change the RP ID to your hostname and allow the exact HTTPS address
of your frontend. Credentials registered for `localhost` will not work there.

## Things to try

| Sign in as | What you see |
| --- | --- |
| `erin@example.com` | There is a form to add notes. Only Erin's own notes have a delete button. |
| `vic@example.com` | The notes are there, but no form to add one. |
| `nora@example.com` | The login is refused, because nobody has approved the account. |
| `ada@example.com` | All notes have a delete button. The link "Users" leads to the user table, where Ada can approve Nora and change roles. The link "Apps" leads to the [apps without a user](../user/clients.md). |

Sign in as Erin and open <http://localhost:3000/admin/users>. The link to this page is
hidden, but everyone can type the address. The page shows no user, because the server
refuses to send them.

## How it is built

![The browser sends events to the event guard. It passes them to the states of the library or to states.py. states.py first asks is_authenticated who the user is, checks the permission, and then notes.py reads or writes the notes. The services and notes.py use the same SQLite file](../diagrams/example-reflex-parts.svg)

The blue parts come from `appkit-user` and `appkit-auth`. Everything else belongs to this
example.

In a Reflex app, the browser does not call REST routes. Each click sends an event to the
server. The event runs a function of a state, which is called a handler. Then the server
sends the changed values back, and the page shows them.

| File | What it does |
| --- | --- |
| [configuration/config.yaml](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/configuration/config.yaml) | The settings, e.g. the address of the app and the database |
| [rxconfig.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/rxconfig.py) | The settings of Reflex. It also loads the other settings first |
| [notes_app/configuration.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/notes_app/configuration.py) | Loads `config.yaml` |
| [notes_app/roles.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/notes_app/roles.py) | Declares the roles and their permissions |
| [notes_app/notes.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/notes_app/notes.py) | The table of the notes, and the rule who may delete one |
| [notes_app/states.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/notes_app/states.py) | The handlers of the notes page, with their checks |
| [notes_app/layout.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/notes_app/layout.py) | The header of the pages, and the layout of the login page |
| [notes_app/pages.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/notes_app/pages.py) | All pages, those of this example and those of `appkit-user` |
| [notes_app/notes_app.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/notes_app/notes_app.py) | Creates the app and switches on the guards |
| [notes_app/seed.py](https://github.com/jenreh/appkit-user/blob/main/examples/reflex-notes/notes_app/seed.py) | Creates the dummy data |

### The pages

| Address | Who may open it | Content comes from |
| --- | --- | --- |
| `/` | Every signed-in user | This example |
| `/profile` | Every signed-in user | `user_profile_view` |
| `/admin/users` | Administrators | `users_table` |
| `/admin/clients` | Administrators | `clients_table` |
| `/login` | Everyone | `create_login_page` |
| `/password-reset` and `/password-reset/confirm` | Everyone | `create_password_reset_request_page` and `create_password_reset_confirm_page` |
| `/welcome` | Users who wait for approval after a login with OAuth | `create_welcome_page` |

The seed registers the app `Reporting` for the second table. To see a secret, create a
new one with the key button. This example has no token endpoint, so use the
[FastAPI example](fastapi.md#let-another-app-call-the-api) to call an API with it.

This example has no mail service. If you ask for a new password, the email is written to
the log of the app.

## How it works

### Password login

![BPMN diagram of the login. appkit-auth looks up the session. If it is valid, appkit-user opens the notes page. Otherwise the user enters email and password, and appkit-auth checks them. It creates the session, or appkit-user shows the error](../diagrams/example-reflex-login.svg)

The row in `auth_sessions` decides whether the session is valid. The browser only keeps the
token. While a page from `authenticated_page` is open, it checks the session every 60
seconds, and it prolongs the session while the user works.

### A click on "Delete"

![BPMN diagram of the checks before a note is deleted. The event guard and the decorator of appkit-user check the session. The app checks the permission, finds the note and checks the author. A failed check stops the event](../diagrams/example-reflex-event.svg)

`appkit-user` does the first two checks. The guard covers all events of the app. The
decorator `is_authenticated` asks the database each time, so a user who was locked a moment
ago is refused at once. Your handler does the other checks:

```python
@rx.event
@is_authenticated
async def delete(self, note_id: int) -> AsyncGenerator[Any]:
    user = await self._user()
    if not _may(user, WRITE_NOTES):
        yield rx.toast.error("Your role does not allow this.")
        return
    ...
```

### Hiding is not protecting

The page hides the form and the delete button with `rx.cond`, and the link "Users" with
`requires_admin`. This is only for a tidy page. A user can send each event without the
button, so each handler checks the same right again.

### The start of the app

![BPMN diagram of the start. The app loads the settings and registers the roles and pages. appkit-user switches on the guards and upgrades its tables. Then the app creates the table of the notes](../diagrams/example-reflex-start.svg)

The order has two reasons:

- `appkit-user` reads its settings when you import it, so `rxconfig.py` loads them before
  the app is imported.
- The notes refer to the users, so `register_lifespan_task(note_table_lifespan)` comes
  after `install_session_filter(app)`.

### Development and production

`reflex run` uses two ports. The pages come from port 3000, and the events go to port 8010.
In production, one port is enough:

```sh
uv run reflex run --env prod
```

The app is then at <http://localhost:8010>. Reflex serves the pages itself, so the page
guard from `add_session_guard` works too. It sends visitors without a session to the login
before they get the page. In development only the event guard works. It is enough to protect
the data, because a page gets its data through events.

## Use it in your own project

1. Add the packages. `aiosqlite` is the driver for SQLite. The example gets `appkit-user`
   from this checkout, so leave out the section `[tool.uv.sources]` of its
   `pyproject.toml`.

   ```sh
   uv add appkit-user aiosqlite
   ```

2. Copy `configuration/config.yaml` and `notes_app/configuration.py`. Set the name of your
   app and the address that your users type into the browser.
3. Import your `configuration` module in `rxconfig.py`, as this example does.
4. Copy `roles.py` and write your own roles into it.
   [Roles and permissions](../user/roles.md) has more about this.
5. Copy the two lines that switch on the guards from `notes_app.py`. Don't leave them out.

   ```python
   app = rx.App(api_transformer=add_session_guard)
   install_session_filter(app)
   ```

6. Copy the first part of `pages.py` with the pages of `appkit-user`, and change
   `layout.py` to fit your design. Put your logo into `assets/img/`.
7. Create your own pages with `authenticated_page`. Put `@is_authenticated` or
   `@requires_admin` below `@rx.event` on each handler that reads or changes protected
   data, and check the permission in the handler.
8. Leave out `seed.py`. Create the first administrator
   [with the command line](../user/reflex.md#5-create-the-database-and-the-administrator).

Before other people use your app, do these things too:

- Go through the checklist in [SECURITY.md](https://github.com/jenreh/appkit-user/blob/main/SECURITY.md).
- Set up a [mail service](../user/passwords.md#send-emails), so that users can
  reset their password.
- Use [Alembic](../user/database.md) for your own tables. `create_note_table`
  creates a missing table, but it can't change one that exists.
- Keep `.env` out of Git and back up `app-db-encryption-key`.

## If something does not work

| Problem | Reason |
| --- | --- |
| The app or `notes_app.seed` stops and misses `app-db-encryption-key` | Run `uv run appkit-auth init-db-key` first, in the folder of the example. |
| The login says that the email address or the password is wrong | Use the password `Demo-Password-1`. If it still fails, run `uv run python -m notes_app.seed` again. |
| An import of `appkit_user` fails because there is no configuration | `rxconfig.py` has to import your `configuration` module. |
| A click does nothing | Look at the log. The event guard writes a warning with the name of the handler that it stopped. |
| After the login you are on `/` and not on the page you asked for | This happens if you reload the login page before you sign in. |
| The database can't be read after you deleted `.env` | The key is gone. Delete `notes.db`, then run `init-db-key` and `notes_app.seed` again. |
| Port 8010 is in use | Reflex stops, because the port is fixed. Choose another `backend_port` in `rxconfig.py`. For a production run, also update that frontend address in `passkeys.origins`. |
| Port 3000 is in use | Reflex takes the next free port and shows the address. Change `server_port` in `config.yaml` to this port and update the development address in `passkeys.origins`. |
| The browser refuses a passkey | Open the app under `localhost`, use a supported browser and check that `passkeys.origins` includes the exact address shown in the browser. Register a new passkey if the hostname changed. |
