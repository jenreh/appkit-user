"""Cross-device approvals use a separate code, expire, and bind to one browser."""

from asyncio import gather
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from _api import open_client
from _fakes import FakeClock
from _passkeys import Authenticator
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth import wiring
from appkit_auth.configuration import (
    AuthConfiguration,
    EmailLoginApprovalConfig,
    PasskeyConfig,
    get_auth_config,
)
from appkit_auth.fastapi import auth_router, email_approval_router
from appkit_auth.login.approval import APPROVAL_PATH, EmailLoginApproval
from appkit_auth.passkeys import PasskeyError
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import UserCreate
from appkit_commons.testing import TEST_PASSWORD

EMAIL = "approval@example.com"


def test_email_approval_link_defaults_to_five_minutes() -> None:
    config = AuthConfiguration.model_validate(
        {
            "server_url": "https://example.com",
            "server_port": 0,
            "email_login_approval": {"enabled": True},
        }
    )
    assert config.email_login_approval.link_timeout_minutes == 5


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def approval(
    auth_database: async_sessionmaker[AsyncSession],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
    clock: FakeClock,
) -> tuple[EmailLoginApproval, AsyncMock]:
    config = get_auth_config()
    monkeypatch.setattr(
        config, "email_login_approval", EmailLoginApprovalConfig(enabled=True)
    )
    monkeypatch.setattr(config, "server_url", "https://example.com")
    monkeypatch.setattr(config, "server_port", 0)
    monkeypatch.setattr(config, "passkeys", None)
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(wiring, "get_email_service", lambda: send)
    monkeypatch.setattr(wiring, "utc_now", clock)
    service = wiring.get_email_login_approval()
    assert service is not None
    return service, send


async def test_password_approval_is_browser_bound_and_single_use(
    approval: tuple[EmailLoginApproval, AsyncMock],
) -> None:
    service, mailer = approval
    await wiring.get_user_service().create(
        UserCreate(email=EMAIL, password=TEST_PASSWORD, is_verified=True)
    )
    request = await service.begin(EMAIL, "initiating-browser", "test-client")
    assert request is not None
    await service.deliver(request, EMAIL)
    mailer.send_login_approval.assert_awaited_once()

    assert await service.status(request.request_id, "initiating-browser") == "pending"
    assert not await service.approve(request.token, "bad-code", "password")
    assert await service.approve(request.token, request.code, "password")
    assert not await service.approve(request.token, request.code, "password")
    assert await service.status(request.request_id, "other-browser") == "expired"
    assert await service.status(request.request_id, "initiating-browser") == "password"
    assert (
        await service.login_password(request.request_id, "other-browser", TEST_PASSWORD)
    ).session is None
    assert (
        await service.login_password(
            request.request_id, "initiating-browser", TEST_PASSWORD
        )
    ).session
    assert (
        await service.login_password(
            request.request_id, "initiating-browser", TEST_PASSWORD
        )
    ).session is None


async def test_link_expires_at_configured_deadline(
    approval: tuple[EmailLoginApproval, AsyncMock], clock: FakeClock
) -> None:
    service, _ = approval
    await wiring.get_user_service().create(
        UserCreate(email=EMAIL, password=TEST_PASSWORD, is_verified=True)
    )
    request = await service.begin(EMAIL, "browser", "test-client")
    assert request is not None
    await service.deliver(request, EMAIL)
    assert request.expires_at - clock() == timedelta(minutes=5)
    clock.advance(minutes=5)
    assert not await service.approve(request.token, request.code, "password")
    assert await service.status(request.request_id, "browser") == "expired"


async def test_unknown_address_starts_an_indistinguishable_attempt(
    approval: tuple[EmailLoginApproval, AsyncMock],
) -> None:
    service, mailer = approval
    request = await service.begin("unknown@example.com", "browser", "test-client")
    assert request is not None
    await service.deliver(request, "unknown@example.com")
    assert await service.status(request.request_id, "browser") == "pending"
    mailer.send_login_approval.assert_not_awaited()


async def test_phone_confirmation_requires_post_and_origin(
    approval: tuple[EmailLoginApproval, AsyncMock],
) -> None:
    service, _ = approval
    await wiring.get_user_service().create(
        UserCreate(email=EMAIL, password=TEST_PASSWORD, is_verified=True)
    )
    request = await service.begin(EMAIL, "original-browser", "test-client")
    assert request is not None
    await service.deliver(request, EMAIL)
    api = FastAPI()
    api.include_router(email_approval_router)
    api.include_router(auth_router, prefix="/api")
    form = {"token": request.token, "method": "password", "code": request.code}
    async with open_client(api) as phone:
        page = await phone.get(APPROVAL_PATH)
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-store"
        assert request.token not in page.text
        assert await service.status(request.request_id, "original-browser") == "pending"
        assert (
            await phone.post(
                APPROVAL_PATH, data=form, headers={"Origin": "https://foreign.example"}
            )
        ).status_code == 403
        assert (
            await phone.post(
                "/api/auth/login", json={"email": EMAIL, "password": TEST_PASSWORD}
            )
        ).status_code == 403
        confirmed = await phone.post(APPROVAL_PATH, data=form)
        assert confirmed.json() == {"approved": True}
        assert "set-cookie" not in confirmed.headers
    assert await service.status(request.request_id, "original-browser") == "password"


