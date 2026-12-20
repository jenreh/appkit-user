# Developer guide

## Set up

You need [uv](https://docs.astral.sh/uv/) and [Task](https://taskfile.dev).
The dev container has both.

```sh
task init
task test
task lint
```

The tests of the database upgrade also run on PostgreSQL if you give them a server.
They are skipped without it, but not in CI. Each test creates its own database and
deletes it.

```sh
docker run --rm -d -p 127.0.0.1:5432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust postgres:18.7-alpine
TEST_POSTGRES_URL=postgresql+psycopg://postgres@127.0.0.1:5432/postgres task test
```

`task --list` shows all commands. `task pre-commit` runs every hook, including
the secret scan.

## Rules

- Support Python 3.14 and newer.
- Coverage stays at 80% or more.
- Neither package imports `appkit_ui` or another package that uses it, and appkit-auth
  does not import Reflex. See [Import rules](architecture.md#import-rules).
- Commits follow Conventional Commits, branch names follow
  [BRANCHING.md](https://github.com/jenreh/appkit-user/blob/main/BRANCHING.md).

## Try it in an app

Create the app from [Reflex apps](../user/reflex.md) or
[FastAPI apps](../user/fastapi.md) in another folder and use
your checkout as the source of the package. Changes work after a restart of the
app.

The checkout has two packages, so name both in the `pyproject.toml` of the app:

```toml
[tool.uv.sources]
appkit-auth = { workspace = "<path to your checkout>" }
appkit-user = { workspace = "<path to your checkout>" }
```

## Preview the documentation

The pages are rendered by [pypress](https://github.com/jenreh/pypress). Install it
as described in its repository, then run `pypress docs`. Update
`docs/pypress.json` when you add a page.

The diagrams are plain SVG files in `docs/diagrams/`. Edit them by hand, and check
them in light and dark mode. The pages load them from the `main` branch on GitHub, so
open the changed file itself in a browser. When you change the code they show, update them too.

## History

The package was developed in [appkit](https://github.com/jenreh/appkit) under
`components/appkit-user` and moved here with its history.
