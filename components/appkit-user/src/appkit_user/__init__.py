"""Login, sessions, access control and user management for Reflex apps."""

from appkit_auth.public_path import use_public_prefix


def _reflex_frontend_path() -> str:
    # Reading the Reflex config runs the app's rxconfig.py, which may itself
    # import this package.
    from reflex.config import get_config  # noqa: PLC0415

    return get_config().frontend_path or ""


use_public_prefix(_reflex_frontend_path)
