"""One database transaction with the stores of all slices."""

import contextlib
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.login.repositories import SqlThrottleStore
from appkit_auth.oauth.repositories import SqlOAuthAccountStore, SqlOAuthStateStore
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


@contextlib.asynccontextmanager
async def sql_unit_of_work() -> AsyncGenerator[SqlUnitOfWork]:
    """Commits at the end, or rolls everything back on an error."""
    async with get_asyncdb_session() as session:
        yield SqlUnitOfWork(session)
