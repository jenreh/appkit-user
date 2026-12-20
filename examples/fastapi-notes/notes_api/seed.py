"""Fills the database with dummy data: `uv run python -m notes_api.seed`.

Only for this example. The first administrator of your own app comes from
`appkit-auth bootstrap-admin`.
"""

import asyncio
import logging
import secrets
from pathlib import Path
from typing import Final

from dotenv import set_key

import notes_api.configuration  # noqa: F401  loads the settings
from appkit_auth.database import init_user_database
from appkit_auth.users import EmailAlreadyUsedError, UserCreate
from appkit_auth.wiring import get_user_service
from appkit_commons.configuration.secret_provider import (
    SecretNotFoundError,
    get_secret,
)
from appkit_commons.database.session import get_async_session_manager
from notes_api.notes import add_note, create_note_table
from notes_api.roles import EDITOR, VIEWER

logger = logging.getLogger(__name__)

ENV_FILE: Final = Path(".env")
PASSWORD_ENTRY: Final = "demo-password"  # noqa: S105  the name, not the value

# `is_verified` means that an administrator has let the user in.
USERS: Final = (
    UserCreate(
        email="ada@example.com", name="Ada Admin", is_verified=True, is_admin=True
    ),
    UserCreate(
        email="erin@example.com",
        name="Erin Editor",
        is_verified=True,
        roles=[EDITOR.name],
    ),
    UserCreate(
        email="vic@example.com",
        name="Vic Viewer",
        is_verified=True,
        roles=[VIEWER.name],
    ),
    UserCreate(email="nora@example.com", name="Nora New", roles=[VIEWER.name]),
)
NOTES: Final = {
    "ada@example.com": ["The office is closed on Friday."],
    "erin@example.com": [
        "The release is planned for Monday.",
        "Please add your topics to the agenda.",
    ],
}


async def seed(password: str) -> None:
    """Create the tables, the users and their notes. Existing users stay as they are."""
    await init_user_database()
    await create_note_table()
    for user in USERS:
        await _add_user(user, password)


async def _add_user(new_user: UserCreate, password: str) -> None:
    new_user = new_user.model_copy(update={"password": password})
    try:
        user = await get_user_service().create(new_user)
    except EmailAlreadyUsedError:
        logger.info("%s exists already", new_user.email)
        return
    for text in NOTES.get(user.email, []):
        await add_note(user, text)
    logger.info("Created %s", user.email)


def demo_password() -> str:
    """The password of all demo users. The first call writes a random one to `.env`."""
    try:
        return get_secret(PASSWORD_ENTRY)
    except SecretNotFoundError:
        # The prefix makes sure that all password rules are met.
        password = f"Demo-1{secrets.token_urlsafe(9)}"
        set_key(ENV_FILE, PASSWORD_ENTRY, password, quote_mode="never")
        return password


async def main() -> None:
    try:
        await seed(demo_password())
    finally:
        await get_async_session_manager().close()
    logger.info("The password of all users is %s in %s", PASSWORD_ENTRY, ENV_FILE)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(main())
