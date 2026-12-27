"""Recent sign-in, password removal, notices and attempt limits of passkeys."""

from datetime import timedelta
from typing import Any

import pytest
from _api import add_user, sign_in
from _passkeys import Authenticator

from appkit_auth import background
from appkit_auth.clock import utc_now
from appkit_auth.configuration import (
    LoginRateLimitConfig,
    PasskeyConfig,
    get_auth_config,
)
from appkit_auth.login import LoginOutcome, LoginThrottle
from appkit_auth.passkeys import PasskeyError, PasskeyService
from appkit_auth.passwords import ConfirmResetOutcome
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import UserUpdate
from appkit_auth.wiring import (
    get_login_service,
    get_passkey_service,
    get_password_reset_service,
    get_session_service,
    get_user_service,
)
from appkit_commons.testing import TEST_PASSWORD

NEW_PASSWORD = f"{TEST_PASSWORD}-new1A!"


class Mailbox:
    def __init__(self) -> None:
        self.notices: list[tuple[str, str]] = []

    async def send_security_notice(
        self, to_email: str, user_name: str, notice: str
    ) -> bool:
        self.notices.append((to_email, notice))
        return True


@pytest.fixture
def mailbox() -> Mailbox:
    return Mailbox()


@pytest.fixture
def service(auth_database, monkeypatch, mailbox) -> PasskeyService:
    monkeypatch.setattr(
        get_auth_config(),
        "passkeys",
        PasskeyConfig(
            rp_id="testserver", rp_name="Test", origins=["https://testserver"]
        ),
    )
    service = get_passkey_service()
    service._find_mailer = lambda: mailbox
    return service


async def add_key(
    service: PasskeyService, token: str, name: str = "Laptop", **flags: Any
) -> Authenticator:
    device = Authenticator(**flags)
    options = await service.begin_registration(token, "browser")
    await service.complete_registration(
        token, "browser", options.request_id, device.register(options.options), name
    )
    return device


async def passkey_login(service: PasskeyService, device: Authenticator) -> Any:
    options = await service.begin_login("browser", "1.2.3.4")
    return await service.complete_login(
        options.request_id,
        "browser",
        device.authenticate(options.options, counter=0),
        "1.2.3.4",
    )


async def ready_for_removal(service: PasskeyService) -> tuple:
    """A user with two passkeys, one of which has signed in."""
    user = await add_user("ada@example.com")
    token = (await sign_in(user)).token
    device = await add_key(service, token)
    await add_key(service, token, "Phone")
    assert (await passkey_login(service, device)).session
    return user, token, device


def later(service: PasskeyService, minutes: int = 11) -> None:
    service._clock = lambda: utc_now() + timedelta(minutes=minutes)


@pytest.mark.parametrize("action", ["add", "delete", "clear", "disable", "enable"])
async def test_sensitive_changes_need_a_recent_sign_in(service, action: str) -> None:
    _, token, _ = await ready_for_removal(service)
    key = (await service.list_passkeys(token))[0]
    later(service)
    with pytest.raises(PasskeyError, match="reauthentication_required"):
        match action:
            case "add":
                await service.begin_registration(token, "browser")
            case "delete":
                await service.delete(token, key.id)
            case "clear":
                await service.delete_all(token)
            case "disable":
                await service.disable_password(token)
            case "enable":
                await service.enable_password(token, NEW_PASSWORD)
    await service.rename(token, key.id, "Still allowed")


async def test_disabled_password_refuses_login_and_other_sessions(service) -> None:
    user, token, device = await ready_for_removal(service)
    other = (await sign_in(user)).token
    await service.disable_password(token)

    result = await get_login_service().login(user.email, TEST_PASSWORD)
    assert result.outcome is LoginOutcome.INVALID_CREDENTIALS
    assert await get_session_service().current_user(other) is None
    assert (await service.account(token)).passkey_only
    assert (await passkey_login(service, device)).session


async def test_password_needs_a_tested_passkey_to_be_removed(service) -> None:
    token = (await sign_in(await add_user())).token
    await add_key(service, token)
    await add_key(service, token, "Phone")
    with pytest.raises(PasskeyError, match="untested"):
        await service.disable_password(token)


async def test_password_needs_a_backup_to_be_removed(service) -> None:
    token = (await sign_in(await add_user())).token
    device = await add_key(service, token)
    assert (await passkey_login(service, device)).session
    with pytest.raises(PasskeyError, match="backup_required"):
        await service.disable_password(token)


async def test_one_synced_passkey_is_backup_enough(service) -> None:
    token = (await sign_in(await add_user())).token
    device = await add_key(service, token, synced=True)
    assert (await passkey_login(service, device)).session
    await service.disable_password(token)
    assert (await service.account(token)).passkey_only


