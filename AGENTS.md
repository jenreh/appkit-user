# appkit-user

Login, sessions, access control and user management. One repository, two packages on PyPI
with one version, used by appkit and other apps:

- `components/appkit-auth`: services, tables and FastAPI routers. Must never import Reflex.
- `components/appkit-user`: states, guards and pages for Reflex, on top of appkit-auth.

Usage patterns: agent-plugin/skills/appkit-user/SKILL.md. Notes: docs/developer/.
`agent-plugin/` is the published agent plugin, not a skill of this repository. Update
it when the public API changes, then run `task skill:sync` to copy it into the
`jenreh-reflex` plugin.

## Before you write code

- Never guess. If you are unsure about a library, API, tool or behavior, read
  the docs first (Context7 or a matching skill), because training data can be
  out of date. If you still can't confirm it, say so.
- Before you write, change or review Python, load the `python-coding` and
  `python-clean-code` skills. They hold this project's style and design rules.

## Commands

- `task test`: pytest, coverage must stay at 80% or more.
- `task lint`: ruff (rewrites files), ty and import-linter.
- Add dependencies with `uv add --package <name>`, so uv.lock stays in step.

## Things the code doesn't tell you

- The packages require Python 3.14 or newer.
- They hold only authentication and user management. Page layouts belong
  to the app, general UI parts to appkit-mantine. They must not import `appkit_ui`.
- Rules belong into a service or `domain.py` of appkit-auth, so that both adapters use
  them. States and routers only translate results. See docs/developer/architecture.md.
- If import-linter reports a broken contract, fix the import and not the contract.
- The session guard and the decorators are the security boundary. Page gates such
  as `requires_admin(...)` in the UI only hide content.
- Importing `appkit_user.authentication.states` needs a registered
  `AuthenticationConfiguration`, because the cookie and storage names are fixed
  at import time.
- Modules below `appkit_user/authentication` import each other in one direction.
  `access` and `route_access` must not import `states`.
- `require_session` checks a JWT without the database. Use `RequiredAdmin` or
  `CurrentSession` where a lost right has to count at once.
- A new or changed table column needs a revision in
  `appkit_auth/database/migrations/versions`. Apps upgrade
  at their start. See "Database revisions" in docs/developer/architecture.md.
- Grep sibling projects before you remove or rename public API.
- `appkit_commons` loads `.env` with `override=True` at import. Tests of the
  command line fail if this folder has a `.env` file that sets a vault provider.
- Branch names follow BRANCHING.md, because GitHub rejects others.

## Documentation

- Write pages in `docs/` so that [pypress](https://github.com/jenreh/pypress)
  renders them.
- When you add, rename or remove a page, update `nav` and `sidebar` in
  `docs/pypress.json`, because pypress doesn't do it for you.
- Link to files outside `docs/` with their full GitHub URL, because pypress
  serves only `docs/`.
- In `docs/`, link to images with a relative path, e.g. `../diagrams/spa.svg`, so that
  pypress shows the files of the checkout. In a README, link to images and other
  embedded files with their full GitHub URL, or pypi.org doesn't show them.
- Write every diagram as an SVG file in `docs/diagrams/`, in the style of the other
  files there. Don't use Mermaid or other diagram code in Markdown.
- Always draw a flow in BPMN notation, e.g. a login, a request or a release. Use
  events, tasks and gateways, and a lane for each one who acts. Diagrams that show no
  flow, e.g. an architecture, don't need BPMN.
- Use `> [!NOTE]` alerts, not `:::` containers, which GitHub shows as plain
  text. Put `<name>` placeholders in backticks, or they disappear.

## Security

- No credentials or default passwords in code.
- Don't log secret values. Never use f-strings in logger calls.
- Use parameterized SQL.
- In workflows, pass GitHub event data to `run:` through `env:`, to prevent
  script injection.
- Pin actions by SHA, images by version and hooks by frozen SHA.

## Commits and releases

- Write Conventional Commits (`<type>(<scope>): <summary>`), because release
  notes and the version number come from them. A hook and CI check this.
- Mark every breaking change with `!` after the type and add a
  `BREAKING CHANGE: <what breaks>` footer. Breaking means a user of the package
  has to change something: a public name or signature, a setting, an extra, or
  stored data that an older version wrote.
- Release with `task release:build` (see docs/developer/release.md). Run
  `task release:suggest` first and show the user the suggested version. Don't
  write release notes by hand.
- do not add yourself to commit messages, PR summaries, PRs, and commits or anything
  else that goes to github

## Working style

- Work test-driven for every new behavior and bug fix.
- If an existing test fails, fix the code unless the test contradicts the
  intended behavior.
- Keep diffs small. Update README or docs/ when behavior changes.
