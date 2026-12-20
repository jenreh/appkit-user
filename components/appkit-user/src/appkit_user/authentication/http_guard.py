"""Session guard for page loads.

``SessionGuardMiddleware`` is a plain ASGI middleware that redirects anonymous
page loads to the login route before the app shell is served. REST routes use
the ``RequiredSession`` dependency of ``appkit_auth.fastapi``.

Two caveats:

* PROD-ONLY. In development Vite serves the pages on port 8080 and this
  middleware never sees them; only the single-port production deployment
  routes page HTML through the backend. It is a hardening layer for direct URL
  entry, bookmarks and hard refreshes — the primary gate is ``SessionFilter``
  on the WebSocket event stream.
* FRONT DOOR ONLY. ``StaticFiles(html=True)`` serves the same ``index.html``
  for every route, so this middleware cannot make per-route decisions about
  the response body. All it can do is redirect before the shell goes out.
"""

import logging
from pathlib import PurePosixPath
from typing import Final

from reflex.config import get_config
from starlette import status
from starlette.requests import Request
from starlette.responses import RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from appkit_auth.fastapi import session_cookie_token
from appkit_auth.public_path import public_path, strip_public_prefix
from appkit_auth.users import is_pending_approval
from appkit_auth.wiring import get_session_validator
from appkit_user.authentication.route_access import (
    LOGIN_ROUTE,
    is_public_route,
    is_route_allowed_for_pending,
    is_session_filter_enabled,
    welcome_route,
)

logger = logging.getLogger(__name__)

_GUARDED_METHODS: Final = frozenset({"GET", "HEAD"})

# Framework and asset prefixes that never render a page. ``/_event`` is listed
# deliberately: the login page needs a live socket to submit credentials, so
# the Reflex event stream and its websocket handshake must NEVER be gated.
_PASSTHROUGH_PREFIXES: Final = (
    "/_event",
    "/_upload",
    "/ping",
    "/_health",
    "/api",
    "/.well-known",
    "/_next",
    "/assets",
    "/static",
)

_ASSET_SUFFIXES: Final = frozenset(
    {
        ".css",
        ".gif",
        ".ico",
        ".jpeg",
        ".jpg",
        ".js",
        ".json",
        ".map",
        ".mjs",
        ".otf",
        ".png",
        ".svg",
        ".ttf",
        ".txt",
        ".webmanifest",
        ".webp",
        ".woff",
        ".woff2",
    }
)

_VALIDATOR: Final = get_session_validator()


def _has_passthrough_prefix(path: str) -> bool:
    """Whether the path is (or lives under) a framework/asset prefix."""
    return any(
        path == prefix or path.startswith(f"{prefix}/")
        for prefix in _PASSTHROUGH_PREFIXES
    )


def _is_asset_path(path: str) -> bool:
    """Whether the last path segment carries a static-asset file extension."""
    return PurePosixPath(path).suffix.lower() in _ASSET_SUFFIXES


def _app_relative_path(path: str) -> str:
    """Request path without the mount prefix and the app's frontend prefix.

    ``backend_path`` covers mount mode; the public prefix covers single-port
    deployments, where page requests carry ``frontend_path``.
    """
    backend_path = get_config().backend_path.rstrip("/")
    if backend_path and (path == backend_path or path.startswith(f"{backend_path}/")):
        return path[len(backend_path) :] or "/"
    return strip_public_prefix(path)


def _is_guarded_path(path: str) -> bool:
    """Whether a path addresses a page that requires a valid session."""
    if _has_passthrough_prefix(path) or _is_asset_path(path):
        return False
    return not is_public_route(path)


class SessionGuardMiddleware:
    """Redirect page loads without a valid session to the login route.

    Only ``GET``/``HEAD`` requests for page routes are inspected; framework
    endpoints, static assets and public routes pass straight through, as does
    every request when the session filter is disabled by configuration.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    def _is_guarded(self, scope: Scope) -> bool:
        if scope["type"] != "http" or not is_session_filter_enabled():
            return False
        if scope.get("method", "").upper() not in _GUARDED_METHODS:
            return False
        return _is_guarded_path(_app_relative_path(scope.get("path", "/")))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._is_guarded(scope):
            await self.app(scope, receive, send)
            return

        path = _app_relative_path(scope.get("path", "/"))
        result = await _VALIDATOR.validate(session_cookie_token(Request(scope)))
        if result.is_valid:
            if is_pending_approval(result.user) and not is_route_allowed_for_pending(
                path
            ):
                logger.debug("Page load of pending user fenced: path=%s", path)
                await _redirect(welcome_route())(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return

        logger.warning("Page load denied: path=%s status=%s", path, result.status)
        await _redirect(LOGIN_ROUTE)(scope, receive, send)


def _redirect(route: str) -> RedirectResponse:
    """Uncached 302 to an app route, with the public path prefix applied."""
    return RedirectResponse(
        public_path(route),
        status_code=status.HTTP_302_FOUND,
        headers={"cache-control": "no-store"},
    )


def add_session_guard(asgi_app: ASGIApp) -> ASGIApp:
    """Wrap an ASGI app with the page-load session guard."""
    return SessionGuardMiddleware(asgi_app)
