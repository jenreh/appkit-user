# Release

The version and the release notes come from the Conventional Commits. Both packages get the
same version, and appkit-user needs exactly this version of appkit-auth.

```sh
task release:suggest
task release:build
```

![release:build creates a GitHub release, which starts the workflow that tests, builds and publishes to PyPI](https://raw.githubusercontent.com/jenreh/appkit-user/main/docs/diagrams/release.svg)

`release:build` asks you to confirm the suggested version. Then it bumps the
version, commits, pushes and creates a GitHub release. The workflow
`05_publish_to_pypi.yml` then tests and builds both packages. It publishes appkit-auth
first.

If only one of the two packages was published, run the failed job again. PyPI accepts the
same files a second time.

## Set up PyPI once

GitHub publishes without a password, as a
[trusted publisher](https://docs.pypi.org/trusted-publishers/). Each of the two packages
needs an entry with these values:

| Field | Value |
| --- | --- |
| Owner and repository | `jenreh/appkit-user` |
| Workflow | `05_publish_to_pypi.yml` |
| Environment | `pypi` |

A package that is not on PyPI yet needs a
[pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/).

> [!NOTE]
> Pushing to the default branch needs the bypass of the ruleset described in
> [BRANCHING.md](https://github.com/jenreh/appkit-user/blob/main/BRANCHING.md).
