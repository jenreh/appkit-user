# ruff: noqa: ARG002, SLF001, S105, S106
"""Tests for the admin approval gate of new OAuth users.

Covers the handler decorators, the shared pending helpers and the configuration
defaults. The redirects of pending users are in ``test_auth_login_flows.py``.
"""

from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import reflex as rx
from _events import redirect_path

from appkit_auth.sessions.domain import SessionStatus, SessionValidationResult
from appkit_auth.users.domain import User, is_pending_approval
from appkit_user.authentication import decorators
from appkit_user.authentication.route_access import is_route_allowed_for_pending
from appkit_user.authentication.states import UserSession
from appkit_user.configuration import AuthenticationConfiguration

_DECORATORS = "appkit_user.authentication.decorators"


def _user(is_verified: bool) -> User:
    return User(user_id=1, name="testuser", is_verified=is_verified)


# ============================================================================
# Shared helpers
# ============================================================================


class TestPendingHelpers:
    def test_unverified_user_is_pending(self) -> None:
        assert is_pending_approval(_user(is_verified=False)) is True

    def test_verified_user_is_not_pending(self) -> None:
        assert is_pending_approval(_user(is_verified=True)) is False

    def test_anonymous_is_not_pending(self) -> None:
        assert is_pending_approval(None) is False

    @pytest.mark.parametrize(
        ("path", "allowed"),
        [
            ("/welcome", True),
            ("/welcome/", True),
            ("/welcome?x=1", True),
            ("/login", True),
            ("/oauth/github/callback", True),
            ("/", False),
            ("/admin/users", False),
            ("/welcome-other", False),
        ],
    )
    def test_routes_allowed_for_pending(self, path: str, allowed: bool) -> None:
        assert is_route_allowed_for_pending(path) is allowed


class TestConfigurationDefaults:
    def test_approval_on_by_default(self) -> None:
        config = AuthenticationConfiguration(server_url="http://x", server_port=0)

        assert config.require_admin_approval is True
        assert config.welcome_route == "/welcome"
        assert config.user_admin_route == "/admin/users"


# ============================================================================
# Handler decorators
# ============================================================================


class _LoginStateStub:
    """The LoginState attributes the decorators read and write."""

    def __init__(self, token: str, user_id: int) -> None:
        self.session_cookie = token
        self.auth_token = ""
        self.user_id = user_id
        self.login_route = "/login"
        self.redirect_to = ""
        self.router = SimpleNamespace(url=SimpleNamespace(path="/reports"))
        self._cache_session = MagicMock()


class _DecoratedState:
    """Minimal state the decorators can resolve their states from."""

    def __init__(self, token: str = "tok", user_id: int = 3) -> None:  # noqa: S107
        self.login_state = _LoginStateStub(token, user_id)
        self.user_session = SimpleNamespace(terminate_session=AsyncMock())
        self.ran = False

    async def get_state(self, cls: type) -> Any:
        return self.user_session if cls is UserSession else self.login_state

    @decorators.is_authenticated
    async def handler(self) -> str:
        self.ran = True
        return "done"

    @decorators.is_authenticated
    async def gen_handler(self) -> Any:
        self.ran = True
        yield "done"

    @decorators.requires_admin
    async def admin_handler(self) -> str:
        self.ran = True
        return "done"

    @decorators.requires_admin
    async def gen_admin_handler(self) -> Any:
        self.ran = True
        yield "done"


def _valid(user: User) -> SessionValidationResult:
    return SessionValidationResult(SessionStatus.VALID, user=user)


_ADMIN = User(user_id=3, is_admin=True, is_verified=True)


