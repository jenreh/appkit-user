# ruff: noqa: SLF001
"""Tests for login, OAuth callback, redirects and the welcome page.

They run on the real state tree and a real database. Only the identity provider
is replaced.
"""

import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from _events import redirect_path, run_handler, toast_text
from _states import Tab, add_user, open_tab, sign_in
from reflex.utils.format import format_event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth import wiring
from appkit_auth.configuration import GithubOAuthConfig, get_auth_config
from appkit_auth.oauth.provider import OAuthProviderClient
from appkit_auth.passwords import ResetTokenStatus
from appkit_auth.users import User, UserUpdate
from appkit_auth.wiring import get_password_reset_service, get_user_service
from appkit_commons.testing import TEST_PASSWORD
from appkit_user.authentication.states import (
    _OAUTH_ERROR_FALLBACK,
    _OAUTH_ERROR_MESSAGES,
    FORCED_RESET_MESSAGE,
    LoginState,
)
from appkit_user.testing import set_public_path_prefix

_EMAIL = "alice@example.com"
_FORM = {"username": _EMAIL, "password": TEST_PASSWORD}
_WRONG_FORM = {"username": _EMAIL, "password": f"{TEST_PASSWORD}-wrong"}
_GENERIC_ERROR = "Login fehlgeschlagen. Bitte versuchen Sie es erneut."


@pytest.fixture
async def tab(auth_database: async_sessionmaker[AsyncSession]) -> Tab:  # noqa: ARG001
    return await open_tab("/login")


def _is_redir(event: Any) -> bool:
    return event.handler.fn.__qualname__ == "LoginState.redir"


async def _submit(tab: Tab, form: dict[str, str] | None = None) -> list[Any]:
    return await run_handler(tab.login.login_with_password(form or _FORM))


