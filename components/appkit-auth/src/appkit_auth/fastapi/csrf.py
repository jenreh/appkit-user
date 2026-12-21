"""Protects cookies against requests that pages of other origins send."""

import logging
from typing import Final

from fastapi import status
from starlette.requests import Request

from appkit_auth.configuration import get_auth_config
from appkit_auth.fastapi.errors import api_error

logger = logging.getLogger(__name__)

_SAFE_METHODS: Final = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


def check_origin(request: Request) -> None:
    """Refuse a write that a page of an unknown origin has sent.

    ``SameSite`` alone does not stop pages on other subdomains. Browsers always
    send ``Origin`` with a write, so a request without it is no browser.

    Raises:
        HTTPException: 403 with the code ``origin_refused``.
    """
    if request.method in _SAFE_METHODS:
        return
    origin = request.headers.get("origin")
    if origin is None or origin in _known_origins(request):
        return
    logger.warning(
        "Request of a foreign origin refused: path=%s origin=%r",
        request.url.path,
        origin,
    )
    raise api_error(
        status.HTTP_403_FORBIDDEN,
        "origin_refused",
        "This origin may not send requests with a session cookie.",
    )


def _known_origins(request: Request) -> set[str]:
    config = get_auth_config()
    # Behind a proxy the app may not know its public address. Then the
    # configured one matches.
    own = f"{request.url.scheme}://{request.url.netloc}"
    return {own, config.own_origin, *config.trusted_origins}
