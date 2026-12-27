# Manage users and roles from the shell

`appkit-auth` changes the users of a running app or of a local database. Use it for
administration tasks. In app code, use `get_user_service()` instead
([fastapi.md](fastapi.md#services)).

Run it in the project folder, where `configuration/config.yaml` is. It works on the
database of the active `PROFILES`, so make sure which one that is before you change users.

## Sign in first

Every command below needs the session of an administrator. Check it:

```bash
uv run appkit-auth whoami
```

If it says `Not signed in`, stop and ask the user to run this in their own terminal, in the
same project folder:

```bash
uv run appkit-auth login <their email address>
```

- Never ask for the password, and never type or pipe it. `login` refuses input that is no
  terminal.
- Don't read or copy the session token. It is in the keyring of the operating system, entry
  `appkit-auth`, or in `~/.local/state/appkit-auth` if there is no keyring.
- If a command says `The keyring can't be read`, ask the user to unlock it.
- An administrator who only signs in with OAuth can't use `login`. Another one with a
  password has to do it.
- Don't work around a missing login with SQL, a script or `get_user_service()`.
- The session ends after 25 minutes without a command. Then ask again.
- When the task is done, suggest `uv run appkit-auth logout`.

## Commands

`<user>` is an id or an email address. Results are JSON on stdout, messages on stderr. The
exit code is 0 for success, 2 for a wrong argument and 1 for all other errors.

| Task | Command |
| --- | --- |
| List users | `uv run appkit-auth users list [--limit 200] [--offset 0]` |
| Show one user | `uv run appkit-auth users show <user>` |
| Create a user | `uv run appkit-auth users create <email> [--name <name>] [--role <role>]... [--admin]` |
| Change a user | `uv run appkit-auth users update <user> [--name <name>] [--email <email>] [--[no-]admin] [--[no-]active] [--[no-]needs-password-reset]` |
| Approve a new user | `uv run appkit-auth users approve <user>` |
| Delete a user | `uv run appkit-auth users delete <user> --yes` |
| List the declared roles | `uv run appkit-auth roles list` |
| Give roles | `uv run appkit-auth roles grant <user> <role>...` |
| Take roles | `uv run appkit-auth roles revoke <user> <role>...` |
| List client apps | `uv run appkit-auth clients list` |
| Register a client app | `uv run appkit-auth clients create <name> [--permission <resource:action>]...` |
| Change a client app | `uv run appkit-auth clients update <client_id> [--name <name>] [--permission <p>]... [--[no-]active]` |
| New secret | `uv run appkit-auth clients rotate-secret <client_id>` |
| Delete a client app | `uv run appkit-auth clients delete <client_id> --yes` |

A user has these fields: `user_id`, `name`, `email`, `avatar_url`, `is_verified`,
`is_admin`, `is_active`, `needs_password_reset`, `roles`. A user with
`is_verified: false` awaits approval:

```bash
uv run appkit-auth users list | jq '[.[] | select(.is_verified | not)]'
```

## Rules

- **Confirm before you delete a user or make one an administrator**, unless the user asked
  for exactly this. Without `--yes`, `delete` only names the user it would delete. To lock
  someone out, `--no-active` can be undone and a deletion can't.
- **Lost rights end all sessions** of that user: `--no-admin`, `--no-active` and
  `roles revoke`. If it is the signed-in administrator, the next command needs a new login.
- **A client secret is printed once.** `create` and `rotate-secret` print it. Let the user
  run these themselves if it must not end up in your context, and never write it into
  code. Confirm before `rotate-secret`, because the running app stops working.
- **Nobody gets a password here.** A new user signs in with OAuth or uses the password reset
  of the app.
- **Roles are declared in code** (`AccessPolicy`), so the command can't create one. It knows
  them only if `authentication.roles_module` names the module that registers them. Without
  it, `roles list` fails and `roles grant` accepts typos with a warning. Then look the name
  up in the code first.