class TestLoginWithPassword:
    async def test_success(self, tab: Tab) -> None:
        user = await add_user()
        tab.login.redirect_to = "/reports"

        (event,) = await _submit(tab)

        assert _is_redir(event)
        assert tab.session.user == user
        assert tab.session.auth_token == tab.session.session_cookie != ""
        assert await tab.login.is_authenticated is True
        assert tab.login.is_loading is False
        assert redirect_path(await tab.login.redir()) == "/reports"

    async def test_old_session_ends(self, tab: Tab) -> None:
        old_token = await sign_in(tab, await add_user())

        await _submit(tab, _WRONG_FORM)

        assert tab.session.auth_token == ""
        validator = wiring.get_session_validator()
        assert (await validator.validate(old_token)).is_valid is False

    @pytest.mark.parametrize(
        ("fields", "form", "expected"),
        [
            ({}, _WRONG_FORM, "Ungültiger Benutzername oder Passwort."),
            ({"password": ""}, _FORM, "Ungültiger Benutzername oder Passwort."),
            ({"is_active": False}, _FORM, "deaktiviert"),
            ({"is_verified": False}, _FORM, "noch nicht verifiziert"),
        ],
    )
    async def test_refused(
        self, tab: Tab, fields: dict[str, Any], form: dict[str, str], expected: str
    ) -> None:
        await add_user(**fields)

        (event,) = await _submit(tab, form)

        assert expected in tab.login.error_message
        assert toast_text(event) == tab.login.error_message
        assert tab.session.user is None
        assert tab.login.is_loading is False

    async def test_locked_after_too_many_failures(self, tab: Tab) -> None:
        await add_user()
        for _ in range(get_auth_config().login_rate_limit.max_attempts):
            await _submit(tab, _WRONG_FORM)

        await _submit(tab)

        assert "Zu viele fehlgeschlagene Anmeldeversuche" in tab.login.error_message
        assert "15 Minute(n)" in tab.login.error_message
        assert tab.session.user is None

    async def test_client_address_is_counted(self, tab: Tab) -> None:
        await add_user()
        tab.visit("/login", ip="9.9.9.9")
        for number in range(get_auth_config().login_rate_limit.max_attempts_per_client):
            await _submit(tab, {**_WRONG_FORM, "username": f"guess{number}@x.de"})

        await _submit(tab)
        assert "Zu viele" in tab.login.error_message

        tab.visit("/login", ip="1.1.1.1")
        await _submit(tab)
        assert tab.session.user is not None

    async def test_forced_password_change(self, tab: Tab) -> None:
        await add_user(needs_password_reset=True)

        toast, redirect = await _submit(tab)

        assert toast_text(toast) == FORCED_RESET_MESSAGE
        route, _, token = (redirect_path(redirect) or "").partition("?token=")
        assert route == "/password-reset/confirm"
        inspection = await get_password_reset_service().inspect_token(token)
        assert inspection.status is ResetTokenStatus.VALID
        assert tab.session.user is None
        assert tab.session.auth_token == ""

    async def test_crash_shows_a_generic_message(
        self, tab: Tab, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def crash() -> None:
            raise RuntimeError("db crash")

        monkeypatch.setattr(
            "appkit_user.authentication.states.get_login_service", crash
        )

        (event,) = await _submit(tab)

        assert tab.login.error_message == _GENERIC_ERROR
        assert toast_text(event) == _GENERIC_ERROR
        assert tab.login.is_loading is False


@pytest.fixture
def profile(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """GitHub is configured and answers with this profile."""
    config = get_auth_config().model_copy(
        update={
            "oauth_providers": [
                GithubOAuthConfig(client_id="id", client_secret="secret")  # noqa: S106
            ]
        }
    )
    info = {
        "id": "42",
        "email": _EMAIL,
        "email_verified": True,
        "email_linkable": True,
        "name": "Alice",
    }
    monkeypatch.setattr(wiring, "get_auth_config", lambda: config)
    monkeypatch.setattr(
        OAuthProviderClient,
        "exchange_code_for_token",
        lambda *_args: {"access_token": "token"},
    )
    monkeypatch.setattr(OAuthProviderClient, "get_user_info", lambda *_args: info)
    return info


async def _start_oauth(tab: Tab) -> str:
    """Start the login and return the state that the provider was given."""
    target = redirect_path(await tab.login.login_with_provider("github")) or ""
    return parse_qs(urlsplit(target).query)["state"][0]


async def _callback(tab: Tab, **query: str) -> list[Any]:
    tab.visit("/oauth/github/callback", **query)
    return await run_handler(tab.login.handle_oauth_callback("github"))


class TestLoginWithProvider:
    @pytest.mark.usefixtures("profile")
    async def test_buttons_of_the_enabled_providers(self, tab: Tab) -> None:
        assert tab.login.enable_github_oauth is True
        assert tab.login.enable_azure_oauth is False
        assert tab.login.enable_google_oauth is False
        assert tab.login.enable_apple_oauth is False

    @pytest.mark.usefixtures("profile")
    async def test_redirects_and_remembers_the_state(self, tab: Tab) -> None:
        tab.login.redirect_to = "/reports"

        state = await _start_oauth(tab)

        assert tab.login.oauth_state == state
        assert tab.login.redirect_to == "/reports"

    @pytest.mark.usefixtures("profile")
    async def test_provider_that_is_not_configured(self, tab: Tab) -> None:
        event = await tab.login.login_with_provider("azure")

        assert toast_text(event) == "Der Anbieter azure wird nicht unterstützt."
        assert tab.login.is_loading is False
        assert tab.login.oauth_state == ""

    async def test_unknown_name_is_not_shown(self, tab: Tab) -> None:
        event = await tab.login.login_with_provider("<reflex.Var>x</reflex.Var>")

        assert "reflex.Var" not in str(toast_text(event))
        assert "reflex.Var" not in tab.login.error_message

    async def test_crash_shows_a_generic_message(
        self, tab: Tab, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def crash() -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(
            "appkit_user.authentication.states.get_oauth_login_service", crash
        )

        assert await tab.login.login_with_provider("github") is None
        assert tab.login.error_message == _GENERIC_ERROR
        assert tab.login.is_loading is False


class TestOAuthCallback:
    @pytest.mark.usefixtures("profile")
    async def test_success(self, tab: Tab) -> None:
        user = await add_user()
        state = await _start_oauth(tab)

        (event,) = await _callback(tab, code="code", state=state)

        assert _is_redir(event)
        assert tab.session.user_id == user.user_id
        assert await tab.login.is_authenticated is True
        assert tab.login.oauth_state == ""
        assert tab.login.is_loading is False

    @pytest.mark.usefixtures("profile")
    async def test_new_user_awaits_approval(self, tab: Tab) -> None:
        state = await _start_oauth(tab)

        await _callback(tab, code="code", state=state)

        assert tab.session.user is not None
        assert tab.session.user.is_verified is False
        assert redirect_path(await tab.login.redir()) == "/welcome"

    @pytest.mark.usefixtures("profile")
    @pytest.mark.parametrize("stored", ["", "another-state"])
    async def test_state_of_another_browser(self, tab: Tab, stored: str) -> None:
        """Otherwise an attacker could log a victim into the attacker's account."""
        state = await _start_oauth(tab)
        tab.login.oauth_state = stored

        (event,) = await _callback(tab, code="code", state=state)

        assert toast_text(event) == "Invalid or expired state"
        assert tab.session.user is None
        assert tab.login.oauth_state == ""

    async def test_refusal_is_shown(self, tab: Tab, profile: dict[str, Any]) -> None:
        profile["email_verified"] = False
        state = await _start_oauth(tab)

        (event,) = await _callback(tab, code="code", state=state)

        assert "has not been confirmed" in str(toast_text(event))
        assert tab.session.user is None

    @pytest.mark.parametrize("query", [{"state": "abc"}, {"code": "abc"}, {}])
    async def test_incomplete_answer(self, tab: Tab, query: dict[str, str]) -> None:
        (event,) = await _callback(tab, **query)

        assert toast_text(event) == "Missing code or state parameter"

    async def test_error_code_of_the_provider(self, tab: Tab) -> None:
        (event,) = await _callback(tab, error="access_denied")

        assert toast_text(event) == _OAUTH_ERROR_MESSAGES["access_denied"]
        assert tab.login.error_message == _OAUTH_ERROR_MESSAGES["access_denied"]

    @pytest.mark.timeout(10)
    @pytest.mark.parametrize(
        "error",
        [
            "<reflex.Var>x</reflex.Var>",
            "Bitte rufen Sie +49 123 456 an",
            "invalid_request",
        ],
    )
    async def test_unknown_error_code_is_not_shown(self, tab: Tab, error: str) -> None:
        """It comes from the URL, and a marker of Reflex hangs the server."""
        (event,) = await _callback(tab, error=error)

        assert toast_text(event) == _OAUTH_ERROR_FALLBACK
        assert error not in str(format_event(event))

    @pytest.mark.usefixtures("profile")
    async def test_code_and_state_are_not_logged(
        self, tab: Tab, caplog: pytest.LogCaptureFixture
    ) -> None:
        state = await _start_oauth(tab)

        with (
            caplog.at_level(logging.DEBUG, logger="appkit_user"),
            caplog.at_level(logging.DEBUG, logger="appkit_auth"),
        ):
            await _callback(tab, code="secret-code", state=state)

        assert "github" in caplog.text
        assert "secret-code" not in caplog.text
        assert state not in caplog.text


class TestRedir:
    async def test_waits_for_hydration(self, tab: Tab) -> None:
        tab.root.is_hydrated = False

        assert _is_redir(await tab.login.redir())

    @pytest.mark.parametrize("prefix", ["", "/knai"])
    async def test_anonymous(
        self, tab: Tab, monkeypatch: pytest.MonkeyPatch, prefix: str
    ) -> None:
        set_public_path_prefix(monkeypatch, prefix)

        # The built frontend serves /login as /login/.
        for login_page in ("/login", "/login/"):
            tab.visit(login_page)
            assert await tab.login.redir() is None
            assert tab.login.redirect_to == ""

        tab.visit("/dashboard")
        assert tab.login.router.url.path == f"{prefix}/dashboard"
        assert redirect_path(await tab.login.redir()) == "/login"
        assert tab.login.redirect_to == "/dashboard"

    @pytest.mark.parametrize(
        ("path", "remembered", "expected"),
        [
            ("/login", "/reports", "/reports"),
            ("/login", "", "/"),
            ("/login/", "", "/"),
            ("/login", "https://evil.example", "/"),
            ("/oauth/github/callback", "", "/"),
            ("/dashboard", "", None),
        ],
    )
    async def test_approved_user(
        self, tab: Tab, path: str, remembered: str, expected: str | None
    ) -> None:
        await sign_in(tab, await add_user())
        tab.login.redirect_to = remembered
        tab.visit(path)

        assert redirect_path(await tab.login.redir()) == expected
        assert tab.login.redirect_to == ""

    @pytest.mark.parametrize(
        ("path", "expected"),
        [("/reports", "/welcome"), ("/welcome", None), ("/welcome/", None)],
    )
    async def test_pending_user(
        self, tab: Tab, path: str, expected: str | None
    ) -> None:
        await sign_in(tab, await add_user(is_verified=False))
        tab.login.redirect_to = "/admin/users"
        tab.visit(path)

        assert redirect_path(await tab.login.redir()) == expected
        assert tab.login.redirect_to == ""


class TestLeaveWelcomeIfApproved:
    async def _pending(self, tab: Tab) -> User:
        user = await add_user(is_verified=False)
        await sign_in(tab, user)
        tab.visit("/welcome")
        return user

    async def test_anonymous_goes_to_login(self, tab: Tab) -> None:
        event = await tab.login.leave_welcome_if_approved()

        assert redirect_path(event) == "/login"

    async def test_pending_user_stays(self, tab: Tab) -> None:
        await self._pending(tab)

        assert await tab.login.leave_welcome_if_approved() is None

    async def test_approval_counts_at_once(self, tab: Tab) -> None:
        user = await self._pending(tab)
        await get_user_service().update(user.user_id, UserUpdate(is_verified=True))

        event = await tab.login.leave_welcome_if_approved()

        assert redirect_path(event) == "/"
        assert tab.session.user is not None
        assert tab.session.user.is_verified is True


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/oauth/azure/callback", True),
        ("/oauth/github/callback/", True),
        ("/login", False),
        ("/oauth/azure", False),
    ],
)
def test_oauth_callback_path(path: str, expected: bool) -> None:
    assert LoginState._is_oauth_callback_path(path) is expected
