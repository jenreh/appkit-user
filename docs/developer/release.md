# Release

The version and the release notes come from the Conventional Commits.

```sh
task release:suggest
task release:build
```

![release:build creates a GitHub release, which starts the workflow that tests, builds and publishes to PyPI](../diagrams/release.svg)

`release:build` asks you to confirm the suggested version. Then it bumps the
version, commits, pushes and creates a GitHub release. The workflow
`05_publish_to_pypi.yml` then tests, builds and publishes to PyPI.

> [!NOTE]
> Pushing to the default branch needs the bypass of the ruleset described in
> [BRANCHING.md](https://github.com/jenreh/appkit-user/blob/main/BRANCHING.md).
