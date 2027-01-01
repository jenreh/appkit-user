"""Tests for the pages that request and confirm a password reset."""

from datetime import timedelta
from typing import Any

import pytest
from _events import redirect_path, run_handler, toast_text
from _states import Tab, add_user, open_tab
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.clock import utc_now
from appkit_auth.passwords import PasswordResetType, ResetTokenIssuer
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import User
from appkit_auth.wiring import get_password_reset_service
from appkit_commons.testing import TEST_PASSWORD
from appkit_user.authentication.password_reset_states import (
    PasswordResetConfirmState,
    PasswordResetRequestState,
)

_PATCH = "appkit_user.authentication.password_reset_states"
_NEW = "Brand-new-secret-1"


@pytest.fixture
async def tab(auth_database: async_sessionmaker[AsyncSession]) -> Tab:  # noqa: ARG001
    return await open_tab("/password-reset")


@pytest.fixture
async def user(tab: Tab) -> User:  # noqa: ARG001
    return await add_user(name="")


async def _issue_token(user: User, lifetime: timedelta = timedelta(hours=1)) -> str:
    async with sql_unit_of_work() as work:
        return await ResetTokenIssuer(lifetime, utc_now).issue(
            work.reset_tokens, user, PasswordResetType.USER_INITIATED
        )


def _crash() -> None:
    raise RuntimeError("db down")


class TestRequest:
    @pytest.fixture
    async def state(self, tab: Tab) -> PasswordResetRequestState:
        return await tab.state(PasswordResetRequestState)

    async def test_set_email_normalizes(self, state: PasswordResetRequestState) -> None:
        state.email_error = "old"

        state.set_email("  Alice@Test.COM  ")

        assert state.email == "alice@test.com"
        assert state.email_error == ""

    async def test_malformed_address(self, state: PasswordResetRequestState) -> None:
        state.set_email("not-valid")

        await run_handler(state.request_password_reset())

        assert state.email_error == "Bitte geben Sie eine gültige E-Mail-Adresse ein."
        assert state.is_submitted is False
        assert state.is_loading is False

    @pytest.mark.parametrize("email", ["alice@example.com", "nobody@example.com"])
    async def test_every_other_address_looks_the_same(
        self,
        state: PasswordResetRequestState,
        user: User,  # noqa: ARG002
        email: str,
    ) -> None:
        state.set_email(email)

        await run_handler(state.request_password_reset())

        assert state.is_submitted is True
        assert state.email_error == ""
        assert state.is_loading is False


