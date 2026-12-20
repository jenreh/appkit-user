"""Tests for access tokens with a refresh token."""

import asyncio
from datetime import timedelta

import pytest
from _fakes import FakeClock
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.configuration import JwtConfig
from appkit_auth.database.entities import UserSessionEntity
from appkit_auth.sessions import (
    SessionIssuer,
    SessionService,
    SessionStatus,
    SessionValidator,
)
from appkit_auth.tokens import JwtService, TokenPair
from appkit_auth.tokens.adapters import PyJwtCodec
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import User, UserCreate, UserUpdate
from appkit_auth.wiring import get_session_service, get_user_service

type Database = async_sessionmaker[AsyncSession]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def service(
    auth_database: Database,  # noqa: ARG001
    clock: FakeClock,
) -> JwtService:
    config = JwtConfig.model_validate({"signing_key": "a" * 32, "audience": "api"})
    return JwtService(
        sql_unit_of_work,
        PyJwtCodec(config, "https://api.x.de"),
        clock,
        access_lifetime=timedelta(minutes=5),
        refresh_lifetime=timedelta(days=14),
    )


@pytest.fixture
async def user(auth_database: Database) -> User:  # noqa: ARG001
    return await get_user_service().create(
        UserCreate(email="ada@x.de", name="Ada", is_verified=True, roles=["editor"])
    )


@pytest.fixture
async def tokens(service: JwtService, user: User) -> TokenPair:
    return await service.issue(user)


async def _session_count(db: Database) -> int:
    async with db() as session:
        query = select(func.count()).select_from(UserSessionEntity)
        return (await session.execute(query)).scalar_one()


class TestIssue:
    async def test_access_token_names_the_user(
        self, service: JwtService, tokens: TokenPair, user: User, clock: FakeClock
    ) -> None:
        assert service.verify(tokens.access_token) == user
        assert tokens.access_expires_at - clock.now == pytest.approx(
            timedelta(minutes=5), abs=timedelta(seconds=1)
        )

    async def test_refresh_token_is_stored_as_a_hash(
        self, tokens: TokenPair, auth_database: Database, clock: FakeClock
    ) -> None:
        async with auth_database() as session:
            row = (await session.execute(select(UserSessionEntity))).scalar_one()

        assert tokens.refresh_token.startswith("rt.")
        assert tokens.refresh_token not in row.session_id
        assert tokens.refresh_expires_at == clock.now + timedelta(days=14)

    async def test_secrets_do_not_show_up_in_logs(self, tokens: TokenPair) -> None:
        assert tokens.access_token not in repr(tokens)
        assert tokens.refresh_token not in repr(tokens)


class TestRefreshTokenIsNoSession:
    async def test_validator(self, tokens: TokenPair, clock: FakeClock) -> None:
        validator = SessionValidator(sql_unit_of_work, clock)

        result = await validator.validate(tokens.refresh_token)

        assert result.status is SessionStatus.ABSENT

    async def test_service(
        self, tokens: TokenPair, clock: FakeClock, auth_database: Database
    ) -> None:
        issuer = SessionIssuer(timedelta(days=99), clock)
        sessions = SessionService(sql_unit_of_work, issuer, clock)

        assert await sessions.current_user(tokens.refresh_token) is None
        assert await sessions.prolong(tokens.refresh_token) is None
        await sessions.revoke(tokens.refresh_token)
        assert await _session_count(auth_database) == 1


