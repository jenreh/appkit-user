"""The session cookie of HTTP requests."""

from urllib.parse import unquote

from starlette.requests import Request

from appkit_auth.configuration import get_auth_config


def session_cookie_token(request: Request) -> str:
    """The session token from the cookie, percent-decoded, or "".

    The frontend cookie library percent-encodes the value (tokens contain
    ``;``, ``%`` and the like) and Starlette does not decode cookies.
    """
    name = get_auth_config().effective_session_cookie_name
    return unquote(request.cookies.get(name, ""))
