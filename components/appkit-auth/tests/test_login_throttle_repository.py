"""Tests for LoginThrottleRepository."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database.entities import LoginThrottleEntity
from appkit_auth.login.repositories import LoginThrottleRepository

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
WINDOW = timedelta(minutes=15)
LOCKOUT = timedelta(minutes=10)


@pytest.fixture
def repo() -> LoginThrottleRepository:
    return LoginThrottleRepository()


async def _attempt(
    repo: LoginThrottleRepository,
    session: AsyncSession,
    key: str = "k",
    *,
    limit: int = 3,
    lockout: timedelta = LOCKOUT,
    now: datetime = NOW,
) -> datetime | None:
    return await repo.count_attempt(
        session, key, limit=limit, window=WINDOW, lockout=lockout, now=now
    )


async def _failures(session: AsyncSession, key: str = "k") -> int:
    query = select(LoginThrottleEntity.failures).where(LoginThrottleEntity.key == key)
    return (await session.execute(query)).scalar_one()


class TestCountAttempt:
    @pytest.mark.asyncio
    async def test_counts_up_to_the_limit_and_then_refuses(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        results = [await _attempt(repo, async_session) for _ in range(4)]

        # The attempt that reaches the limit still goes ahead.
        assert results == [None, None, None, NOW + LOCKOUT]

    @pytest.mark.asyncio
    async def test_refused_attempt_is_not_counted(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        for _ in range(3):
            await _attempt(repo, async_session)

        await _attempt(repo, async_session)
        await _attempt(repo, async_session)

        assert await _failures(async_session) == 0

    @pytest.mark.asyncio
    async def test_lock_expires(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        for _ in range(3):
            await _attempt(repo, async_session)

        after = NOW + LOCKOUT + timedelta(seconds=1)
        assert await _attempt(repo, async_session, now=after) is None

    @pytest.mark.asyncio
    async def test_window_expiry_restarts_the_count(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        await _attempt(repo, async_session)
        await _attempt(repo, async_session)

        later = NOW + WINDOW + timedelta(seconds=1)
        await _attempt(repo, async_session, now=later)

        assert await _failures(async_session) == 1

    @pytest.mark.asyncio
    async def test_keys_are_independent(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        for _ in range(3):
            await _attempt(repo, async_session, "a")

        assert await _attempt(repo, async_session, "b") is None
        assert await _attempt(repo, async_session, "a") is not None


class TestGiveBack:
    @pytest.mark.asyncio
    async def test_takes_one_attempt_back(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        await _attempt(repo, async_session)
        await _attempt(repo, async_session)

        await repo.give_back(async_session, "k")

        assert await _failures(async_session) == 1

    @pytest.mark.asyncio
    async def test_never_below_zero_and_unknown_keys_are_no_error(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        await _attempt(repo, async_session)

        await repo.give_back(async_session, "k")
        await repo.give_back(async_session, "k")
        await repo.give_back(async_session, "unknown")

        assert await _failures(async_session) == 0


class TestClearAndCleanup:
    @pytest.mark.asyncio
    async def test_clear_forgets_failures_and_the_lock(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        for _ in range(3):
            await _attempt(repo, async_session)

        await repo.clear(async_session, "k")

        assert await _attempt(repo, async_session) is None

    @pytest.mark.asyncio
    async def test_delete_stale_keeps_active_rows(
        self, repo: LoginThrottleRepository, async_session: AsyncSession
    ) -> None:
        await _attempt(repo, async_session, "old")  # window long over
        for _ in range(3):  # lock outlasts the window
            await _attempt(repo, async_session, "locked", lockout=timedelta(hours=1))
        later = NOW + WINDOW + timedelta(minutes=1)
        await _attempt(repo, async_session, "fresh", now=later)

        deleted = await repo.delete_stale(async_session, WINDOW, later)

        assert deleted == 1
        remaining = {
            row.key
            for row in (
                await async_session.execute(LoginThrottleEntity.__table__.select())
            ).all()
        }
        assert remaining == {"locked", "fresh"}