class TestRefresh:
    async def test_gives_a_new_pair(
        self,
        service: JwtService,
        user: User,
        clock: FakeClock,
        auth_database: Database,
    ) -> None:
        # PyJWT has its own clock, so the second token is the one from today.
        clock.advance(days=-13)
        tokens = await service.issue(user)
        clock.advance(days=13)

        renewed = await service.refresh(tokens.refresh_token)

        assert renewed is not None
        assert renewed.refresh_token != tokens.refresh_token
        assert renewed.refresh_expires_at == clock.now + timedelta(days=14)
        assert await _session_count(auth_database) == 1
        assert (await service.check(renewed.access_token)).is_valid

    async def test_old_token_stops_working(
        self, service: JwtService, tokens: TokenPair
    ) -> None:
        renewed = await service.refresh(tokens.refresh_token)
        assert renewed is not None

        assert await service.refresh(tokens.refresh_token) is None
        # The reuse does not end the session.
        assert await service.refresh(renewed.refresh_token) is not None

    async def test_only_one_of_two_parallel_requests_wins(
        self, service: JwtService, tokens: TokenPair
    ) -> None:
        answers = await asyncio.gather(
            *(service.refresh(tokens.refresh_token) for _ in range(2)),
            return_exceptions=True,
        )

        assert sum(isinstance(answer, TokenPair) for answer in answers) == 1

    async def test_takes_over_new_roles(
        self, service: JwtService, tokens: TokenPair, user: User
    ) -> None:
        await get_user_service().update(
            user.user_id, UserUpdate(roles=["editor", "boss"], is_admin=True)
        )

        renewed = await service.refresh(tokens.refresh_token)

        assert renewed is not None
        verified = service.verify(renewed.access_token)
        assert verified is not None
        assert verified.roles == ["editor", "boss"]
        assert verified.is_admin

    async def test_expired(
        self, service: JwtService, tokens: TokenPair, clock: FakeClock
    ) -> None:
        clock.advance(days=14)

        assert await service.refresh(tokens.refresh_token) is None

    async def test_user_lost_approval(
        self, service: JwtService, tokens: TokenPair, user: User
    ) -> None:
        await get_user_service().update(user.user_id, UserUpdate(is_verified=False))

        assert await service.refresh(tokens.refresh_token) is None

    async def test_deactivated_user(
        self, service: JwtService, tokens: TokenPair, user: User
    ) -> None:
        await get_user_service().update(user.user_id, UserUpdate(is_active=False))

        assert await service.refresh(tokens.refresh_token) is None

    async def test_other_tokens_are_refused(
        self, service: JwtService, tokens: TokenPair, user: User
    ) -> None:
        """A short-lived session must not turn into a long-lived one."""
        session = await get_session_service().create(user)

        for token in (session.token, tokens.access_token, "rt.unknown", "rt.", ""):
            assert await service.refresh(token) is None


class TestCheck:
    """The check against the database, for routes that can't wait."""

    async def test_valid(
        self, service: JwtService, tokens: TokenPair, user: User
    ) -> None:
        result = await service.check(tokens.access_token)

        assert result.is_valid
        assert result.user == user
        assert result.expires_at == tokens.refresh_expires_at

    async def test_sees_changes_of_the_user(
        self, service: JwtService, tokens: TokenPair, user: User
    ) -> None:
        await get_user_service().update(user.user_id, UserUpdate(name="New"))

        result = await service.check(tokens.access_token)

        assert result.user is not None
        assert result.user.name == "New"
        unchecked = service.verify(tokens.access_token)
        assert unchecked is not None
        assert unchecked.name == "Ada"

    async def test_lost_rights(
        self, service: JwtService, tokens: TokenPair, user: User
    ) -> None:
        await get_user_service().update(user.user_id, UserUpdate(roles=["user"]))

        assert not (await service.check(tokens.access_token)).is_valid

    async def test_session_of_another_user(
        self, service: JwtService, tokens: TokenPair, auth_database: Database
    ) -> None:
        """SQLite gives the id of a deleted row to the next one."""
        other = await get_user_service().create(UserCreate(email="b@x.de"))
        async with auth_database() as session, session.begin():
            row = (await session.execute(select(UserSessionEntity))).scalar_one()
            row.user_id = other.user_id

        assert not (await service.check(tokens.access_token)).is_valid

    async def test_forged(self, service: JwtService) -> None:
        assert (await service.check("a.b.c")).status is SessionStatus.ABSENT
        assert service.verify("a.b.c") is None

    async def test_database_failure_refuses(
        self,
        service: JwtService,
        tokens: TokenPair,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def fail() -> None:
            raise OSError("database is down")

        monkeypatch.setattr(service, "_unit_of_work", fail)

        result = await service.check(tokens.access_token)

        assert result.status is SessionStatus.ERROR


class TestRevoke:
    async def test_with_the_refresh_token(
        self, service: JwtService, tokens: TokenPair
    ) -> None:
        await service.revoke(tokens.refresh_token)
        await service.revoke(tokens.refresh_token)

        assert await service.refresh(tokens.refresh_token) is None
        assert not (await service.check(tokens.access_token)).is_valid
        # Until it expires, nothing but the database knows about it.
        assert service.verify(tokens.access_token) is not None

    async def test_with_the_access_token(
        self, service: JwtService, tokens: TokenPair
    ) -> None:
        await service.end_session(tokens.access_token)

        assert await service.refresh(tokens.refresh_token) is None

    async def test_ends_no_other_session(
        self,
        service: JwtService,
        tokens: TokenPair,
        user: User,
        auth_database: Database,
    ) -> None:
        session = await get_session_service().create(user)

        for token in (session.token, "rt.unknown", ""):
            await service.revoke(token)
        await service.end_session("a.b.c")

        assert await _session_count(auth_database) == 2
        assert await service.refresh(tokens.refresh_token) is not None
