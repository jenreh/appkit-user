"""Web origins, written the way browsers send them in the ``Origin`` header."""

from typing import Final
from urllib.parse import urlsplit

__all__ = ["DEFAULT_PORTS", "exact_origin", "origin_of"]

DEFAULT_PORTS: Final = {"http": 80, "https": 443}


def origin_of(url: str) -> str:
    """Scheme, host and port of a web address, without the default port.

    Raises:
        ValueError: If ``url`` is not an absolute http or https address.
    """
    parts = urlsplit(url)
    if parts.scheme not in DEFAULT_PORTS or not parts.hostname:
        raise ValueError(f"{url!r} is not a web address")
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    if parts.port is None or parts.port == DEFAULT_PORTS[parts.scheme]:
        return f"{parts.scheme}://{host}"
    return f"{parts.scheme}://{host}:{parts.port}"


def exact_origin(value: str) -> str:
    """``value`` as an origin. It must not hold anything else.

    Raises:
        ValueError: For a wildcard, a path, a user name and so on.
    """
    message = f"{value!r} is not an exact origin like https://app.example.com"
    try:
        origin = origin_of(value)
    except ValueError as error:
        raise ValueError(message) from error
    parts = urlsplit(value.removesuffix("/"))
    if parts.path or parts.query or parts.fragment or {"@", "*"} & set(value):
        raise ValueError(message)
    return origin
