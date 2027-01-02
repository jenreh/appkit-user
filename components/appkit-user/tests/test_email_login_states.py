"""The public password event enforces the email approval gate."""

from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest
from _events import run_handler
from _states import add_user, open_tab

from appkit_auth import wiring
from appkit_auth.configuration import EmailLoginApprovalConfig, get_auth_config
from appkit_commons.testing import TEST_PASSWORD
from appkit_user.authentication.states import LoginState


@pytest.mark.usefixtures("auth_database")
async def test_password_submitted_on_initial_screen_cannot_sign_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        get_auth_config(),
        "email_login_approval",
        EmailLoginApprovalConfig(enabled=True),
    )
    user = await add_user()
    tab = await open_tab("/login")

    await run_handler(
        tab.login.login_with_password(
            {"username": user.email, "password": TEST_PASSWORD}
        )
    )

    assert not tab.session.auth_token


@pytest.mark.usefixtures("auth_database")
async def test_status_mounts_password_after_approval_and_login_completes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        get_auth_config(),
        "email_login_approval",
        EmailLoginApprovalConfig(enabled=True),
    )
    mailer = AsyncMock()
    monkeypatch.setattr(wiring, "get_email_service", lambda: mailer)

    async def enter(state: LoginState) -> LoginState:
        return state

    async def leave(*_args: object) -> None:
        pass

    # In production the Reflex StateProxy locks and unlocks the state.
    monkeypatch.setattr(LoginState, "__aenter__", enter)
    monkeypatch.setattr(LoginState, "__aexit__", leave)
    user = await add_user()
    tab = await open_tab("/login")
    assert tab.login.email_approval_enabled
    await run_handler(
        LoginState.begin_email_approval.fn(tab.login, {"username": user.email})
    )
    assert tab.login.approval_step == "pending"
    assert not tab.session.auth_token

    code = tab.login.approval_code
    link = mailer.send_login_approval.await_args.kwargs["password_url"]
    token = parse_qs(urlsplit(link).fragment)["token"][0]
    approval = wiring.get_email_login_approval()
    assert approval is not None
    assert await approval.approve(token, code, "password")
    await run_handler(
        LoginState.poll_email_approval.fn(tab.login, tab.login._approval_id)
    )  # noqa: SLF001

    assert tab.login.approval_step == "password"
    assert not tab.login.approval_code
    await run_handler(tab.login.login_with_password({"password": TEST_PASSWORD}))
    assert tab.session.auth_token
    assert not tab.login.approval_step
