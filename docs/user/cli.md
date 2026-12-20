# Command line

The command `appkit-user` prepares a project. Run it in the project folder, where `.env` and
`configuration/` are. You can repeat every command.

```sh
uv run appkit-user --help
```

An app without Reflex has the same commands under the name `appkit-auth`.

| Command | What it does |
| --- | --- |
| `init-db-key` | Writes a new `app-db-encryption-key` to `.env`, unless there is one |
| `init-db` | Creates the [tables](database.md), or upgrades them |
| `bootstrap-admin` | Creates the first administrator, unless there is an active one |

`init-db-key --env-file <path>` writes the key to another file.

## Secrets for bootstrap-admin

| Secret | Content |
| --- | --- |
| `app-admin-email` | Email address of the administrator |
| `app-admin-password` | First password. It follows the [password rules](passwords.md#password-rules) |

The command reads them from your
[secret store](https://github.com/jenreh/appkit-commons/blob/main/docs/user/secrets.md),
which is `.env` and the environment by default. If one is missing, the command
writes a warning and creates nothing.

## Exit codes

The exit code is `0` if the command worked. It is not `0` if
`configuration/config.yaml` is missing, if the email address or the password is
not acceptable, or if the tables can't be
[upgraded](database.md#tables-from-an-earlier-version).