async def test_pairing_guesses_are_limited(
    approval: tuple[EmailLoginApproval, AsyncMock],
) -> None:
    service, _ = approval
    await wiring.get_user_service().create(
        UserCreate(email=EMAIL, password=TEST_PASSWORD, is_verified=True)
    )
    request = await service.begin(EMAIL, "browser", "test-client")
    assert request is not None
    await service.deliver(request, EMAIL)
    for _ in range(5):
        assert not await service.approve(request.token, "incorrect", "password")
    assert not await service.approve(request.token, request.code, "password")


async def test_only_one_concurrent_approval_can_win(
    approval: tuple[EmailLoginApproval, AsyncMock],
) -> None:
    service, _ = approval
    await wiring.get_user_service().create(
        UserCreate(email=EMAIL, password=TEST_PASSWORD, is_verified=True)
    )
    request = await service.begin(EMAIL, "browser", "test-client")
    assert request is not None
    await service.deliver(request, EMAIL)
    outcomes = await gather(
        service.approve(request.token, request.code, "password"),
        service.approve(request.token, request.code, "password"),
    )
    assert sorted(outcomes) == [False, True]


async def test_passkey_only_email_omits_password_and_assertion_must_match(
    approval: tuple[EmailLoginApproval, AsyncMock],
) -> None:
    _, mailer = approval
    wiring.get_auth_config().passkeys = PasskeyConfig(
        rp_id="example.com", rp_name="Test"
    )
    service = wiring.get_email_login_approval()
    assert service is not None
    passkeys = wiring.get_passkey_service()

    async def enroll(email: str) -> tuple[int, Authenticator]:
        user = await wiring.get_user_service().create(
            UserCreate(email=email, password=TEST_PASSWORD, is_verified=True)
        )
        session = await wiring.get_session_service().create(user)
        device = Authenticator(synced=True)
        registration = await passkeys.begin_registration(session.token, "browser")
        await passkeys.complete_registration(
            session.token,
            "browser",
            registration.request_id,
            device.register(registration.options, origin="https://example.com"),
            "Test key",
        )
        return user.user_id, device

    user_id, device = await enroll(EMAIL)
    _, other_device = await enroll("other@example.com")
    async with sql_unit_of_work() as work:
        user = await work.users.find(user_id)
        assert user is not None
        await work.users.save(user.model_copy(update={"passkey_only": True}))
        await work.users.clear_password(user_id)
    request = await service.begin(EMAIL, "browser", "test-client")
    assert request is not None
    await service.deliver(request, EMAIL)
    options = mailer.send_login_approval.await_args.kwargs
    assert options["passkey_url"].endswith("&method=passkey")
    assert options["password_url"] == ""
    assert not await service.approve(request.token, request.code, "password")
    assert await service.approve(request.token, request.code, "passkey")
    assert await service.claim_passkey(request.request_id, "other-browser") is None
    expected = await service.claim_passkey(request.request_id, "browser")
    assert expected == user_id

    challenge = await passkeys.begin_login("browser")
    with pytest.raises(PasskeyError):
        await passkeys.complete_login(
            challenge.request_id,
            "browser",
            other_device.authenticate(challenge.options, origin="https://example.com"),
            expected_user_id=expected,
        )
    challenge = await passkeys.begin_login("browser")
    result = await passkeys.complete_login(
        challenge.request_id,
        "browser",
        device.authenticate(challenge.options, origin="https://example.com"),
        expected_user_id=expected,
    )
    assert result.session is not None
    assert result.session.user.user_id == user_id


async def test_rate_limited_start_still_returns_a_browser_code(
    approval: tuple[EmailLoginApproval, AsyncMock],
) -> None:
    service, mailer = approval
    for _ in range(3):
        request = await service.begin(EMAIL, "browser", "test-client")
        assert request is not None
        assert not request.rate_limited
    request = await service.begin(EMAIL, "browser", "test-client")
    assert request is not None
    assert request.rate_limited
    assert len(request.code) == 8
    await service.deliver(request, EMAIL)
    mailer.send_login_approval.assert_not_awaited()
