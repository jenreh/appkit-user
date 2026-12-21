"""Tests for the routes that need a session."""

from collections.abc import Iterator
from unittest.mock import patch

import pytest

from appkit_user.authentication.route_access import (
    LOGIN_ROUTE,
    is_public_route,
    is_session_filter_enabled,
)
from appkit_user.configuration import AuthenticationConfiguration

_PATCH = "appkit_user.authentication.route_access"


def _config(**overrides: object) -> AuthenticationConfiguration:
    """Build a real configuration object with the shipped defaults."""
    values: dict[str, object] = {
        "server_url": "http://localhost",
        "server_port": 3000,
    }
    values.update(overrides)
    return AuthenticationConfiguration(**values)  # type: ignore[arg-type]


@pytest.fixture
def auth_config() -> Iterator[AuthenticationConfiguration]:
    """Replace the lru_cached config lookup with a real config object."""
    config = _config()
    with patch(f"{_PATCH}.get_user_config", return_value=config):
        yield config


# ============================================================================
# is_public_route
# ============================================================================


@pytest.mark.usefixtures("auth_config")
@pytest.mark.parametrize(
    "path",
    ["/login", "/password-reset", "/password-reset/confirm"],
)
def test_public_route_exact_match(path: str) -> None:
    assert is_public_route(path) is True


@pytest.mark.usefixtures("auth_config")
@pytest.mark.parametrize("provider", ["github", "azure", "google", "apple"])
def test_public_route_oauth_callback_glob(provider: str) -> None:
    """``/oauth/*/callback`` must cover every configured provider."""
    assert is_public_route(f"/oauth/{provider}/callback") is True


@pytest.mark.usefixtures("auth_config")
@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/profile",
        "/users",
        "/oauth/github",
        "/oauth/github/callback/evil",
        "/login-extra",
        "/password-reset-extra",
    ],
)
def test_public_route_is_default_deny(path: str) -> None:
    assert is_public_route(path) is False


@pytest.mark.usefixtures("auth_config")
@pytest.mark.parametrize(
    "path",
    ["/login/", "/login?next=/profile", "/login#anchor", "/login/?next=/x"],
)
def test_public_route_normalizes_trailing_slash_and_query(path: str) -> None:
    assert is_public_route(path) is True


def test_public_route_preserves_bare_root() -> None:
    """A path that normalizes down to ``/`` stays ``/``, never the empty string."""
    with patch(f"{_PATCH}.get_user_config", return_value=_config(public_routes=["/"])):
        assert is_public_route("/") is True
        assert is_public_route("//") is True
        assert is_public_route("/?a=1") is True
        assert is_public_route("/profile") is False


def test_public_route_empty_allowlist_denies_everything() -> None:
    with patch(f"{_PATCH}.get_user_config", return_value=_config(public_routes=[])):
        assert is_public_route("/login") is False


def test_protected_route_overrides_public_glob() -> None:
    """``protected_routes`` carves a guarded page out of a public glob."""
    config = _config(
        public_routes=["/examples/*"],
        protected_routes=["/examples/secret", "/examples/admin-*"],
    )
    with patch(f"{_PATCH}.get_user_config", return_value=config):
        assert is_public_route("/examples/buttons") is True
        assert is_public_route("/examples/secret") is False
        assert is_public_route("/examples/secret/?x=1") is False
        assert is_public_route("/examples/admin-panel") is False


def test_protected_routes_default_empty() -> None:
    assert _config().protected_routes == []


def test_public_route_is_case_sensitive(
    auth_config: AuthenticationConfiguration,
) -> None:
    assert is_public_route("/Login") is False


# ============================================================================
# Config accessors and constants
# ============================================================================


@pytest.mark.parametrize("enabled", [True, False])
def test_is_session_filter_enabled_reads_config(enabled: bool) -> None:
    with patch(
        f"{_PATCH}.get_user_config",
        return_value=_config(session_filter_enabled=enabled),
    ):
        assert is_session_filter_enabled() is enabled


def test_login_route_constant() -> None:
    assert LOGIN_ROUTE == "/login"