class TestDecorators:
    """Every guarded call is checked against the database, never the cache."""

    @pytest.fixture(autouse=True)
    def validator(self) -> Iterator[MagicMock]:
        """The session validator; an approved admin's session by default."""
        with patch(f"{_DECORATORS}._VALIDATOR") as mock_validator:
            mock_validator.validate = AsyncMock(return_value=_valid(_ADMIN))
            yield mock_validator

    @pytest.mark.asyncio
    async def test_session_is_validated_on_every_call(
        self, validator: MagicMock
    ) -> None:
        state = _DecoratedState(token="tok", user_id=3)

        await state.handler()
        await state.admin_handler()

        assert validator.validate.await_count == 2
        validator.validate.assert_awaited_with("tok", 3)

    @pytest.mark.asyncio
    async def test_cookie_is_preferred_over_local_storage(
        self, validator: MagicMock
    ) -> None:
        state = _DecoratedState(token="cookie")
        state.login_state.auth_token = "local"

        await state.handler()

        assert validator.validate.await_args.args[0] == "cookie"

    @pytest.mark.asyncio
    async def test_valid_session_refreshes_the_cached_user(
        self, validator: MagicMock
    ) -> None:
        state = _DecoratedState()

        assert await state.handler() == "done"
        state.login_state._cache_session.assert_called_once_with(
            validator.validate.return_value
        )

    @pytest.mark.asyncio
    async def test_approved_user_runs_the_handler(self, validator: MagicMock) -> None:
        validator.validate.return_value = _valid(_user(is_verified=True))
        state = _DecoratedState()

        assert await state.handler() == "done"
        assert [e async for e in state.gen_handler()] == ["done"]

    @pytest.mark.asyncio
    async def test_pending_user_is_sent_to_welcome(self, validator: MagicMock) -> None:
        validator.validate.return_value = _valid(_user(is_verified=False))
        state = _DecoratedState()

        result = await state.handler()
        events = [e async for e in state.gen_handler()]

        assert state.ran is False
        assert redirect_path(result) == "/welcome"
        assert redirect_path(events[0]) == "/welcome"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status", [SessionStatus.ABSENT, SessionStatus.EXPIRED])
    async def test_dead_session_is_dropped_and_sent_to_login(
        self, validator: MagicMock, status: SessionStatus
    ) -> None:
        # Revoked, expired, or owned by a deactivated user: the cached
        # authenticated_user would still say "signed in".
        validator.validate.return_value = SessionValidationResult(status)
        state = _DecoratedState()

        result = await state.admin_handler()

        assert state.ran is False
        assert redirect_path(result) == "/login"
        state.user_session.terminate_session.assert_awaited_once()
        assert state.login_state.redirect_to == "/reports"

    @pytest.mark.asyncio
    async def test_anonymous_caller_is_sent_to_login(
        self, validator: MagicMock
    ) -> None:
        validator.validate.return_value = SessionValidationResult(SessionStatus.ABSENT)
        state = _DecoratedState(token="", user_id=0)

        events = [e async for e in state.gen_handler()]

        assert state.ran is False
        assert redirect_path(events[0]) == "/login"
        state.user_session.terminate_session.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("path", ["/login", "/login/"])
    async def test_login_page_is_not_remembered(
        self, validator: MagicMock, path: str
    ) -> None:
        validator.validate.return_value = SessionValidationResult(SessionStatus.ABSENT)
        state = _DecoratedState(token="", user_id=0)
        state.login_state.router.url.path = path

        await state.handler()

        assert state.login_state.redirect_to == ""

    @pytest.mark.asyncio
    async def test_database_error_refuses_but_keeps_the_session(
        self, validator: MagicMock
    ) -> None:
        validator.validate.return_value = SessionValidationResult(SessionStatus.ERROR)
        state = _DecoratedState()

        result = await state.admin_handler()

        assert state.ran is False
        assert result is not None
        assert redirect_path(result) is None
        state.user_session.terminate_session.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_approved_admin_runs_admin_actions(self) -> None:
        state = _DecoratedState()

        assert await state.admin_handler() == "done"
        assert [e async for e in state.gen_admin_handler()] == ["done"]

    @pytest.mark.asyncio
    async def test_demoted_admin_is_refused(self, validator: MagicMock) -> None:
        # The database no longer says admin, whatever the cached user says.
        validator.validate.return_value = _valid(
            User(user_id=3, is_admin=False, is_verified=True)
        )
        state = _DecoratedState()

        result = await state.admin_handler()
        events = [e async for e in state.gen_admin_handler()]

        assert state.ran is False
        assert result is not None
        assert redirect_path(result) is None
        assert len(events) == 1

    @pytest.mark.asyncio
    async def test_pending_admin_is_denied_admin_action(
        self, validator: MagicMock
    ) -> None:
        validator.validate.return_value = _valid(
            User(user_id=3, is_admin=True, is_verified=False)
        )
        state = _DecoratedState()

        await state.admin_handler()

        assert state.ran is False

    @pytest.mark.parametrize(
        "guard", [decorators.is_authenticated, decorators.requires_admin]
    )
    def test_synchronous_handler_is_refused_at_import(
        self, guard: Callable[..., Any]
    ) -> None:
        def handler(self: Any) -> None:
            return None

        with pytest.raises(TypeError, match="synchronous handler"):
            guard(handler)

    def test_guarded_handlers_are_marked(self) -> None:
        marker = decorators.GUARD_ATTRIBUTE

        assert getattr(_DecoratedState.handler, marker) == "is_authenticated"
        assert getattr(_DecoratedState.gen_admin_handler, marker) == "requires_admin"

    @pytest.mark.asyncio
    async def test_state_is_checked_under_its_lock(self) -> None:
        state = MagicMock(spec=rx.State)
        with patch(
            f"{_DECORATORS}._denial", AsyncMock(return_value=(False, None))
        ) as denial:
            assert await decorators._check(state, "start", admin=True) == (False, None)

        state.__aenter__.assert_awaited_once()
        state.__aexit__.assert_awaited_once()
        denial.assert_awaited_once_with(state, "start", admin=True)

    @pytest.mark.asyncio
    async def test_non_state_is_checked_without_entering(self) -> None:
        stub = _DecoratedState()
        with patch(
            f"{_DECORATORS}._denial", AsyncMock(return_value=(True, None))
        ) as denial:
            assert await decorators._check(stub, "start", admin=False) == (True, None)

        denial.assert_awaited_once_with(stub, "start", admin=False)
