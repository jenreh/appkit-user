"""Which routes and states of the app need a session.

Reads the Reflex settings of ``AuthenticationConfiguration``. Whether a session
is valid is decided by ``SessionValidator`` of appkit-auth.

This module must not import ``appkit_user.authentication.states``, because
states imports from here.
"""

import fnmatch
from typing import Final

from appkit_auth.public_path import strip_public_prefix
from appkit_user.configuration import get_user_config

LOGIN_ROUTE: Final = "/login"


def _normalize_path(path: str) -> str:
    """Strip query/fragment and a trailing slash (except for the bare root)."""
    for separator in ("?", "#"):
        path = path.split(separator, 1)[0]
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"
    return path


def app_route(browser_path: str) -> str:
    """App relative route of a browser path, to compare it with another route.

    The built frontend serves ``/login`` as ``/login/``.
    """
    return _normalize_path(strip_public_prefix(browser_path))


def is_public_route(path: str) -> bool:
    """Check whether a path is reachable without a valid session.

    The allowlist is ``AuthenticationConfiguration.public_routes``; everything
    not matched is default-deny. Patterns are fnmatch globs, so ``*`` also
    matches ``/`` — ``/oauth/*/callback`` therefore matches any provider
    segment, and a pattern such as ``/docs/*`` matches nested paths too.
    ``protected_routes`` wins over ``public_routes``.

    Args:
        path: Request path, with or without query string.

    Returns:
        True if the path matches a public route and no protected route.
    """
    normalized = _normalize_path(path)
    config = get_user_config()

    def matches(patterns: list[str]) -> bool:
        return any(fnmatch.fnmatchcase(normalized, p) for p in patterns)

    return matches(config.public_routes) and not matches(config.protected_routes)


def welcome_route() -> str:
    """Route pending users are fenced to until an admin approves them."""
    return get_user_config().welcome_route


def is_route_allowed_for_pending(path: str) -> bool:
    """Whether a user awaiting approval may reach ``path``.

    Only the welcome page and the public routes are open to pending users.
    """
    return _normalize_path(path) == welcome_route() or is_public_route(path)


def is_state_gating_enabled() -> bool:
    """Whether the session filter gates events by their target handler."""
    return get_user_config().session_filter_state


def public_state_patterns() -> list[str]:
    """Configured class path patterns of states public to anonymous callers."""
    return get_user_config().public_states


def is_session_filter_enabled() -> bool:
    """Whether the session filter is active."""
    return get_user_config().session_filter_enabled
