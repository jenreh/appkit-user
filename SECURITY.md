# Security

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting for
this repository, or contact the maintainers directly.

## Secure defaults

- Every page route and event handler needs a valid session unless it is marked public.
  Guards check the session in the database.
- A route of a FastAPI app is open unless it has a dependency such as `RequiredSession`.
- The session cookie of appkit-auth can't be read by scripts. Writes from pages of unknown
  origins are refused.
- JWTs are refused unless you configure them. The app does not start with a key that is too
  short.
- New OAuth users have no access until an administrator approves them.
- Failed password logins are limited per email address and per client address.
- The packages have no default credentials. `bootstrap-admin` creates the
  first administrator from secrets, and the password has to be changed at first login.
- The command line changes users only with the session of an administrator. It asks for the
  password on a terminal and never takes one as an argument. The session is in the keyring
  of the operating system, or in a file that only the owner can read if there is no keyring.
- Secrets come from the secret provider (environment or `.env` by default). `betterleaks` scans every commit
  and pull request.
- Dependencies are locked in `uv.lock` and audited by `task audit` and in CI. GitHub
  Actions and pre-commit hooks are pinned to commit SHAs, tool downloads to checksums,
  and Dependabot keeps them current after a 7-day cooldown.
- The dev container only mounts this project. It gets the host Docker daemon only if
  you chose `devcontainer_docker`, because that is root access to the host.

## Before you deploy

- [ ] Serve the app over HTTPS and keep `session_cookie_secure` on.
- [ ] Set `trusted_proxy_hops` in the Reflex settings if the app runs behind a proxy, or
      the login limit counts all users as one client. Start uvicorn for a FastAPI app with
      `--forwarded-allow-ips <address of the proxy>`.
- [ ] Check that each route of a FastAPI app has the right dependency.
- [ ] List only your own frontends in `trusted_origins`, and no development addresses.
- [ ] If you use JWTs, keep `access_token_minutes` short. An access token can't be revoked.
- [ ] Back up `app-db-encryption-key`. OAuth tokens can't be read without it.
- [ ] Keep production secrets in a secret manager, not in files on the host.
- [ ] Run the service as an unprivileged user.
- [ ] Check that the rulesets in [BRANCHING.md](BRANCHING.md#github-rulesets) are active, with
      the `02 Security checks` jobs required and the CodeQL merge gate on.
- [ ] Check the security settings of the GitHub repository. Not every plan has all of them.
      These should be on: Dependabot alerts and security updates, malware alerts, automatic
      dependency submission, secret scanning with push protection, AI Scan (also for AI
      applications) and private vulnerability reporting. CodeQL default setup should be off,
      because `.github/workflows/03_codeql.yml` runs CodeQL.
