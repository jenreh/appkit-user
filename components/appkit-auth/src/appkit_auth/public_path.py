"""Path prefix of an app served below the site root, e.g. ``/knai``.

There is no prefix until the app names a source with ``use_public_prefix``.
appkit-user does so for Reflex's ``frontend_path``.
"""

import re
from collections.abc import Callable
from urllib.parse import urlsplit

__all__ = [
    "app_slug",
    "default_session_cookie_name",
    "public_path",
    "public_prefix",
    "public_url",
    "safe_redirect_path",
    "strip_public_prefix",
    "use_public_prefix",
]


def _site_root() -> str:
    return ""


_source: Callable[[], str] = _site_root


def use_public_prefix(source: Callable[[], str]) -> None:
    """Read the path prefix from ``source`` on every use.

    Call it before the configuration is read: the session cookie name and the
    URLs in emails depend on the prefix.
    """
    global _source  # noqa: PLW0603
    _source = source


def public_prefix() -> str:
    """Path prefix of this app: "" when it is served at the site root."""
    stripped = _source().strip("/")
    return f"/{stripped}" if stripped else ""


def app_slug() -> str:
    """The prefix as an identifier: ``/apps/my-app`` -> ``apps_my_app``."""
    return re.sub(r"[^A-Za-z0-9]+", "_", public_prefix()).strip("_")


def default_session_cookie_name() -> str:
    """``knai_session`` under ``/knai``, ``reflex_session`` at the site root."""
    slug = app_slug()
    return f"{slug}_session" if slug else "reflex_session"


def public_path(path: str) -> str:
    """Absolute app path with the app prefix; other values unchanged."""
    if not path.startswith("/") or path.startswith("//"):
        return path
    prefix = public_prefix()
    if not prefix or path == prefix or path.startswith(f"{prefix}/"):
        return path
    return f"{prefix}{path}"


def strip_public_prefix(path: str) -> str:
    """App relative route of a browser path, e.g. ``/knai/login`` -> ``/login``.

    Route checks and redirect targets must not carry the prefix.
    """
    prefix = public_prefix()
    if prefix and (path == prefix or path.startswith(f"{prefix}/")):
        return path[len(prefix) :] or "/"
    return path


def public_url(base_url: str, path: str = "") -> str:
    """``base_url`` plus the app prefix plus the app relative ``path``.

    The prefix is not added when ``base_url`` already ends with it, so a
    configured URL like ``https://x/knai`` keeps working.
    """
    base = base_url.rstrip("/")
    prefix = public_prefix()
    if prefix and not urlsplit(base).path.endswith(prefix):
        base = f"{base}{prefix}"
    return f"{base}{path}"


def safe_redirect_path(path: str) -> str:
    """Return ``path`` if it is a local path, otherwise an empty string.

    Post-login redirect targets come from the client, so they must not be
    trusted. A value starting with ``//`` or ``/\\`` is a protocol-relative URL
    that navigates off-site, which would make the login flow an open redirect.

    A literal ``<`` or ``>`` is refused too: Reflex decodes ``<reflex.Var>``
    markers in redirect targets, and a crafted marker hangs that decoder.
    Browsers always percent-encode both characters in a real URL.

    Whitespace and control characters are refused as well: browsers drop tab,
    CR and LF from a URL, so ``/<TAB>/evil.com`` would become ``//evil.com``.

    Args:
        path: Candidate redirect target.

    Returns:
        The path when it is a safe same-origin target, else "".
    """
    if not path.startswith("/") or path.startswith(("//", "/\\")):
        return ""
    if "<" in path or ">" in path or any(_is_blank_or_control(c) for c in path):
        return ""
    return path


def _is_blank_or_control(char: str) -> bool:
    return char.isspace() or not char.isprintable()
