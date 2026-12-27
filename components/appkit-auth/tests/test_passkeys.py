"""Passkey account management and verified logins against the real database."""

import asyncio
from typing import Any

import pytest
from _api import add_user, sign_in
from _passkeys import Authenticator, encode

from appkit_auth.configuration import PasskeyConfig, get_auth_config
from appkit_auth.login import LoginOutcome
from appkit_auth.passkeys import PasskeyError, PasskeyService
from appkit_auth.users import UserUpdate
from appkit_auth.wiring import (
    get_passkey_service,
    get_session_service,
    get_user_service,
)


@pytest.fixture
def service(auth_database, monkeypatch) -> PasskeyService:
    monkeypatch.setattr(
        get_auth_config(),
        "passkeys",
        PasskeyConfig(
            rp_id="testserver", rp_name="Test", origins=["https://testserver"]
        ),
    )
    return get_passkey_service()


async def enrolled(service, email: str = "ada@example.com") -> tuple:
    user = await add_user(email)
    token = (await sign_in(user)).token
    device = Authenticator()
    options = await service.begin_registration(token, "browser")
    key = await service.complete_registration(
        token, "browser", options.request_id, device.register(options.options), "Laptop"
    )
    return user, token, device, key


async def test_manage_multiple_passkeys_and_keep_login_working(service) -> None:
    user, token, first, key = await enrolled(service)
    second = Authenticator()
    options = await service.begin_registration(token, "browser")
    assert options.options["user"]["id"] == first.handle
    assert options.options["excludeCredentials"][0]["id"] == encode(first.credential_id)
    other = await service.complete_registration(
        token, "browser", options.request_id, second.register(options.options), "Phone"
    )
    await service.rename(token, key.id, "Work laptop")
    assert [k.name for k in await service.list_passkeys(token)] == [
        "Work laptop",
        "Phone",
    ]
    await service.delete(token, key.id)
    options = await service.begin_login("browser", "1.2.3.4")
    result = await service.complete_login(
        options.request_id, "browser", second.authenticate(options.options), "1.2.3.4"
    )
    assert result.outcome is LoginOutcome.SUCCESS
    assert result.session is not None
    assert (
        await get_session_service().current_user(result.session.token)
    ).user_id == user.user_id
    assert (await service.list_passkeys(token))[0].last_used_at is not None
    await service.delete(token, other.id)
    assert await service.list_passkeys(token) == []


async def test_other_user_cannot_change_or_remove_a_passkey(service) -> None:
    _, token, _, key = await enrolled(service)
    stranger = (await sign_in(await add_user("other@example.com"))).token
    assert await service.list_passkeys(stranger) == []
    for action in (
        service.rename(stranger, key.id, "Stolen"),
        service.delete(stranger, key.id),
    ):
        with pytest.raises(PasskeyError, match="not_found"):
            await action
    assert [k.name for k in await service.list_passkeys(token)] == ["Laptop"]


@pytest.mark.parametrize("action", ["list", "rename", "delete", "begin"])
async def test_revoked_session_cannot_manage_keys(service, action: str) -> None:
    _, token, _, key = await enrolled(service)
    await get_session_service().revoke(token)
    with pytest.raises(PasskeyError, match="not_authenticated"):
        match action:
            case "list":
                await service.list_passkeys(token)
            case "rename":
                await service.rename(token, key.id, "New")
            case "delete":
                await service.delete(token, key.id)
            case "begin":
                await service.begin_registration(token, "browser")


@pytest.mark.parametrize(
    "change", ["origin", "rp", "handle", "signature", "uv", "challenge"]
)
async def test_invalid_assertion_never_creates_a_session_and_consumes_challenge(
    service, change: str
) -> None:
    user, _, device, _ = await enrolled(service)
    options = await service.begin_login("browser", "1.2.3.4")
    args: dict[str, Any] = {}
    if change == "origin":
        args["origin"] = "https://evil.example"
    if change == "rp":
        args["rp_id"] = "evil.example"
    if change == "uv":
        args["flags"] = 1
    response = device.authenticate(options.options, **args)
    if change == "handle":
        response["response"]["userHandle"] = encode(b"wrong")
    if change == "signature":
        response["response"]["signature"] = encode(b"wrong")
    if change == "challenge":
        response = device.authenticate(
            {**options.options, "challenge": encode(b"wrong")}
        )
    for credential in (response, device.authenticate(options.options)):
        with pytest.raises(PasskeyError, match="invalid_credential"):
            await service.complete_login(
                options.request_id, "browser", credential, "1.2.3.4"
            )
    assert await get_session_service().revoke_all(user.user_id) == 1


