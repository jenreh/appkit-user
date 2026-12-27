# Examples

Two small apps show how to use the packages of this project. Both are the same app,
so you can compare them. A team shares notes, and what a user may do depends on the role.

| Example | Made with | Package | Read it if you build |
| --- | --- | --- | --- |
| [fastapi-notes](fastapi.md) | FastAPI and plain JavaScript | `appkit-auth` | An API, or a frontend with a FastAPI backend |
| [reflex-notes](reflex.md) | Reflex | `appkit-user` | A web app in Python only |

Each example has its own page. It explains how to start the app, how the login and the
checks work, and how to move the parts into your own project.

## What both examples show

- A login with an email address and a password
- A fingerprint button for passkey login, and a profile where users manage several passkeys
- Pages and data that only signed-in users can reach
- Two roles with permissions, and an administrator
- A rule of the app itself, which says that only the author may delete a note
- The approval of a new user by an administrator
- An SQLite database with dummy data, so you need no database server

## How the parts fit together

![The JavaScript frontend calls FastAPI routes, which use appkit-auth. The Reflex pages send events to states, which use appkit-user, and appkit-user uses appkit-auth. appkit-auth stores its data in the SQLite file of each example](../diagrams/example-overview.svg)

`appkit-user` uses `appkit-auth`, so the rules for passwords, sessions and roles are the
same in both apps. In the same way, the files `roles.py` and `notes.py` of the two examples
are nearly identical, because they know nothing about FastAPI or Reflex.

## The demo users

Both examples create the same users. They all have the password `Demo-Password-1`.

| Email address | Role | Can do |
| --- | --- | --- |
| `ada@example.com` | Administrator | Everything, also approve users and delete all notes |
| `erin@example.com` | Editor | Read and write notes, and delete their own ones |
| `vic@example.com` | Viewer | Only read notes |
| `nora@example.com` | Viewer | Nothing until Ada approves the account |

> [!WARNING]
> The password is in this documentation, so everyone knows it. The demo users are only for
> your own computer. Never run the command for the dummy data in an app that other people
> can reach.

## What to look at

| You want to see | FastAPI | Reflex |
| --- | --- | --- |
| How roles and permissions are declared | `notes_api/roles.py` | `notes_app/roles.py` |
| How the server checks a permission | `notes_api/routes.py` | `notes_app/states.py` |
| How only the author may delete a note | `notes_api/notes.py` | `notes_app/notes.py` |
| How the login works in the browser | `frontend/api.js` and `frontend/app.js` | `notes_app/pages.py` |
| How users add and use passkeys | `frontend/passkeys.js` and the Profile view | The shared login page and `user_profile_view` at `/profile` |
| How an administrator approves a user | `frontend/app.js` | The page `/admin/users` |
| How the app creates its tables at the start | `notes_api/main.py` | `notes_app/notes_app.py` |

## Run the tests

Each example has tests for its rules. They use a database of their own, so your dummy data
stays as it is.

```sh
cd examples/fastapi-notes
uv run pytest
```

From the root of the repository, `task test:examples` runs the tests of both examples.