class TestValidateToken:
    @pytest.fixture
    async def state(self, tab: Tab) -> PasswordResetConfirmState:
        return await tab.state(PasswordResetConfirmState)

    async def _open(
        self, tab: Tab, state: PasswordResetConfirmState, **query: str
    ) -> list[Any]:
        tab.visit("/password-reset/confirm", **query)
        return await run_handler(state.validate_token())

    async def test_valid(
        self, tab: Tab, state: PasswordResetConfirmState, user: User
    ) -> None:
        token = await _issue_token(user)

        events = await self._open(tab, state, token=token)

        assert events == []
        assert state.token == token
        assert state.token_error == ""
        assert state.user_email == user.email
        assert state.user_name == "alice"
        assert state.user_id == user.user_id

    async def test_valid_token_clears_the_error_of_an_older_link(
        self, tab: Tab, state: PasswordResetConfirmState, user: User
    ) -> None:
        await self._open(tab, state, token="outdated")
        assert state.token_error

        await self._open(tab, state, token=await _issue_token(user))

        assert state.token_error == ""

    @pytest.mark.parametrize(
        ("query", "expected"),
        [
            ({}, "Kein gültiger Token gefunden."),
            ({"token": "made-up"}, "Ungültiger oder abgelaufener Token."),
        ],
    )
    async def test_missing_or_unknown(
        self,
        tab: Tab,
        state: PasswordResetConfirmState,
        query: dict[str, str],
        expected: str,
    ) -> None:
        (event,) = await self._open(tab, state, **query)

        assert redirect_path(event) == "/password-reset"
        assert state.token_error == expected

    async def test_used(
        self, tab: Tab, state: PasswordResetConfirmState, user: User
    ) -> None:
        token = await _issue_token(user)
        await get_password_reset_service().confirm_reset(token, _NEW)

        (event,) = await self._open(tab, state, token=token)

        assert redirect_path(event) == "/password-reset"
        assert state.token_error == "Dieser Token wurde bereits verwendet."

    async def test_expired(
        self, tab: Tab, state: PasswordResetConfirmState, user: User
    ) -> None:
        token = await _issue_token(user, timedelta(seconds=-1))

        (event,) = await self._open(tab, state, token=token)

        assert redirect_path(event) == "/password-reset"
        assert state.token_error == "Dieser Token ist abgelaufen."

    async def test_database_error(
        self,
        tab: Tab,
        state: PasswordResetConfirmState,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("appkit_auth.unit_of_work.get_asyncdb_session", _crash)

        (event,) = await self._open(tab, state, token="token")

        assert redirect_path(event) == "/password-reset"
        assert state.token_error == "Fehler bei der Token-Validierung."


class TestPasswordFields:
    @pytest.fixture
    async def state(self, tab: Tab) -> PasswordResetConfirmState:
        return await tab.state(PasswordResetConfirmState)

    @pytest.mark.parametrize(
        ("password", "strength"),
        [
            ("", 0),
            ("aaa", 20),
            ("a" * 13, 40),
            ("A" * 6 + "b" * 7, 60),
            ("Abcdefghijk1", 80),
            (TEST_PASSWORD, 100),
        ],
    )
    async def test_strength(
        self, state: PasswordResetConfirmState, password: str, strength: int
    ) -> None:
        state.password_error = state.password_history_error = "old"

        state.set_new_password(password)

        assert state.strength_value == strength
        assert (state.password_error, state.password_history_error) == ("", "")

    async def test_confirmation(self, state: PasswordResetConfirmState) -> None:
        state.set_new_password(_NEW)

        state.set_confirm_password(f"{_NEW}-other")
        assert state.password_error != ""

        state.set_confirm_password(_NEW)
        assert state.password_error == ""


class TestConfirm:
    @pytest.fixture
    async def state(self, tab: Tab, user: User) -> PasswordResetConfirmState:
        state = await tab.state(PasswordResetConfirmState)
        state.token = await _issue_token(user)
        state.new_password = state.confirm_password = _NEW
        return state

    async def _submit(self, state: PasswordResetConfirmState) -> list[Any]:
        """Submit and return the events, without the plain state updates."""
        events = await run_handler(state.confirm_password_reset())
        assert state.is_loading is False
        return [event for event in events if event is not None]

    async def test_success(self, state: PasswordResetConfirmState, user: User) -> None:
        toast, redirect = await self._submit(state)

        assert "erfolgreich" in str(toast_text(toast))
        assert redirect_path(redirect) == "/login"
        outcome = await get_password_reset_service().change_password(
            user.user_id, _NEW, f"{_NEW}-next"
        )
        assert outcome == "success"

    async def test_weak_password(self, state: PasswordResetConfirmState) -> None:
        # The rules come first, also if the confirmation differs.
        state.new_password = "weak"

        assert await self._submit(state) == []
        assert "mindestens 12 Zeichen" in state.password_error

    async def test_confirmation_differs(self, state: PasswordResetConfirmState) -> None:
        state.confirm_password = f"{_NEW}-other"

        assert await self._submit(state) == []
        assert state.password_error != ""
        inspection = await get_password_reset_service().inspect_token(state.token)
        assert inspection.status == "valid"

    async def test_unusable_token(self, state: PasswordResetConfirmState) -> None:
        state.token = "made-up"

        toast, redirect = await self._submit(state)

        assert toast_text(toast) == "Token ist ungültig oder abgelaufen."
        assert redirect_path(redirect) == "/password-reset"

    async def test_reused_password(
        self, state: PasswordResetConfirmState, user: User
    ) -> None:
        await self._submit(state)
        state.token = await _issue_token(user)

        assert await self._submit(state) == []
        assert "bereits verwendet" in state.password_history_error

    async def test_database_error(
        self, state: PasswordResetConfirmState, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("appkit_auth.unit_of_work.get_asyncdb_session", _crash)

        (event,) = await self._submit(state)

        assert toast_text(event) == "Fehler beim Zurücksetzen des Passworts."
