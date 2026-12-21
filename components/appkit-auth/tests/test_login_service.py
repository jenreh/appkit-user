"""Tests for the password login."""

import logging
from datetime import timedelta
from typing import Any

import pytest
from _fakes import FakeClock
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth import hashing
from appkit_auth.configuration import LoginRateLimitConfig
from appkit_auth.login import LoginOutcome, LoginService, LoginThrottle
from appkit_auth.passwords import ResetTokenIssuer, ResetTokenStatus
from appkit_auth.sessions import SessionIssuer
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import User, UserCreate
from appkit_auth.wiring import (
    get_login_service,
    get_password_reset_service,
    get_session_service,
    get_user_service,
)
from appkit_commons.testing import TEST_PASSWORD

_EMAIL = "bob@example.com"
_WRONG = f"{TEST_PASSWORD}-wrong"


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def service(
    auth_database: async_sessionmaker[AsyncSession],  # noqa: ARG001
    clock: FakeClock,
) -> LoginService:
    limits = LoginRateLimitConfig(max_attempts=3, max_attempts_per_client=4)
    return LoginService(
        sql_unit_of_work,
        LoginThrottle(limits, sql_unit_of_work, clock),
        SessionIssuer(timedelta(minutes=25), clock),
        ResetTokenIssuer(timedelta(minutes=30), clock),
    )


async def _add_user(**fields: Any) -> User:
    values = {
        "email": _EMAIL,
        "password": TEST_PASSWORD,
        "is_verified": True,
        **fields,
    }
    return await get_user_service().create(UserCreate(**values))


async def test_success_creates_a_session(service: LoginService) -> None:
    user = await _add_user()

    result = await service.login(_EMAIL, TEST_PASSWORD)

    assert result.outcome is LoginOutcome.SUCCESS
    assert result.user == user
    assert result.session is not None
    current = await get_session_service().current_user(result.session.token)
    assert current == user


async def test_authenticate_creates_no_session(service: LoginService) -> None:
    user = await _add_user()

    result = await service.authenticate(_EMAIL, TEST_PASSWORD)

    assert result.outcome is LoginOutcome.SUCCESS
    assert result.session is None
    assert await get_session_service().revoke_all(user.user_id) == 0


async def test_wrong_password(service: LoginService) -> None:
    await _add_user()

    result = await service.login(_EMAIL, _WRONG)

    assert result.outcome is LoginOutcome.INVALID_CREDENTIALS
    assert result.user is None
    assert result.session is None


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"is_active": False}, LoginOutcome.INACTIVE),
        ({"is_verified": False}, LoginOutcome.NOT_VERIFIED),
        ({"is_active": False, "is_verified": False}, LoginOutcome.INACTIVE),
    ],
)
async def test_status_shows_only_with_the_right_password(
    service: LoginService, fields: dict[str, bool], expected: LoginOutcome
) -> None:
    await _add_user(**fields)

    right = await service.login(_EMAIL, TEST_PASSWORD)
    wrong = await service.login(_EMAIL, _WRONG)

    assert right.outcome is expected
    assert right.session is None
    assert wrong.outcome is LoginOutcome.INVALID_CREDENTIALS


class TestUnknownAccounts:
    @pytest.mark.parametrize("oauth_only", [False, True])
    async def test_cost_as_much_as_a_wrong_password(
        self,
        service: LoginService,
        monkeypatch: pytest.MonkeyPatch,
        oauth_only: bool,
    ) -> None:
        if oauth_only:
            await _add_user(password="")
        checked: list[str] = []
        original = hashing.check_password_hash

        def spy(password_hash: str, password: str) -> bool:
            checked.append(password_hash)
            return original(password_hash, password)

        monkeypatch.setattr(hashing, "check_password_hash", spy)

        result = await service.login(_EMAIL, TEST_PASSWORD)

        assert result.outcome is LoginOutcome.INVALID_CREDENTIALS
        (dummy,) = checked
        real = hashing.generate_password_hash(TEST_PASSWORD)
        assert dummy.split("$")[0] == real.split("$")[0]

    async def test_are_counted(self, service: LoginService) -> None:
        for _ in range(3):
            await service.login(_EMAIL, _WRONG)

        assert (await service.login(_EMAIL, _WRONG)).outcome is LoginOutcome.LOCKED