async def test_only_one_concurrent_completion_can_issue_a_session(service) -> None:
    _, _, device, _ = await enrolled(service)
    options = await service.begin_login("browser", "1.2.3.4")
    response = device.authenticate(options.options)
    results = await asyncio.gather(
        *[
            service.complete_login(options.request_id, "browser", response, "1.2.3.4")
            for _ in range(2)
        ],
        return_exceptions=True,
    )
    assert sum(isinstance(r, PasskeyError) for r in results) == 1
    assert sum(getattr(r, "session", None) is not None for r in results) == 1


@pytest.mark.parametrize(
    ("fields", "outcome"),
    [
        ({"is_active": False}, LoginOutcome.INACTIVE),
        ({"is_verified": False}, LoginOutcome.NOT_VERIFIED),
        ({"needs_password_reset": True}, LoginOutcome.PASSWORD_RESET_REQUIRED),
    ],
)
async def test_login_rechecks_account_status(
    service, fields: dict, outcome: LoginOutcome
) -> None:
    user, _, device, _ = await enrolled(service)
    await get_user_service().update(user.user_id, UserUpdate(**fields))
    options = await service.begin_login("browser", "1.2.3.4")
    result = await service.complete_login(
        options.request_id, "browser", device.authenticate(options.options), "1.2.3.4"
    )
    assert result.outcome is outcome
    assert result.session is None
    if outcome is LoginOutcome.PASSWORD_RESET_REQUIRED:
        assert result.reset_token


async def test_login_is_bound_to_browser(service) -> None:
    _, _, device, _ = await enrolled(service)
    options = await service.begin_login("browser", "1.2.3.4")
    with pytest.raises(PasskeyError, match="invalid_credential"):
        await service.complete_login(
            options.request_id,
            "another",
            device.authenticate(options.options),
            "1.2.3.4",
        )


async def test_registration_is_bound_to_original_session(service) -> None:
    user = await add_user()
    token = (await sign_in(user)).token
    options = await service.begin_registration(token, "browser")
    another = (await sign_in(user)).token
    with pytest.raises(PasskeyError, match="invalid_credential"):
        await service.complete_registration(
            another,
            "browser",
            options.request_id,
            Authenticator().register(options.options),
            "Phone",
        )
    assert await service.list_passkeys(token) == []


@pytest.mark.parametrize("name", ["", " ", "x" * 101])
async def test_invalid_display_name_does_not_change_passkey(service, name: str) -> None:
    _, token, _, key = await enrolled(service)
    with pytest.raises(PasskeyError, match="invalid_name"):
        await service.rename(token, key.id, name)
    assert (await service.list_passkeys(token))[0].name == "Laptop"


async def test_expired_challenge_cannot_log_in(service) -> None:
    from _fakes import FakeClock

    _, _, device, _ = await enrolled(service)
    clock = FakeClock()
    service._clock = clock
    options = await service.begin_login("browser", "1.2.3.4")
    clock.advance(minutes=6)
    with pytest.raises(PasskeyError, match="invalid_credential"):
        await service.complete_login(
            options.request_id,
            "browser",
            device.authenticate(options.options),
            "1.2.3.4",
        )


async def test_registration_challenge_cannot_be_used_for_login(service) -> None:
    _, token, device, _ = await enrolled(service)
    options = await service.begin_registration(token, "browser")
    with pytest.raises(PasskeyError, match="invalid_credential"):
        await service.complete_login(
            options.request_id,
            "browser",
            device.authenticate(
                {"rpId": "testserver", "challenge": options.options["challenge"]}
            ),
            "1.2.3.4",
        )


async def test_duplicate_credential_is_rejected(service) -> None:
    _, token, device, _ = await enrolled(service)
    options = await service.begin_registration(token, "browser")
    with pytest.raises(PasskeyError, match="already_registered"):
        await service.complete_registration(
            token,
            "browser",
            options.request_id,
            device.register(options.options),
            "Duplicate",
        )
    assert len(await service.list_passkeys(token)) == 1


async def test_rate_limit_stops_new_passkey_prompts(service) -> None:
    from appkit_auth.configuration import LoginRateLimitConfig
    from appkit_auth.login import LoginThrottle
    from appkit_auth.unit_of_work import sql_unit_of_work

    limits = LoginRateLimitConfig(max_attempts_per_client=2)
    service._options_throttle = LoginThrottle(limits, sql_unit_of_work, service._clock)
    await service.begin_login("browser", "1.2.3.4")
    await service.begin_login("browser", "1.2.3.4")
    with pytest.raises(PasskeyError, match="locked"):
        await service.begin_login("browser", "1.2.3.4")
    assert (await service.begin_login("another", "5.6.7.8")).request_id


