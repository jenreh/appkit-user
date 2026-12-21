"""The session cookie."""

from datetime import datetime
from urllib.parse import unquote

from starlette.requests import Request
from starlette.responses import Response

from appkit_auth.clock import utc_now
from appkit_auth.configuration import get_auth_config

__all__ = [
    "clear_cookie",
    "clear_session_cookie",
    "seconds_until",
    "session_cookie_token",
    "set_cookie",
    "set_session_cookie",
]


def session_cookie_token(request: Request) -> str:
    """The session token from the cookie, percent-decoded, or "".

    The frontend cookie library percent-encodes the value (tokens contain
    ``;``, ``%`` and the like) and Starlette does not decode cookies.
    """
    name = get_auth_config().effective_session_cookie_name
    return unquote(request.cookies.get(name, ""))


def set_session_cookie(response: Response, token: str, expires_at: datetime) -> None:
    """Keep the session in the browser until it expires."""
    name = get_auth_config().effective_session_cookie_name
    set_cookie(response, name, token, seconds_until(expires_at))


def clear_session_cookie(response: Response) -> None:
    clear_cookie(response, get_auth_config().effective_session_cookie_name)


def set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    """Set a cookie that scripts can't read.

    ``lax`` and not ``strict``: the first page after a link from another site
    has to see the session, and an OAuth callback its state.
    """
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        secure=get_auth_config().session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def clear_cookie(response: Response, name: str) -> None:
    set_cookie(response, name, "", 0)


def seconds_until(moment: datetime) -> int:
    return max(0, int((moment - utc_now()).total_seconds()))