class TestThrottle:
    async def test_locked_login_does_not_check_the_password(
        self, service: LoginService, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        await _add_user()
        for _ in range(3):
            await service.login(_EMAIL, _WRONG)
        clock.advance(minutes=5)

        def unexpected(*_args: str) -> bool:
            raise AssertionError("password was checked")

        with monkeypatch.context() as patch:
            patch.setattr(hashing, "check_password_hash", unexpected)
            result = await service.login(_EMAIL, TEST_PASSWORD)

        assert result.outcome is LoginOutcome.LOCKED
        assert result.retry_after == 10 * 60
        clock.advance(minutes=10)
        result = await service.login(_EMAIL, TEST_PASSWORD)
        assert result.outcome is LoginOutcome.SUCCESS

    async def test_attempt_counts_before_the_password_check(
        self, service: LoginService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Parallel requests must not all pass a lock check that comes first.
        await _add_user()
        calls: list[str] = []

        async def begin(_email: str, _client: str = "") -> int:
            calls.append("count")
            return 0

        def check(*_args: str) -> bool:
            calls.append("check")
            return False

        monkeypatch.setattr(service._throttle, "begin_attempt", begin)  # noqa: SLF001
        monkeypatch.setattr(hashing, "check_password_hash", check)

        result = await service.login(_EMAIL, _WRONG)

        assert result.outcome is LoginOutcome.INVALID_CREDENTIALS
        assert calls == ["count", "check"]

    async def test_client_address_is_counted(self, service: LoginService) -> None:
        await _add_user()
        for number in range(4):
            await service.login(f"guess{number}@example.com", _WRONG, "9.9.9.9")

        other = await service.login(_EMAIL, TEST_PASSWORD, "1.1.1.1")
        same = await service.login(_EMAIL, TEST_PASSWORD, "9.9.9.9")

        assert other.outcome is LoginOutcome.SUCCESS
        assert same.outcome is LoginOutcome.LOCKED

    async def test_refused_status_is_not_counted(self, service: LoginService) -> None:
        await _add_user(is_active=False)

        outcomes = {
            (await service.login(_EMAIL, TEST_PASSWORD)).outcome for _ in range(4)
        }

        assert outcomes == {LoginOutcome.INACTIVE}

    async def test_success_clears_the_failures(self, service: LoginService) -> None:
        await _add_user()

        for _ in range(2):
            await service.login(_EMAIL, _WRONG)
            await service.login(_EMAIL, _WRONG)
            result = await service.login(_EMAIL, TEST_PASSWORD)
            assert result.outcome is LoginOutcome.SUCCESS


async def test_forced_reset_gives_a_token_instead_of_a_session(
    service: LoginService,
) -> None:
    user = await _add_user(needs_password_reset=True)

    result = await service.login(_EMAIL, TEST_PASSWORD)

    assert result.outcome is LoginOutcome.PASSWORD_RESET_REQUIRED
    assert result.session is None
    assert result.reset_token not in repr(result)
    inspection = await get_password_reset_service().inspect_token(result.reset_token)
    assert inspection.status is ResetTokenStatus.VALID
    assert inspection.user == user


async def test_nothing_secret_is_logged(
    service: LoginService, caplog: pytest.LogCaptureFixture
) -> None:
    await _add_user()

    with caplog.at_level(logging.DEBUG, logger="appkit_auth"):
        await service.login(_EMAIL, _WRONG, "9.9.9.9")
        result = await service.login(_EMAIL, TEST_PASSWORD, "9.9.9.9")

    assert result.session is not None
    assert "9.9.9.9" in caplog.text
    for secret in (_EMAIL, TEST_PASSWORD, result.session.token):
        assert secret not in caplog.text


@pytest.mark.usefixtures("auth_database")
async def test_wiring_uses_the_configured_limits() -> None:
    await _add_user()

    for _ in range(LoginRateLimitConfig().max_attempts):
        await get_login_service().login(_EMAIL, _WRONG)

    result = await get_login_service().login(_EMAIL, TEST_PASSWORD)
    assert result.outcome is LoginOutcome.LOCKED
