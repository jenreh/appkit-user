"""Tests for requesting and confirming a reset and for changing a password."""

import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

import pytest
from _fakes import FakeClock, FakeMailer
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth import hashing, wiring
from appkit_auth.background import wait_for_background_work
from appkit_auth.configuration import AuthConfiguration, PasswordResetConfig
from appkit_auth.database.entities import (
    PasswordHistoryEntity,
    PasswordResetRequestEntity,
    PasswordResetTokenEntity,
    UserEntity,
)
from appkit_auth.hashing import hash_token, verify_password
from appkit_auth.passwords import (
    ChangePasswordOutcome,
    ConfirmResetOutcome,
    PasswordResetService,
    PasswordResetType,
    RequestResetOutcome,
    ResetTokenIssuer,
    ResetTokenStatus,
)
from appkit_auth.testing import set_public_path_prefix
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import User, UserCreate, UserUpdate
from appkit_auth.wiring import (
    get_password_reset_service,
    get_session_service,
    get_user_service,
)
from appkit_commons.testing import TEST_PASSWORD

_RESET_URL = "https://x/password-reset/confirm"
_NEW = "Brand-new-secret-1"
_EMAIL = "bob@example.com"

Database = async_sessionmaker[AsyncSession]
IssueToken = Callable[..., Awaitable[str]]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def mailer() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
def service(
    auth_database: Database,  # noqa: ARG001
    clock: FakeClock,
    mailer: FakeMailer,
) -> PasswordResetService:
    return _service(clock, mailer)


@pytest.fixture
async def user(auth_database: Database) -> User:  # noqa: ARG001
    return await get_user_service().create(
        UserCreate(email=_EMAIL, name="Bob", password=TEST_PASSWORD)
    )


@pytest.fixture
def issue_token(user: User, clock: FakeClock) -> IssueToken:
    async def issue(
        reset_type: PasswordResetType = PasswordResetType.USER_INITIATED,
    ) -> str:
        async with sql_unit_of_work() as work:
            return await ResetTokenIssuer(timedelta(minutes=30), clock).issue(
                work.reset_tokens, user, reset_type
            )

    return issue


def _service(
    clock: FakeClock, mailer: FakeMailer | None, max_requests: int = 3
) -> PasswordResetService:
    return PasswordResetService(
        sql_unit_of_work,
        ResetTokenIssuer(timedelta(minutes=30), clock),
        clock,
        config=PasswordResetConfig(max_requests_per_hour=max_requests),
        reset_url=_RESET_URL,
        find_mailer=lambda: mailer,
    )


async def _count(database: Database, entity: type) -> int:
    async with database() as session:
        return (
            await session.execute(select(func.count()).select_from(entity))
        ).scalar_one()


async def _stored_user(database: Database) -> UserEntity:
    async with database() as session:
        return (await session.execute(select(UserEntity))).scalar_one()


async def _has_password(database: Database, password: str) -> bool:
    return await verify_password((await _stored_user(database))._password, password)


