"""Times are right on a PostgreSQL server that does not run in UTC."""

import contextlib
from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from _databases import async_url, empty_database
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth import unit_of_work
from appkit_auth.database import schema
from appkit_auth.database.entities import OAuthStateEntity, UserEntity
from appkit_auth.database.schema import init_user_database
from appkit_auth.oauth.repositories import oauth_state_repo
from appkit_auth.passwords.repositories import (
    SqlResetRequestLog,
    password_reset_request_repo,
)
from appkit_auth.sessions import SessionIssuer, SessionService
from appkit_auth.sessions.repositories import session_repo
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import User
from appkit_commons.database.sessionmanager import AsyncSessionManager

LIFETIME = timedelta(minutes=25)
LEGACY = Path(__file__).parent / "legacy_schemas" / "appkit_postgresql.sql"


# One zone on each side of UTC: a wrong time ends too early or too late.
@pytest.fixture(params=["Asia/Tokyo", "America/New_York"])
def url(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[str]:
    with empty_database("postgresql", tmp_path) as address:
        engine = create_engine(address)
        name = make_url(address).database
        with engine.begin() as connection:
            connection.execute(
                text(f"ALTER DATABASE {name} SET timezone TO '{request.param}'")
            )
        engine.dispose()
        yield address


@pytest.fixture
async def manager(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[AsyncSessionManager]:
    manager = AsyncSessionManager(async_url(url))

    @contextlib.asynccontextmanager
    async def session() -> AsyncGenerator[AsyncSession]:
        async with manager.session() as opened:
            yield opened

    monkeypatch.setattr(schema, "get_asyncdb_session", session)
    monkeypatch.setattr(unit_of_work, "get_asyncdb_session", session)
    yield manager
    await manager.close()


async def _add_user(manager: AsyncSessionManager) -> User:
    async with manager.session() as session:
        entity = UserEntity(email="a@example.com", is_verified=True, is_active=True)
        session.add(entity)
        await session.flush()
        await session.refresh(entity)
        return User.model_validate(entity)


def _service(now: datetime) -> SessionService:
    def clock() -> datetime:
        return now

    return SessionService(sql_unit_of_work, SessionIssuer(LIFETIME, clock), clock)


async def _check_lifetime(user: User) -> None:
    now = datetime.now(UTC)
    token = (await _service(now).create(user)).token

    almost = now + LIFETIME - timedelta(seconds=1)
    assert await _service(almost).current_user(token) == user
    assert await _service(now + LIFETIME).current_user(token) is None

    assert await _service(almost).prolong(token) == almost + LIFETIME
    assert await _service(now + LIFETIME).current_user(token) == user
    assert await _service(almost + LIFETIME).current_user(token) is None


async def test_session_ends_after_its_lifetime(manager: AsyncSessionManager) -> None:
    await init_user_database()

    await _check_lifetime(await _add_user(manager))


async def test_column_without_time_zone_is_upgraded(
    manager: AsyncSessionManager,
) -> None:
    async with manager.session() as session:
        connection = await session.connection()
        for statement in LEGACY.read_text().split(";\n"):
            if statement.strip():
                await connection.exec_driver_sql(statement)
    user = await _add_user_to_old_tables(manager)
    # Older releases wrote UTC.
    expires_at = datetime.now(UTC).replace(microsecond=0) + LIFETIME
    async with manager.session() as session:
        await session.execute(
            text(
                "INSERT INTO auth_sessions (user_id, session_id, expires_at) "
                "VALUES (:user_id, 'old', :expires_at)"
            ),
            {"user_id": user, "expires_at": expires_at.replace(tzinfo=None)},
        )

    await init_user_database()

    async with manager.session() as session:
        old = await session_repo.find_by_session_id(session, "old")
        assert old is not None
        assert old.expires_at == expires_at
        assert abs(old.created - datetime.now(UTC)) < timedelta(minutes=1)
        owner = User.model_validate(old.user)
    await _check_lifetime(owner)


async def _add_user_to_old_tables(manager: AsyncSessionManager) -> int:
    async with manager.session() as session:
        return (
            await session.execute(
                text(
                    "INSERT INTO auth_users (email, is_verified, is_admin, is_active, "
                    "needs_password_reset, roles) VALUES "
                    "('a@example.com', true, false, true, false, '{user}') RETURNING id"
                )
            )
        ).scalar_one()


async def test_only_expired_rows_are_deleted(manager: AsyncSessionManager) -> None:
    await init_user_database()
    user = await _add_user(manager)
    now = datetime.now(UTC)
    async with manager.session() as session:
        for minutes in (-5, 5):
            expires_at = now + timedelta(minutes=minutes)
            await session_repo.save(session, user.user_id, f"s{minutes}", expires_at)
            session.add(
                OAuthStateEntity(
                    session_id="browser",
                    state=f"o{minutes}",
                    provider="github",
                    expires_at=expires_at,
                )
            )

    async with manager.session() as session:
        assert await session_repo.delete_expired(session) == 1
        assert await oauth_state_repo.delete_expired(session) == 1


async def test_reset_requests_are_counted_and_cleaned_up(
    manager: AsyncSessionManager,
) -> None:
    await init_user_database()
    email = "a@example.com"
    async with manager.session() as session:
        await SqlResetRequestLog(session).add(email)

    now = datetime.now(UTC)
    minute = timedelta(minutes=1)
    async with manager.session() as session:
        log = SqlResetRequestLog(session)
        assert await log.count_since(email, now - minute) == 1
        assert await log.count_since(email, now + minute) == 0

        await session.execute(
            text("UPDATE auth_password_reset_requests SET created = :created"),
            {"created": now - timedelta(days=7) + minute},
        )
        assert await password_reset_request_repo.cleanup_old_requests(session) == 0
        await session.execute(
            text("UPDATE auth_password_reset_requests SET created = :created"),
            {"created": now - timedelta(days=7) - minute},
        )
        assert await password_reset_request_repo.cleanup_old_requests(session) == 1