async def test_passwordless_account_keeps_a_backup(service) -> None:
    _, token, _ = await ready_for_removal(service)
    await service.disable_password(token)
    key = (await service.list_passkeys(token))[0]
    with pytest.raises(PasskeyError, match="last_passkey"):
        await service.delete(token, key.id)
    with pytest.raises(PasskeyError, match="last_passkey"):
        await service.delete_all(token)


async def test_user_can_enable_the_password_again(service) -> None:
    user, token, _ = await ready_for_removal(service)
    await service.disable_password(token)
    with pytest.raises(PasskeyError, match="invalid_password"):
        await service.enable_password(token, "weak")
    await service.enable_password(token, NEW_PASSWORD)
    with pytest.raises(PasskeyError, match="password_reused"):
        await service.enable_password(token, NEW_PASSWORD)
    result = await get_login_service().login(user.email, NEW_PASSWORD)
    assert result.outcome is LoginOutcome.SUCCESS


@pytest.mark.parametrize(
    "change",
    [UserUpdate(password=NEW_PASSWORD), UserUpdate(needs_password_reset=True)],
)
async def test_administrator_restores_the_password_login(service, change) -> None:
    user, token, _ = await ready_for_removal(service)
    await service.disable_password(token)
    updated = await get_user_service().update(user.user_id, change)
    assert not updated.passkey_only


async def test_reset_email_cannot_restore_a_disabled_password(
    service, monkeypatch, mailbox
) -> None:
    user, token, _ = await ready_for_removal(service)
    await service.disable_password(token)
    resets = get_password_reset_service()
    resets._find_mailer = lambda: mailbox
    await background.wait_for_background_work()
    mailbox.notices.clear()

    await resets.request_reset(user.email)
    await background.wait_for_background_work()

    assert [email for email, _ in mailbox.notices] == [user.email]


async def test_password_reset_asks_to_review_passkeys(service) -> None:
    user = await add_user()
    token = (await sign_in(user)).token
    await add_key(service, token)
    async with sql_unit_of_work() as work:
        await work.reset_tokens.add(
            user, "reset", "user_initiated", utc_now() + timedelta(hours=1)
        )
    outcome = await get_password_reset_service().confirm_reset("reset", NEW_PASSWORD)
    assert outcome is ConfirmResetOutcome.SUCCESS

    token = (await get_login_service().login(user.email, NEW_PASSWORD)).session.token
    assert (await service.account(token)).review
    await service.delete_all(token)
    account = await service.account(token)
    assert not account.review
    assert account.passkeys == []


async def test_review_can_keep_the_passkeys(service) -> None:
    user = await add_user()
    token = (await sign_in(user)).token
    await add_key(service, token)
    async with sql_unit_of_work() as work:
        stored = await work.users.find(user.user_id)
        await work.users.save(stored.model_copy(update={"passkey_review": True}))
    await service.keep_passkeys(token)
    account = await service.account(token)
    assert not account.review
    assert len(account.passkeys) == 1


async def test_changes_are_reported_by_email(service, mailbox) -> None:
    _, token, _ = await ready_for_removal(service)
    key = (await service.list_passkeys(token))[1]
    await service.delete(token, key.id)
    await background.wait_for_background_work()
    assert [email for email, _ in mailbox.notices] == ["ada@example.com"] * 3


async def test_asking_for_passkeys_does_not_lock_an_office(service) -> None:
    """Pages ask on load, so only failed answers count as login attempts."""
    limits = LoginRateLimitConfig(max_attempts_per_client=2)
    service._throttle = LoginThrottle(limits, sql_unit_of_work, utc_now)
    for number in range(5):
        await service.begin_login(f"browser{number}", "1.2.3.4")

    async def wrong_answer() -> None:
        options = await service.begin_login("browser", "1.2.3.4")
        await service.complete_login(
            options.request_id, "browser", {"id": "AAAA"}, "1.2.3.4"
        )

    for _ in range(2):
        with pytest.raises(PasskeyError, match="invalid_credential"):
            await wrong_answer()
    with pytest.raises(PasskeyError, match="locked"):
        await wrong_answer()


@pytest.mark.parametrize("algorithm", [-7, -35, -49])
async def test_stronger_algorithms_register_and_sign_in(
    service, algorithm: int
) -> None:
    token = (await sign_in(await add_user())).token
    device = await add_key(service, token, algorithm=algorithm)
    assert (await passkey_login(service, device)).session
    async with sql_unit_of_work() as work:
        stored = await work.passkeys.find_credential(device.credential_id)
    assert stored.algorithm == algorithm


async def test_operator_restores_the_password_login(service) -> None:
    user, token, _ = await ready_for_removal(service)
    await service.disable_password(token)
    restored = await get_user_service().enable_password(user.user_id)
    assert not restored.passkey_only
