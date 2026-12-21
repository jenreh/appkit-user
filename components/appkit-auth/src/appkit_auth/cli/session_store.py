"""Keeps the session of the signed-in administrator between two commands.

The token of a normal session is as sensitive as the cookie of a browser, so it
goes into the keyring of the operating system. A server or a container often has
none. There, a file holds it that only the owner can read. The file is outside of
the project, so nobody commits it.

The file exists only if the last login could not use the keyring. So it comes
first, and an older token in the keyring does not count.
"""

import contextlib
import hashlib
import logging
import os
from pathlib import Path
from typing import Final

import keyring
from keyring.errors import KeyringError, NoKeyringError

__all__ = ["delete_token", "read_token", "save_token", "session_file"]

logger = logging.getLogger(__name__)

_SERVICE: Final = "appkit-auth"


def session_file() -> Path:
    """The file for the project in the current folder, if there is no keyring."""
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    project = hashlib.sha256(_project().encode()).hexdigest()
    return Path(state) / "appkit-auth" / f"{project[:32]}.session"


def read_token() -> str:
    """The saved token, or "" if there is none."""
    try:
        return session_file().read_text("utf-8").strip()
    except FileNotFoundError:
        return _read_keyring()


def save_token(token: str) -> None:
    """Replace the saved token."""
    if _write_keyring(token):
        session_file().unlink(missing_ok=True)
        return
    _write_file(token)
    logger.warning("No keyring can be used. The session is in %s", session_file())


def delete_token() -> None:
    session_file().unlink(missing_ok=True)
    # Also raised if there is no such entry.
    with contextlib.suppress(KeyringError):
        keyring.delete_password(_SERVICE, _project())


def _project() -> str:
    """Each project has its own session. The user sees this name in the keyring."""
    return str(Path.cwd().resolve())


def _read_keyring() -> str:
    try:
        return keyring.get_password(_SERVICE, _project()) or ""
    except NoKeyringError:
        return ""
    except KeyringError as e:
        logger.warning("The keyring can't be read: %s", e)
        return ""


def _write_keyring(token: str) -> bool:
    try:
        keyring.set_password(_SERVICE, _project(), token)
        # A keyring that the user has switched off takes everything silently.
        return keyring.get_password(_SERVICE, _project()) == token
    except KeyringError as e:
        logger.debug("The keyring can't be used: %s", e)
        return False


def _write_file(token: str) -> None:
    path = session_file()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # An existing file would keep its permissions.
    path.unlink(missing_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(token)
