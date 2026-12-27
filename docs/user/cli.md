# Command line

The command `appkit-auth` prepares a project and manages its users. It comes with both
packages, so Reflex apps use it too. Run it in the project folder, where `.env` and
`configuration/` are.

```sh
uv run appkit-auth --help
```

## Set up a project

You can repeat these commands.

| Command | What it does |
| --- | --- |
| `init-db-key` | Writes a new `app-db-encryption-key` to `.env`, unless there is one |
| `init-db` | Creates the [tables](database.md), or upgrades them |
| `bootstrap-admin` | Creates the first administrator, unless there is an active one |
| `enable-password <email>` | Restores the password login of a user who signed in with [passkeys only](passkeys.md#sign-in-with-passkeys-only) and lost them |

`init-db-key --env-file <path>` writes the key to another file.

`bootstrap-admin` reads two secrets:

| Secret | Content |
| --- | --- |
| `app-admin-email` | Email address of the administrator |
| `app-admin-password` | First password. It follows the [password rules](passwords.md#password-rules) |

They come from your
[secret store](https://github.com/jenreh/appkit-commons/blob/main/docs/user/secrets.md),
which is `.env` and the environment by default. If one is missing, the command
writes a warning and creates nothing.

## Sign in

Only a signed-in administrator can manage users and roles.

```sh
uv run appkit-auth login root@example.com
uv run appkit-auth whoami
uv run appkit-auth logout
```

`login` asks for the password, so it needs a terminal. The same rules apply as in your
app: too many failed logins lock the address, and an administrator who has to set a new
password does this in the app first. An administrator who only uses OAuth can't sign in here.

The session ends after 25 minutes without a command, or the time in
[`session_timeout`](configuration.md#sessions). Every command asks the database, so it stops
working as soon as the administrator loses the right.

> [!IMPORTANT]
> The token of the session is in the keyring of your operating system: the Keychain on
> macOS, the Credential Manager on Windows, or the Secret Service or KWallet on Linux. The
> entry is named `appkit-auth`. Programs that run as you may be able to read it, so run
> `logout` when you are done.

A server or a container often has no keyring. Then the token is in a file below
`~/.local/state/appkit-auth`, or below `$XDG_STATE_HOME`, which only your user account can
read. `login` warns you and shows the path.

The login does not protect the database from someone who can read its password. Whoever has
the secrets of the project can change the tables without this command.

## Manage users

`<user>` is the id or the email address.

| Command | What it does |
| --- | --- |
| `users list` | Lists users by email address. `--limit` (default 200) and `--offset` select a part |
| `users show <user>` | Shows one user |
| `users create <email>` | Creates an approved user. Options: `--name`, `--role`, `--admin` |
| `users update <user>` | Changes `--name`, `--email`, `--[no-]admin`, `--[no-]active` or `--[no-]needs-password-reset` |
| `users approve <user>` | Lets in a user who [waits for approval](users.md#approve-new-users) |
| `users delete <user> --yes` | Deletes a user for good. Without `--yes` it only says whom it would delete |

The command never takes a password for another user. A new user signs in with OAuth, or sets
a password with the [password reset](passwords.md) of your app.

If a user loses rights, all sessions of the user end. This is also true for your own
session.

## Manage roles

| Command | What it does |
| --- | --- |
| `roles list` | Lists the roles that the app declares, with their permissions |
| `roles grant <user> <role>...` | Gives roles to a user |
| `roles revoke <user> <role>...` | Takes roles from a user |

You declare the roles [in the code of your app](roles.md#declare-the-roles), so you can't
create one here. Tell the command in which module they are:

```yaml
app:
  authentication:
    roles_module: my_app.roles
```

The module has to register the `AccessPolicy` when it is imported. It should not import
pages or states. Without this setting, `roles list` does not work, and `roles grant` gives
every name that you type, with a warning.

## Manage apps

These commands manage [apps without a user](clients.md). They need `roles_module`, as
described above, to give permissions.

| Command | What it does |
| --- | --- |
| `clients list` | Lists apps by name. `--limit` (default 200) and `--offset` select a part |
| `clients show <client_id>` | Shows one app |
| `clients create <name>` | Registers an app and shows its secret. Option: `--permission` |
| `clients update <client_id>` | Changes `--name`, `--[no-]active` or the permissions. `--permission` replaces all of them |
| `clients rotate-secret <client_id>` | Creates a new secret. The old one stops working |
| `clients delete <client_id> --yes` | Deletes an app for good |

The secret is part of the output of `create` and `rotate-secret`, and it is not shown
again. Don't let it end up in a log.

## Use it in scripts and agents

The result is JSON on the standard output. Messages go to the standard error output.

```sh
uv run appkit-auth users list | jq '.[] | select(.is_verified | not) | .email'
```

An agent can run these commands after you have signed in yourself in the same project. It
never needs your password. Run `logout` when it is done. The
[agent plugin](https://github.com/jenreh/appkit-user/tree/main/agent-plugin) of this
repository explains the commands to the agent.

## Exit codes

The exit code is `0` if the command worked. It is `2` if an argument is wrong, and `1` for
everything else, e.g. if

- `configuration/config.yaml` is missing,
- nobody is signed in, or the user is no administrator,
- there is no such user or role,
- the first email address or password is not acceptable, or
- the tables can't be [upgraded](database.md#tables-from-an-earlier-version).