async def test_zero_counter_authenticator_can_sign_in_repeatedly(service) -> None:
    _, _, device, _ = await enrolled(service)
    for _ in range(2):
        options = await service.begin_login("browser", "1.2.3.4")
        result = await service.complete_login(
            options.request_id,
            "browser",
            device.authenticate(options.options, counter=0),
            "1.2.3.4",
        )
        assert result.session is not None


async def test_deleting_user_removes_credentials_and_handles(
    service, auth_database
) -> None:
    from sqlalchemy import func, select

    from appkit_auth.database.entities import (
        PasskeyChallengeEntity,
        PasskeyEntity,
        PasskeyUserEntity,
    )

    user, token, _, _ = await enrolled(service)
    await service.begin_registration(token, "browser")
    await get_user_service().delete(user.user_id)
    async with auth_database() as db:
        for model in (PasskeyEntity, PasskeyUserEntity, PasskeyChallengeEntity):
            assert await db.scalar(select(func.count()).select_from(model)) == 0


async def test_cleanup_removes_expired_passkey_challenges(
    service, auth_database, monkeypatch
) -> None:
    from contextlib import asynccontextmanager
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from appkit_auth import cleanup
    from appkit_auth.database.entities import PasskeyChallengeEntity

    options = await service.begin_login("browser", "1.2.3.4")
    async with auth_database() as db, db.begin():
        row = await db.scalar(
            select(PasskeyChallengeEntity).where(
                PasskeyChallengeEntity.request_id == options.request_id
            )
        )
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)

    @asynccontextmanager
    async def session():
        async with auth_database() as db, db.begin():
            yield db

    monkeypatch.setattr(cleanup, "get_asyncdb_session", session)
    await cleanup.SessionCleanupService().execute()
    async with auth_database() as db:
        assert await db.scalar(select(PasskeyChallengeEntity)) is None


@pytest.mark.parametrize("value", [None, 42, {}, ""])
async def test_malformed_credential_id_is_a_domain_error(service, value: Any) -> None:
    options = await service.begin_login("browser", "1.2.3.4")
    with pytest.raises(PasskeyError, match="invalid_credential"):
        await service.complete_login(
            options.request_id, "browser", {"id": value}, "1.2.3.4"
        )


async def test_registration_persists_only_supported_transport_names(service) -> None:
    user = await add_user()
    token = (await sign_in(user)).token
    options = await service.begin_registration(token, "browser")
    response = Authenticator().register(options.options)
    response["response"]["transports"] = ["internal", {"unexpected": True}]
    key = await service.complete_registration(
        token, "browser", options.request_id, response, "Laptop"
    )
    assert (await service.list_passkeys(token))[0].id == key.id


async def test_authenticator_counter_above_signed_32_bit_range(service) -> None:
    _, _, device, _ = await enrolled(service)
    options = await service.begin_login("browser", "1.2.3.4")
    result = await service.complete_login(
        options.request_id,
        "browser",
        device.authenticate(options.options, counter=2**32 - 1),
        "1.2.3.4",
    )
    assert result.session is not None


async def test_signal_data_lists_the_passkeys_of_the_current_user(service) -> None:
    _, token, device, key = await enrolled(service)
    await enrolled(service, "other@example.com")
    assert await service.accepted_credentials(token) == {
        "rpId": "testserver",
        "userId": device.handle,
        "allAcceptedCredentialIds": [encode(device.credential_id)],
    }
    await service.delete(token, key.id)
    signal = await service.accepted_credentials(token)
    assert signal["allAcceptedCredentialIds"] == []


async def test_signal_data_needs_a_valid_session(service) -> None:
    _, token, _, _ = await enrolled(service)
    await get_session_service().revoke(token)
    with pytest.raises(PasskeyError, match="not_authenticated"):
        await service.accepted_credentials(token)


@pytest.mark.parametrize(
    ("signal_unknown", "code"),
    [(True, "unknown_credential"), (False, "invalid_credential")],
)
async def test_login_with_a_passkey_the_server_does_not_know(
    service, monkeypatch, signal_unknown: bool, code: str
) -> None:
    monkeypatch.setattr(get_auth_config().passkeys, "signal_unknown", signal_unknown)
    _, token, device, key = await enrolled(service)
    await service.delete(token, key.id)
    service = get_passkey_service()
    options = await service.begin_login("browser", "1.2.3.4")
    with pytest.raises(PasskeyError, match=code):
        await service.complete_login(
            options.request_id,
            "browser",
            device.authenticate(options.options),
            "1.2.3.4",
        )
