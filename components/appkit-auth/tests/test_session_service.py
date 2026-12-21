"""Tests for creating, prolonging and ending sessions."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.database.entities import UserSessionEntity
from appkit_auth.hashing import hash_token
from appkit_auth.sessions import SessionIssuer, SessionService
from appkit_auth.sessions import services as session_services
from appkit_auth.unit_of_work import SqlUnitOfWork, sql_unit_of_work
from appkit_auth.users import User, UserCreate, UserUpdate
from appkit_auth.wiring import get_session_service, get_user_service

_LIFETIME = timedelta(minutes=25)


class _Clock:
    """A clock that only moves when the test says so."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def service(
    auth_database: async_sessionmaker[AsyncSession],  # noqa: ARG001
    clock: _Clock,
) -> SessionService:
    return SessionService(sql_unit_of_work, SessionIssuer(_LIFETIME, clock), clock)


@pytest.fixture
async def user(auth_database: async_sessionmaker[AsyncSession]) -> User:  # noqa: ARG001
    return await get_user_service().create(UserCreate(email="bob@example.com"))


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record the pauses between attempts instead of waiting."""
    seconds: list[float] = []

    async def sleep(delay: float) -> None:
        seconds.append(delay)

    monkeypatch.setattr(session_services.asyncio, "sleep", sleep)
    return seconds


async def _rows(
    database: async_sessionmaker[AsyncSession],
) -> list[UserSessionEntity]:
    async with database() as session:
        return list((await session.execute(select(UserSessionEntity))).scalars())


class TestCreate:
    async def test_returns_a_token_that_names_the_user(
        self, service: SessionService, user: User, clock: _Clock
    ) -> None:
        issued = await service.create(user)

        assert issued.user == user
        assert len(issued.token) == 64
        assert issued.expires_at == clock.now + _LIFETIME
        assert await service.current_user(issued.token) == user

    async def test_every_session_has_its_own_token(
        self, service: SessionService, user: User
    ) -> None:
        first = await service.create(user)
        second = await service.create(user)

        assert first.token != second.token
        assert await service.current_user(first.token) == user

    async def test_stores_only_the_hash_and_a_naive_expiry(
        self,
        service: SessionService,
        user: User,
        auth_database: async_sessionmaker[AsyncSession],
    ) -> None:
        issued = await service.create(user)

        (row,) = await _rows(auth_database)
        assert row.session_id == hash_token(issued.token)
        assert row.expires_at == issued.expires_at.replace(tzinfo=None)

    async def test_the_token_does_not_show_in_logs(
        self, service: SessionService, user: User
    ) -> None:
        issued = await service.create(user)

        assert issued.token not in repr(issued)


class TestCurrentUser:
    @pytest.mark.parametrize("token", ["", "   ", "unknown"])
    async def test_nobody_without_a_session(
        self, service: SessionService, token: str
    ) -> None:
        assert await service.current_user(token) is None

    async def test_nobody_after_the_expiry(
        self, service: SessionService, user: User, clock: _Clock
    ) -> None:
        issued = await service.create(user)
        clock.now += _LIFETIME

        assert await service.current_user(issued.token) is None

    async def test_session_of_another_user_is_refused(
        self, service: SessionService, user: User
    ) -> None:
        issued = await service.create(user)

        assert await service.current_user(issued.token, user.user_id) == user
        assert await service.current_user(issued.token, user.user_id + 1) is None

    async def test_deactivated_user_is_refused(
        self,
        service: SessionService,
        user: User,
        auth_database: async_sessionmaker[AsyncSession],
    ) -> None:
        issued = await service.create(user)
        await _deactivate(auth_database, user)

        assert await service.current_user(issued.token) is None

    async def test_pending_user_is_returned(self, service: SessionService) -> None:
        pending = await get_user_service().create(
            UserCreate(email="new@example.com", is_verified=False)
        )
        issued = await service.create(pending)

        assert await service.current_user(issued.token) == pending


class TestProlong:
    async def test_moves_the_expiry(
        self,
        service: SessionService,
        user: User,
        clock: _Clock,
        auth_database: async_sessionmaker[AsyncSession],
    ) -> None:
        issued = await service.create(user)
        clock.now += timedelta(minutes=20)

        expires_at = await service.prolong(issued.token, user.user_id)

        assert expires_at == clock.now + _LIFETIME
        (row,) = await _rows(auth_database)
        assert row.expires_at == expires_at.replace(tzinfo=None)

    async def test_expired_session_stays_expired(
        self, service: SessionService, user: User, clock: _Clock
    ) -> None:
        issued = await service.create(user)
        clock.now += _LIFETIME

        assert await service.prolong(issued.token) is None
        assert await service.current_user(issued.token) is None

    async def test_session_of_a_deactivated_user_is_not_prolonged(
        self,
        service: SessionService,
        user: User,
        auth_database: async_sessionmaker[AsyncSession],
    ) -> None:
        issued = await service.create(user)
        await _deactivate(auth_database, user)

        assert await service.prolong(issued.token) is None
        (row,) = await _rows(auth_database)
        assert row.expires_at == issued.expires_at.replace(tzinfo=None)

    async def test_unknown_session(self, service: SessionService) -> None:
        assert await service.prolong("unknown") is None


class TestRevoke:
    async def test_ends_only_this_session(
        self, service: SessionService, user: User
    ) -> None:
        ended = await service.create(user)
        other = await service.create(user)

        await service.revoke(ended.token)

        assert await service.current_user(ended.token) is None
        assert await service.current_user(other.token) == user

    async def test_session_of_another_user_survives(
        self, service: SessionService, user: User
    ) -> None:
        issued = await service.create(user)

        await service.revoke(issued.token, user.user_id + 1)

        assert await service.current_user(issued.token) == user

    async def test_unknown_session_is_no_error(self, service: SessionService) -> None:
        await service.revoke("unknown")
        await service.revoke("")

    async def test_revoke_all(self, service: SessionService, user: User) -> None:
        first = await service.create(user)
        second = await service.create(user)

        assert await service.revoke_all(user.user_id) == 2

        assert await service.current_user(first.token) is None
        assert await service.current_user(second.token) is None


class TestRetries:
    """The pool may hand out connections that the server closed."""

    async def test_failed_attempts_are_repeated(
        self,
        service: SessionService,
        user: User,
        clock: _Clock,
        waits: list[float],
    ) -> None:
        issued = await service.create(user)
        flaky = _flaky(failures=2)

        service = SessionService(flaky, SessionIssuer(_LIFETIME, clock), clock)

        assert await service.current_user(issued.token) == user
        assert waits == [0.5, 1.0]

    async def test_gives_up_after_three_attempts(
        self, clock: _Clock, waits: list[float]
    ) -> None:
        service = SessionService(
            _flaky(failures=3), SessionIssuer(_LIFETIME, clock), clock
        )

        with pytest.raises(ConnectionError, match="SSL closed"):
            await service.revoke("token")
        assert waits == [0.5, 1.0]


async def test_lifetime_comes_from_the_configuration(user: User) -> None:
    before = datetime.now(UTC)

    issued = await get_session_service().create(user)

    assert timedelta(0) < issued.expires_at - before <= timedelta(hours=24)


def _flaky(failures: int) -> Any:
    remaining = [ConnectionError("SSL closed")] * failures

    @asynccontextmanager
    async def unit_of_work() -> AsyncGenerator[SqlUnitOfWork]:
        if remaining:
            raise remaining.pop()
        async with sql_unit_of_work() as work:
            yield work

    return unit_of_work


async def _deactivate(database: async_sessionmaker[AsyncSession], user: User) -> None:
    """Deactivate a user but keep the sessions, as an SQL statement would."""
    async with database() as session, session.begin():
        store = SqlUnitOfWork(session).users
        await store.save(UserUpdate(is_active=False).apply_to(user))
