"""One database transaction with the stores of all slices."""

import contextlib
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.clients.repositories import SqlClientStore
from appkit_auth.login.repositories import SqlEmailLoginAttempts, SqlThrottleStore
from appkit_auth.oauth.repositories import SqlOAuthAccountStore, SqlOAuthStateStore
from appkit_auth.passkeys.repositories import SqlPasskeyChallenges, SqlPasskeyStore
from appkit_auth.passwords.repositories import (
    SqlPasswordHistory,
    SqlResetRequestLog,
    SqlResetTokenStore,
)
from appkit_auth.sessions.repositories import SqlSessionStore
from appkit_auth.users.repositories import SqlUserStore
from appkit_commons.database.session import get_asyncdb_session


class SqlUnitOfWork:
    """Implements the unit-of-work ports of the services."""

    def __init__(self, session: AsyncSession) -> None:
        self.users = SqlUserStore(session)
        self.sessions = SqlSessionStore(session)
        self.reset_tokens = SqlResetTokenStore(session)
        self.password_history = SqlPasswordHistory(session)
        self.reset_requests = SqlResetRequestLog(session)
        self.oauth_accounts = SqlOAuthAccountStore(session)
        self.oauth_states = SqlOAuthStateStore(session)
        self.throttle = SqlThrottleStore(session)
        self.email_login_attempts = SqlEmailLoginAttempts(session)
        self.passkeys = SqlPasskeyStore(session)
        self.passkey_challenges = SqlPasskeyChallenges(session)
        self.clients = SqlClientStore(session)


@contextlib.asynccontextmanager
async def sql_unit_of_work() -> AsyncGenerator[SqlUnitOfWork]:
    """Commits at the end, or rolls everything back on an error."""
    async with get_asyncdb_session() as session:
        yield SqlUnitOfWork(session)


@contextlib.asynccontextmanager
async def sql_session_reader() -> AsyncGenerator[SqlUnitOfWork]:
    """Looks a session up without a transaction.

    Every request and event waits for this, and a transaction adds round trips to
    the database. A session of an older release is still hashed, by one statement
    that takes effect at once.
    """
    async with get_asyncdb_session() as session:
        await session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        yield SqlUnitOfWork(session)
