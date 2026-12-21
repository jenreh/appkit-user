"""Repository for the failed-login counters behind the login throttle."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database.entities import LoginThrottleEntity

logger = logging.getLogger(__name__)


def as_utc(value: datetime) -> datetime:
    """Attach UTC to a naive datetime (SQLite returns naive values)."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class LoginThrottleRepository:
    """Counts attempts per key in a fixed window and locks keys at their limit.

    Does not commit: the caller owns the transaction. Rows are locked with
    ``SELECT ... FOR UPDATE`` so concurrent workers count every failure.
    """

    async def count_attempt(
        self,
        session: AsyncSession,
        key: str,
        *,
        limit: int,
        window: timedelta,
        lockout: timedelta,
        now: datetime,
    ) -> datetime | None:
        """Count one attempt for ``key``, in one step with the lock check.

        Returns:
            When the lock ends, if ``key`` is locked. Then nothing is counted.
            None if the attempt may go ahead. The attempt that reaches the
            limit still goes ahead and locks the key for the next ones.
        """
        row = await self._lock_row(session, key)
        if row is None:
            try:
                async with session.begin_nested():
                    session.add(
                        LoginThrottleEntity(key=key, failures=0, window_started_at=now)
                    )
            except IntegrityError:
                logger.debug("Throttle row created concurrently")
            row = await self._lock_row(session, key)
            if row is None:  # pragma: no cover - the insert above just succeeded
                raise RuntimeError("Throttle row vanished")

        if row.locked_until is not None and as_utc(row.locked_until) > now:
            return as_utc(row.locked_until)
        if now - as_utc(row.window_started_at) > window:
            row.failures = 0
            row.window_started_at = now
        row.failures += 1
        if row.failures >= limit:
            row.failures = 0
            row.locked_until = now + lockout
            logger.warning("Login locked for key %.12s after repeated failures", key)
        await session.flush()
        return None

    async def give_back(self, session: AsyncSession, key: str) -> None:
        """Take back one counted attempt of ``key``, e.g. a correct password."""
        row = await self._lock_row(session, key)
        if row is not None and row.failures > 0:
            row.failures -= 1
            await session.flush()

    async def clear(self, session: AsyncSession, key: str) -> None:
        """Forget the failures of ``key`` (successful login)."""
        await session.execute(
            delete(LoginThrottleEntity).where(LoginThrottleEntity.key == key)
        )

    async def delete_stale(
        self, session: AsyncSession, window: timedelta, now: datetime
    ) -> int:
        """Delete rows whose window is over and whose lock (if any) has expired."""
        result = await session.execute(
            delete(LoginThrottleEntity).where(
                LoginThrottleEntity.window_started_at < now - window,
                or_(
                    LoginThrottleEntity.locked_until.is_(None),
                    LoginThrottleEntity.locked_until < now,
                ),
            )
        )
        return cast("CursorResult[Any]", result).rowcount or 0

    @staticmethod
    async def _lock_row(session: AsyncSession, key: str) -> LoginThrottleEntity | None:
        result = await session.execute(
            select(LoginThrottleEntity)
            .where(LoginThrottleEntity.key == key)
            .with_for_update()
        )
        return result.scalar_one_or_none()


login_throttle_repo = LoginThrottleRepository()


class SqlThrottleStore:
    """The login throttle in one open transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def count_attempt(
        self,
        key: str,
        *,
        limit: int,
        window: timedelta,
        lockout: timedelta,
        now: datetime,
    ) -> datetime | None:
        return await login_throttle_repo.count_attempt(
            self._session, key, limit=limit, window=window, lockout=lockout, now=now
        )

    async def give_back(self, key: str) -> None:
        await login_throttle_repo.give_back(self._session, key)

    async def clear(self, key: str) -> None:
        await login_throttle_repo.clear(self._session, key)