class TestRequestReset:
    async def test_mails_a_link_with_a_working_token(
        self, service: PasswordResetService, user: User, mailer: FakeMailer
    ) -> None:
        assert await service.request_reset(_EMAIL) is RequestResetOutcome.ACCEPTED
        await wait_for_background_work()

        (email,) = mailer.sent
        link, _, token = email["reset_link"].partition("?token=")
        assert link == _RESET_URL
        assert email["to_email"] == _EMAIL
        assert email["user_name"] == "Bob"
        assert email["reset_type"] is PasswordResetType.USER_INITIATED
        inspection = await service.inspect_token(token)
        assert inspection.status is ResetTokenStatus.VALID
        assert inspection.user == user

    async def test_stores_only_the_hash_of_the_token(
        self,
        service: PasswordResetService,
        user: User,  # noqa: ARG002
        mailer: FakeMailer,
        auth_database: Database,
    ) -> None:
        await service.request_reset(_EMAIL)
        await wait_for_background_work()

        token = mailer.sent[0]["reset_link"].partition("?token=")[2]
        async with auth_database() as session:
            row = (await session.execute(select(PasswordResetTokenEntity))).scalar_one()
        assert row.token == hash_token(token)

    async def test_address_is_normalized(
        self,
        service: PasswordResetService,
        user: User,  # noqa: ARG002
        mailer: FakeMailer,
    ) -> None:
        await service.request_reset(" Bob@Example.com ")
        await wait_for_background_work()

        assert len(mailer.sent) == 1

    async def test_malformed_address(self, service: PasswordResetService) -> None:
        outcome = await service.request_reset("not-an-email")

        assert outcome is RequestResetOutcome.INVALID_EMAIL

    async def test_unknown_address_looks_the_same(
        self,
        service: PasswordResetService,
        mailer: FakeMailer,
        auth_database: Database,
    ) -> None:
        outcome = await service.request_reset("nobody@example.com")
        await wait_for_background_work()

        assert outcome is RequestResetOutcome.ACCEPTED
        assert mailer.sent == []
        # It still counts, so that the limit does not tell known addresses apart.
        assert await _count(auth_database, PasswordResetRequestEntity) == 1
        assert await _count(auth_database, PasswordResetTokenEntity) == 0

    async def test_limit_per_hour(
        self,
        user: User,  # noqa: ARG002
        clock: FakeClock,
        mailer: FakeMailer,
    ) -> None:
        service = _service(clock, mailer, max_requests=2)

        for _ in range(3):
            assert await service.request_reset(_EMAIL) is RequestResetOutcome.ACCEPTED
        await wait_for_background_work()
        assert len(mailer.sent) == 2

        clock.advance(hours=1, minutes=1)
        await service.request_reset(_EMAIL)
        await wait_for_background_work()
        assert len(mailer.sent) == 3

    async def test_answers_before_the_email_is_sent(
        self,
        service: PasswordResetService,
        user: User,  # noqa: ARG002
        mailer: FakeMailer,
        auth_database: Database,
    ) -> None:
        """Otherwise the response time would tell which addresses exist."""
        await service.request_reset(_EMAIL)

        assert mailer.sent == []
        assert await _count(auth_database, PasswordResetTokenEntity) == 1
        await wait_for_background_work()
        assert len(mailer.sent) == 1

    async def test_refused_email_is_only_logged(
        self,
        service: PasswordResetService,
        user: User,
        mailer: FakeMailer,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        mailer.undeliverable.add(_EMAIL)

        with caplog.at_level(logging.ERROR):
            await service.request_reset(_EMAIL)
            await wait_for_background_work()

        assert f"user_id={user.user_id}" in caplog.text
        assert _EMAIL not in caplog.text

    async def test_crashing_mailer_is_only_logged(
        self,
        service: PasswordResetService,
        user: User,
        mailer: FakeMailer,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        async def crash(**_email: str) -> bool:
            raise RuntimeError("provider down")

        monkeypatch.setattr(mailer, "send_password_reset_email", crash)

        with caplog.at_level(logging.ERROR):
            outcome = await service.request_reset(_EMAIL)
            await wait_for_background_work()

        assert outcome is RequestResetOutcome.ACCEPTED
        assert f"user_id={user.user_id}" in caplog.text

    async def test_without_an_email_provider(
        self,
        user: User,  # noqa: ARG002
        clock: FakeClock,
    ) -> None:
        outcome = await _service(clock, None).request_reset(_EMAIL)
        await wait_for_background_work()

        assert outcome is RequestResetOutcome.ACCEPTED

    async def test_database_error_is_not_revealed(
        self, service: PasswordResetService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def unreachable() -> None:
            raise RuntimeError("db")

        monkeypatch.setattr("appkit_auth.unit_of_work.get_asyncdb_session", unreachable)

        assert await service.request_reset(_EMAIL) is RequestResetOutcome.ACCEPTED


class TestInspectToken:
    async def test_valid(
        self, service: PasswordResetService, issue_token: IssueToken, user: User
    ) -> None:
        inspection = await service.inspect_token(await issue_token())

        assert inspection.status is ResetTokenStatus.VALID
        assert inspection.user == user

    @pytest.mark.parametrize("token", ["", "made-up"])
    async def test_unknown(self, service: PasswordResetService, token: str) -> None:
        inspection = await service.inspect_token(token)

        assert inspection.status is ResetTokenStatus.UNKNOWN
        assert inspection.user is None

    async def test_expired(
        self, service: PasswordResetService, issue_token: IssueToken, clock: FakeClock
    ) -> None:
        token = await issue_token()
        clock.advance(minutes=30)

        assert (await service.inspect_token(token)).status is ResetTokenStatus.EXPIRED

    async def test_used(
        self, service: PasswordResetService, issue_token: IssueToken
    ) -> None:
        token = await issue_token()
        await service.confirm_reset(token, _NEW)

        assert (await service.inspect_token(token)).status is ResetTokenStatus.USED


class TestConfirmReset:
    @pytest.mark.parametrize("reset_type", list(PasswordResetType))
    async def test_sets_the_password(
        self,
        service: PasswordResetService,
        issue_token: IssueToken,
        auth_database: Database,
        user: User,
        reset_type: PasswordResetType,
    ) -> None:
        await get_user_service().update(
            user.user_id, UserUpdate(needs_password_reset=True)
        )

        outcome = await service.confirm_reset(await issue_token(reset_type), _NEW)

        assert outcome is ConfirmResetOutcome.SUCCESS
        assert await _has_password(auth_database, _NEW)
        assert not (await _stored_user(auth_database)).needs_password_reset

    async def test_ends_all_sessions(
        self, service: PasswordResetService, issue_token: IssueToken, user: User
    ) -> None:
        issued = await get_session_service().create(user)

        await service.confirm_reset(await issue_token(), _NEW)

        assert await get_session_service().current_user(issued.token) is None

    async def test_hashes_once_and_remembers_the_hash(
        self,
        service: PasswordResetService,
        issue_token: IssueToken,
        auth_database: Database,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        hashed: list[str] = []
        original = hashing.generate_password_hash

        def count(password: str) -> str:
            hashed.append(password)
            return original(password)

        monkeypatch.setattr(hashing, "generate_password_hash", count)

        await service.confirm_reset(await issue_token(), _NEW)

        assert hashed == [_NEW]
        async with auth_database() as session:
            entry = (await session.execute(select(PasswordHistoryEntity))).scalar_one()
        assert entry.password_hash == (await _stored_user(auth_database))._password
        assert entry.change_reason == PasswordResetType.USER_INITIATED

    async def test_token_works_only_once(
        self,
        service: PasswordResetService,
        issue_token: IssueToken,
        auth_database: Database,
    ) -> None:
        token = await issue_token()
        await service.confirm_reset(token, _NEW)

        outcome = await service.confirm_reset(token, f"{_NEW}-again")

        assert outcome is ConfirmResetOutcome.INVALID_TOKEN
        assert await _has_password(auth_database, _NEW)

    async def test_ends_the_other_tokens_of_the_user(
        self,
        service: PasswordResetService,
        issue_token: IssueToken,
        auth_database: Database,
    ) -> None:
        older = await issue_token()
        newer = await issue_token(PasswordResetType.ADMIN_FORCED)

        await service.confirm_reset(newer, _NEW)

        assert (await service.inspect_token(older)).status is ResetTokenStatus.USED
        assert await service.confirm_reset(older, f"{_NEW}-again") is (
            ConfirmResetOutcome.INVALID_TOKEN
        )
        assert await _has_password(auth_database, _NEW)

    async def test_expired_token(
        self, service: PasswordResetService, issue_token: IssueToken, clock: FakeClock
    ) -> None:
        token = await issue_token()
        clock.advance(minutes=30)

        outcome = await service.confirm_reset(token, _NEW)

        assert outcome is ConfirmResetOutcome.INVALID_TOKEN

    async def test_unknown_token(self, service: PasswordResetService) -> None:
        outcome = await service.confirm_reset("made-up", _NEW)

        assert outcome is ConfirmResetOutcome.INVALID_TOKEN

    async def test_weak_password_keeps_the_token(
        self, service: PasswordResetService, issue_token: IssueToken
    ) -> None:
        token = await issue_token()

        outcome = await service.confirm_reset(token, "weak")

        assert outcome is ConfirmResetOutcome.INVALID_PASSWORD
        assert (await service.inspect_token(token)).status is ResetTokenStatus.VALID

    async def test_reused_password_keeps_the_token(
        self, service: PasswordResetService, issue_token: IssueToken
    ) -> None:
        await service.confirm_reset(await issue_token(), _NEW)
        token = await issue_token()

        outcome = await service.confirm_reset(token, _NEW)

        assert outcome is ConfirmResetOutcome.PASSWORD_REUSED
        assert (await service.inspect_token(token)).status is ResetTokenStatus.VALID

    async def test_only_the_last_six_passwords_count(
        self, service: PasswordResetService, issue_token: IssueToken, clock: FakeClock
    ) -> None:
        for number in range(7):
            clock.advance(seconds=1)
            await service.confirm_reset(await issue_token(), f"{_NEW}-{number}")

        second = await service.confirm_reset(await issue_token(), f"{_NEW}-1")
        first = await service.confirm_reset(await issue_token(), f"{_NEW}-0")

        assert second is ConfirmResetOutcome.PASSWORD_REUSED
        assert first is ConfirmResetOutcome.SUCCESS

    async def test_failure_changes_nothing(
        self,
        service: PasswordResetService,
        issue_token: IssueToken,
        auth_database: Database,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Token, password, history and sessions change together or not at all."""
        token = await issue_token()

        async def crash(*_args: object) -> int:
            raise RuntimeError("db")

        monkeypatch.setattr(
            "appkit_auth.sessions.repositories.SqlSessionStore.remove_all", crash
        )
        with pytest.raises(RuntimeError, match="db"):
            await service.confirm_reset(token, _NEW)

        assert (await service.inspect_token(token)).status is ResetTokenStatus.VALID
        assert await _has_password(auth_database, TEST_PASSWORD)
        assert await _count(auth_database, PasswordHistoryEntity) == 0


class TestChangePassword:
    async def test_changes_the_password_and_ends_all_sessions(
        self, service: PasswordResetService, user: User, auth_database: Database
    ) -> None:
        issued = await get_session_service().create(user)

        outcome = await service.change_password(user.user_id, TEST_PASSWORD, _NEW)

        assert outcome is ChangePasswordOutcome.SUCCESS
        assert await _has_password(auth_database, _NEW)
        assert await get_session_service().current_user(issued.token) is None

    async def test_ends_open_reset_tokens(
        self, service: PasswordResetService, user: User, issue_token: IssueToken
    ) -> None:
        token = await issue_token()

        await service.change_password(user.user_id, TEST_PASSWORD, _NEW)

        assert (await service.inspect_token(token)).status is ResetTokenStatus.USED

    async def test_wrong_current_password(
        self, service: PasswordResetService, user: User, auth_database: Database
    ) -> None:
        outcome = await service.change_password(user.user_id, "wrong", _NEW)

        assert outcome is ChangePasswordOutcome.INCORRECT_CURRENT_PASSWORD
        assert await _has_password(auth_database, TEST_PASSWORD)

    async def test_weak_password(
        self, service: PasswordResetService, user: User
    ) -> None:
        outcome = await service.change_password(user.user_id, TEST_PASSWORD, "weak")

        assert outcome is ChangePasswordOutcome.INVALID_PASSWORD

    async def test_reused_password(
        self, service: PasswordResetService, user: User
    ) -> None:
        await service.change_password(user.user_id, TEST_PASSWORD, _NEW)

        outcome = await service.change_password(user.user_id, _NEW, _NEW)

        assert outcome is ChangePasswordOutcome.PASSWORD_REUSED

    @pytest.mark.parametrize("user_id", [0, 99])
    async def test_unknown_user(
        self, service: PasswordResetService, user_id: int
    ) -> None:
        outcome = await service.change_password(user_id, TEST_PASSWORD, _NEW)

        assert outcome is ChangePasswordOutcome.USER_NOT_FOUND


@pytest.mark.parametrize("prefix", ["", "/knai"])
async def test_link_starts_with_the_public_base_url(
    user: User,  # noqa: ARG001
    mailer: FakeMailer,
    monkeypatch: pytest.MonkeyPatch,
    prefix: str,
) -> None:
    set_public_path_prefix(monkeypatch, prefix)
    config = AuthConfiguration(server_url="https://x", server_port=443)
    monkeypatch.setattr(wiring, "get_auth_config", lambda: config)
    monkeypatch.setattr(wiring, "get_email_service", lambda: mailer)

    await get_password_reset_service().request_reset(_EMAIL)
    await wait_for_background_work()

    link = mailer.sent[0]["reset_link"].partition("?")[0]
    assert link == f"https://x{prefix}/password-reset/confirm"
