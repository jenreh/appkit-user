"""Tests for ``SessionValidator``, which every request and event goes through."""

from collections.abc import Generator
from datetime import UTC, timedelta

import pytest
from _fakes import FakeClock
from sqlalchemy import Connection, Engine, event, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.database.entities import UserEntity, UserSessionEntity
from appkit_auth.hashing import hash_token
from appkit_auth.sessions import (
    IssuedSession,
    SessionIssuer,
    SessionStatus,
    SessionValidationResult,
    SessionValidator,
)
from appkit_auth.unit_of_work import sql_session_reader, sql_unit_of_work
from appkit_auth.users import User, UserCreate
from appkit_auth.wiring import get_user_service

Database = async_sessionmaker[AsyncSession]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def validator(clock: FakeClock) -> SessionValidator:
    return SessionValidator(sql_session_reader, clock)


@pytest.fixture
async def user(auth_database: Database) -> User:  # noqa: ARG001
    return await get_user_service().create(
        UserCreate(email="bob@example.com", roles=["editor"], is_verified=True)
    )


@pytest.fixture
async def issued(user: User, clock: FakeClock) -> IssuedSession:
    async with sql_unit_of_work() as work:
        return await SessionIssuer(timedelta(minutes=25), clock).issue(
            work.sessions, user
        )


@pytest.fixture
def statements(issued: IssuedSession) -> Generator[list[tuple[str, object]]]:  # noqa: ARG001
    """Every later SQL statement with the isolation level it ran at."""
    seen: list[tuple[str, object]] = []

    def record(connection: Connection, _cursor: object, sql: str, *_: object) -> None:
        level = connection.get_execution_options().get("isolation_level")
        seen.append((sql, level))

    event.listen(Engine, "before_cursor_execute", record)
    yield seen
    event.remove(Engine, "before_cursor_execute", record)


@pytest.mark.parametrize("status", list(SessionStatus))
def test_only_valid_is_valid(status: SessionStatus) -> None:
    result = SessionValidationResult(status)

    assert result.is_valid is (status is SessionStatus.VALID)
    assert result.user is None
    assert result.expires_at is None


async def test_valid_session(
    validator: SessionValidator, issued: IssuedSession, user: User
) -> None:
    result = await validator.validate(issued.token)

    assert result.status is SessionStatus.VALID
    assert result.user == user
    # SQLite stores no time zone. A shifted or naive value would end sessions at the
    # wrong time.
    assert result.expires_at == issued.expires_at
    assert result.expires_at is not None
    assert result.expires_at.tzinfo is UTC


@pytest.mark.parametrize("scoped", [False, True])
async def test_check_takes_one_query_without_a_transaction(
    validator: SessionValidator,
    issued: IssuedSession,
    statements: list[tuple[str, object]],
    scoped: bool,
) -> None:
    """Every request pays for each round trip to the database."""
    result = await validator.validate(
        issued.token, issued.user.user_id if scoped else 0
    )

    assert result.is_valid
    assert [level for _, level in statements] == ["AUTOCOMMIT"]


async def test_session_of_an_older_release_is_hashed(
    validator: SessionValidator, issued: IssuedSession, auth_database: Database
) -> None:
    async with auth_database() as session, session.begin():
        await session.execute(update(UserSessionEntity).values(session_id=issued.token))

    assert (await validator.validate(issued.token)).is_valid

    async with auth_database() as session:
        stored = await session.scalar(select(UserSessionEntity.session_id))
    assert stored == hash_token(issued.token)


@pytest.mark.parametrize("session_id", ["", "   ", "\t\n"])
async def test_blank_id_needs_no_database(
    validator: SessionValidator, session_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected() -> None:
        raise AssertionError("database was used")

    monkeypatch.setattr("appkit_auth.unit_of_work.get_asyncdb_session", unexpected)

    result = await validator.validate(session_id)

    assert result.status is SessionStatus.ABSENT


@pytest.mark.usefixtures("issued")
async def test_unknown_token(validator: SessionValidator) -> None:
    assert (await validator.validate("made-up")).status is SessionStatus.ABSENT


async def test_stored_hash_is_no_token(
    validator: SessionValidator, issued: IssuedSession, auth_database: Database
) -> None:
    """Who can read the table must not be able to use its content."""
    async with auth_database() as session:
        row = await session.get(UserSessionEntity, 1)
        assert row is not None
    assert row.session_id != issued.token

    result = await validator.validate(row.session_id)

    assert result.status is SessionStatus.ABSENT


async def test_expired_session(
    validator: SessionValidator, issued: IssuedSession, clock: FakeClock
) -> None:
    clock.advance(minutes=25)

    result = await validator.validate(issued.token)

    assert result.status is SessionStatus.EXPIRED
    assert result.user is None


async def test_deactivated_user(
    validator: SessionValidator, issued: IssuedSession, auth_database: Database
) -> None:
    async with auth_database() as session, session.begin():
        await session.execute(update(UserEntity).values(is_active=False))

    result = await validator.validate(issued.token)

    assert result.status is SessionStatus.EXPIRED
    assert result.user is None


@pytest.mark.parametrize(
    ("offset", "expected"),
    [(0, SessionStatus.VALID), (1, SessionStatus.ABSENT)],
)
async def test_known_user_id_must_match(
    validator: SessionValidator,
    issued: IssuedSession,
    user: User,
    offset: int,
    expected: SessionStatus,
) -> None:
    result = await validator.validate(issued.token, user.user_id + offset)

    assert result.status is expected


@pytest.mark.parametrize("user_id", [0, -1])
async def test_unknown_user_id_is_ignored(
    validator: SessionValidator, issued: IssuedSession, user_id: int
) -> None:
    assert (await validator.validate(issued.token, user_id)).is_valid


async def test_database_error_is_no_exception(
    validator: SessionValidator, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The callers refuse the request. An exception could let it through."""

    def unreachable() -> None:
        raise OSError("no database configured")

    monkeypatch.setattr("appkit_auth.unit_of_work.get_asyncdb_session", unreachable)

    result = await validator.validate("token")

    assert result.status is SessionStatus.ERROR
    assert result.user is None
