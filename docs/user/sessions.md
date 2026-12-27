# Sessions

A session keeps a user signed in between two requests. Each login creates a row in the
table `auth_sessions`. The session is valid as long as this row exists and has not expired,
so you sign a user out by deleting the row.

![A login creates a session. Use renews it. After 25 minutes without use it ends. Logout, a locked account, a lost role or a new password end it at once](../diagrams/info-session.svg)

A browser keeps the token of the session in a cookie. In a Reflex app it is also in the
local storage. In a FastAPI app, scripts can't read the cookie.

## Lifetime

A session ends after 25 minutes without use. In a Reflex app, while the user works on a
page from `authenticated_page`, the page renews the session every 10 minutes.

An open Reflex page checks its session every 60 seconds and goes to the login page when
the session is gone. The decorators from [Access rules](access.md#event-handlers)
notice it at the next click.

In a [single-page app](spa.md#keep-the-session-alive), your own code prolongs the session.

You can change the three times in the [configuration](configuration.md#sessions).

## Remove expired sessions

Expired sessions are refused, but their rows stay in the table.
`SessionCleanupService` deletes them, and the old counters of failed logins. Add it
to the [scheduler](https://github.com/jenreh/appkit-commons/blob/main/docs/user/scheduler.md)
of appkit-commons:

```python
from appkit_auth.cleanup import SessionCleanupService
from appkit_commons.scheduler import PGQueuerScheduler

scheduler = PGQueuerScheduler()
scheduler.add_service(SessionCleanupService(interval_minutes=30))
await scheduler.start()
```

`PGQueuerScheduler` needs PostgreSQL and the extra `pgqueuer` of appkit-commons.

## Cookie

The cookie is sent only over HTTPS. Browsers also accept it on `localhost`, so
local development works. Set `session_cookie_secure: false` only if your app runs
without HTTPS under another host name.

The name is `reflex_session`. An app with a [path prefix](path-prefix.md) gets its
own name.

## Next steps

- [Protect pages and events](access.md)
- [Change the session times](configuration.md#sessions)
