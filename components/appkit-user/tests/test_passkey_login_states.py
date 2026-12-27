"""Autofill login, the prompt after a password login and password removal."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from _states import Tab, add_user, open_tab, sign_in

from appkit_auth.configuration import PasskeyConfig, get_auth_config
from appkit_auth.wiring import get_passkey_service
from appkit_commons.testing import TEST_PASSWORD
from appkit_user.authentication import states
from appkit_user.authentication.access import is_public_handler
from appkit_user.authentication.components.login import login_form
from appkit_user.authentication.passkey_prompt import PasskeyPromptState
from appkit_user.authentication.states import LoginState
from appkit_user.user_management.components.passkeys import (
    passkey_profile_section,
    password_enable_section,
)
from appkit_user.user_management.components.user_profile import (
    _password_change_section,
)
from appkit_user.user_management.states.passkey_states import PasskeyProfileState
from appkit_user.user_management.states.profile_states import ProfileState

_spec = importlib.util.spec_from_file_location(
    "passkey_test_device", Path(__file__).parents[2] / "appkit-auth/tests/_passkeys.py"
)
_device = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_device)


@pytest.fixture
async def tab(auth_database, monkeypatch) -> Tab:
    monkeypatch.setattr(
        get_auth_config(),
        "passkeys",
        PasskeyConfig(
            rp_id="testserver", rp_name="Test", origins=["https://testserver"]
        ),
    )
    return await open_tab("/login")


async def enroll(tab: Tab, **flags: Any) -> Any:
    """Add a passkey to the signed-in user of the tab."""
    service = get_passkey_service()
    device = _device.Authenticator(**flags)
    token = tab.session.auth_token
    options = await service.begin_registration(token, "tab")
    await service.complete_registration(
        token, "tab", options.request_id, device.register(options.options), "Laptop"
    )
    return device


def test_email_field_accepts_passkey_suggestions() -> None:
    rendered = str(login_form(logo="/logo.svg", logo_dark="/logo_dark.svg"))
    # An attribute of the input, not a style.
    assert 'autoComplete:"username webauthn"' in rendered
    assert is_public_handler(LoginState, LoginState.offer_passkey_autofill.fn)


async def test_suggested_passkey_signs_in(tab, monkeypatch) -> None:
    await sign_in(tab, await add_user())
    device = await enroll(tab)
    await tab.login.terminate_session()
    begin = get_passkey_service().begin_login.__func__
    issued = []

    async def record(self, *args) -> object:
        issued.append(await begin(self, *args))
        return issued[-1]

    monkeypatch.setattr(type(get_passkey_service()), "begin_login", record)
    request_id, script = await tab.login._begin_autofill()
    assert "autofill" in script
    # A second request of the same tab is cancelled by the browser.
    cancelled, _ = await tab.login._begin_autofill()
    assert await tab.login._finish_autofill(cancelled, {"error": "cancelled"}) == []
    request_id, _ = await tab.login._begin_autofill()
    events = await tab.login._finish_autofill(
        request_id, {"credential": device.authenticate(issued[-1].options)}
    )
    assert events
    assert tab.session.auth_token


async def test_dismissed_suggestion_is_no_error(tab) -> None:
    request_id, _ = await tab.login._begin_autofill()
    assert await tab.login._finish_autofill(request_id, {"error": "cancelled"}) == []
    assert not tab.login.error_message


async def test_no_suggestion_without_passkeys(tab, monkeypatch) -> None:
    monkeypatch.setattr(get_auth_config(), "passkeys", None)
    assert await tab.login._begin_autofill() is None


async def test_password_login_suggests_a_passkey_once(tab) -> None:
    user = await add_user()
    async for _ in tab.login.login_with_password(
        {"username": user.email, "password": TEST_PASSWORD}
    ):
        pass
    prompt = await tab.state(PasskeyPromptState)
    await prompt.check()
    assert prompt.kind == "enroll"
    await prompt.dismiss()
    await prompt.check()
    assert prompt.kind == ""


async def test_profile_turns_the_password_off_and_on(tab) -> None:
    await sign_in(tab, await add_user())
    state = await tab.state(PasskeyProfileState)
    await state.load_passkeys()
    assert state.password_blocker
    await state.disable_password()
    assert state.error_message
    assert not state.passkey_only

    device = await enroll(tab, synced=True)
    service = get_passkey_service()
    options = await service.begin_login("tab")
    await service.complete_login(
        options.request_id, "tab", device.authenticate(options.options)
    )
    await state.load_passkeys()
    assert not state.password_blocker
    await state.disable_password()
    assert state.passkey_only

    await state.enable_password({"new_password": "weak", "confirm_password": "other"})
    assert state.passkey_only
    password = f"{TEST_PASSWORD}-new1A!"
    await state.enable_password(
        {"new_password": password, "confirm_password": password}
    )
    assert not state.passkey_only


class _Locked:
    """Stands in for the state proxy of a background task."""

    def __init__(self, answers: list[dict[str, Any]]) -> None:
        self.answers = answers
        self.finished: list[dict[str, Any]] = []

    async def __aenter__(self) -> None:
        pass

    async def __aexit__(self, *args: object) -> None:
        pass

    async def _begin_autofill(self) -> tuple[str, str]:
        return "request", "script"

    async def _finish_autofill(
        self, request_id: str, answer: dict[str, Any]
    ) -> list[str]:
        self.finished.append(answer)
        return ["redirect"]


async def test_expired_suggestion_is_renewed(monkeypatch) -> None:
    fake = _Locked([{"error": "expired"}, {"credential": {}}])

    async def answer(*_: object, **__: object) -> dict[str, Any]:
        return fake.answers.pop(0)

    monkeypatch.setattr(states.rx, "call_script", lambda *a, **k: answer())
    events = [e async for e in LoginState.offer_passkey_autofill.fn(fake)]
    assert events == ["redirect"]
    assert fake.finished == [{"credential": {}}]


@pytest.mark.parametrize("section", [_password_change_section, password_enable_section])
def test_both_password_forms_show_the_same_help(section) -> None:
    rendered = str(section())
    for part in (
        "Mindestens eine Zahl",
        "Neues Passwort",
        "has_special",
        "set_new_password",
        "set_confirm_password",
        "strength_value",
    ):
        assert part in rendered


def test_new_password_fields_can_be_cleared() -> None:
    state = ProfileState(_reflex_internal_init=True)  # type: ignore[call-arg]
    state.set_new_password("Abc1!")
    state.set_confirm_password("other")
    state.clear_password_fields()
    assert (state.new_password, state.confirm_password, state.password_error) == (
        "",
        "",
        "",
    )
    assert state.strength_value == 0
    assert not state.has_upper


def test_passkey_section_uses_the_profile_columns() -> None:
    rendered = str(passkey_profile_section())
    assert rendered.count("jsx(Grid.Col") == 2
    assert '["md"] : 5' in rendered
    assert '["md"] : 7' in rendered
    # Dates without the quotes of a JSON string.
    assert 'JSON.stringify(key_rx_state_?.["created"])' not in rendered
