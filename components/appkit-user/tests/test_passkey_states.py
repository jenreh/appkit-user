"""Passkey controls use the shared service and enforce profile ownership."""

import importlib.util
from pathlib import Path

import pytest
from _states import Tab, add_user, open_tab, sign_in

from appkit_auth.configuration import PasskeyConfig, get_auth_config
from appkit_auth.passkeys import PasskeyService
from appkit_auth.wiring import get_passkey_service, get_session_service
from appkit_user.authentication.access import is_public_handler
from appkit_user.authentication.components.login import login_form
from appkit_user.authentication.states import LoginState
from appkit_user.user_management.states.passkey_states import PasskeyProfileState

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
    return await open_tab("/profile")


async def test_profile_can_add_rename_and_delete_multiple_keys(
    tab, monkeypatch
) -> None:
    await sign_in(tab, await add_user())
    state = await tab.state(PasskeyProfileState)
    issued = []
    begin = PasskeyService.begin_registration

    async def record_options(self, *args) -> object:
        options = await begin(self, *args)
        issued.append(options)
        return options

    monkeypatch.setattr(PasskeyService, "begin_registration", record_options)
    for name in ("Laptop", "Phone"):
        state.set_passkey_name(name)
        await state.add_passkey()
        options = issued[-1]
        await state.finish_add_passkey(
            {"credential": _device.Authenticator().register(options.options)}
        )
    assert [key.name for key in state.passkeys] == ["Laptop", "Phone"]
    assert state.passkey_name == ""
    key = state.passkeys[0]
    state.edit_passkey(key.id, key.name)
    state.set_edit_name("Work laptop")
    await state.rename_passkey()
    assert [key.name for key in state.passkeys] == ["Work laptop", "Phone"]
    await state.delete_passkey(key.id)
    assert [key.name for key in state.passkeys] == ["Phone"]


async def test_profile_failure_keeps_name_and_releases_loading(tab) -> None:
    await sign_in(tab, await add_user())
    state = await tab.state(PasskeyProfileState)
    state.set_passkey_name("Phone")
    await state.add_passkey()
    await state.finish_add_passkey({"error": "cancelled"})
    assert state.passkey_name == "Phone"
    assert not state.is_loading
    assert state.passkeys == []


async def test_revoked_session_cannot_load_profile_keys(tab) -> None:
    token = await sign_in(tab, await add_user())
    state = await tab.state(PasskeyProfileState)
    await get_session_service().revoke(token)
    event = await state.load_passkeys()
    assert state.passkeys == []
    assert event is not None


async def test_login_callback_adopts_session(tab, monkeypatch) -> None:
    token = await sign_in(tab, await add_user())
    device = _device.Authenticator()
    service = get_passkey_service()
    options = await service.begin_registration(token, "tab")
    await service.complete_registration(
        token, "tab", options.request_id, device.register(options.options), "Laptop"
    )
    issued = []
    begin = PasskeyService.begin_login

    async def record_options(self, *args) -> object:
        options = await begin(self, *args)
        issued.append(options)
        return options

    monkeypatch.setattr(PasskeyService, "begin_login", record_options)
    await tab.login.login_with_passkey()
    options = issued[-1]
    events = await tab.login.finish_passkey_login(
        {"credential": device.authenticate(options.options)}
    )
    assert events
    assert tab.login.auth_token
    assert await get_session_service().current_user(tab.login.auth_token) is not None
    assert not tab.login.is_loading


async def test_only_login_handlers_are_public(tab) -> None:
    assert is_public_handler(LoginState, LoginState.login_with_passkey.fn)
    assert is_public_handler(LoginState, LoginState.finish_passkey_login.fn)
    assert not is_public_handler(
        PasskeyProfileState, PasskeyProfileState.finish_add_passkey.fn
    )


def test_passkey_button_is_before_oauth_buttons() -> None:
    rendered = str(login_form("/logo.svg", "/logo_dark.svg"))
    assert rendered.index("Mit Passkey anmelden") < rendered.index(
        "Mit Google anmelden"
    )


def test_profile_view_contains_passkey_controls() -> None:
    from appkit_user.user_management.components.user_profile import user_profile_view

    rendered = str(user_profile_view())
    assert "passkey_profile_state.add_passkey" in rendered
    assert "passkey_profile_state.rename_passkey" in rendered
    assert "passkey_profile_state.delete_passkey" in rendered


def test_browser_options_do_not_interpret_display_name_as_reflex_code() -> None:
    import reflex as rx
    from _events import dict_of_args

    from appkit_user.authentication.passkey_browser import browser_script

    name = f"A literal marker {rx.Var.create('private-value')}"
    script = browser_script({"user": {"name": name}}, "create")
    event = rx.call_script(script)
    code = dict_of_args(event)["javascript_code"]._var_value
    assert code == script


def _scripts(events: object) -> str:
    """The JavaScript that the events run in the browser."""
    from _events import dict_of_args

    return " ".join(
        dict_of_args(event)["javascript_code"]._var_value
        for event in (events if isinstance(events, list) else [events])
        if event is not None and "javascript_code" in dict_of_args(event)
    )


async def test_profile_signals_the_remaining_passkeys(tab) -> None:
    token = await sign_in(tab, await add_user())
    device = _device.Authenticator()
    service = get_passkey_service()
    options = await service.begin_registration(token, "tab")
    key = await service.complete_registration(
        token, "tab", options.request_id, device.register(options.options), "Laptop"
    )
    state = await tab.state(PasskeyProfileState)
    loaded = _scripts(await state.load_passkeys())
    assert "signalAllAcceptedCredentials" in loaded
    assert device.handle in loaded
    deleted = _scripts(await state.delete_passkey(key.id))
    assert '"allAcceptedCredentialIds": []' in deleted
    assert "signalAllAcceptedCredentials" in _scripts(await state.delete_all_passkeys())


async def test_unknown_passkey_is_signalled_after_a_failed_login(
    tab, monkeypatch
) -> None:
    issued = []
    begin = PasskeyService.begin_login

    async def record_options(self, *args) -> object:
        issued.append(await begin(self, *args))
        return issued[-1]

    monkeypatch.setattr(PasskeyService, "begin_login", record_options)
    device = _device.Authenticator()
    device.handle = "c3RhbGU"
    await tab.login.login_with_passkey()
    events = await tab.login.finish_passkey_login(
        {"credential": device.authenticate(issued[-1].options)}
    )
    assert "signalUnknownCredential" in _scripts(events)
    assert tab.login.error_message
