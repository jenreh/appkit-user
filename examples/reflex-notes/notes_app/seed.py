"""Fills the database with dummy data: `uv run python -m notes_app.seed`.

Only for this example. The first administrator of your own app comes from
`appkit-auth bootstrap-admin`.
"""

import asyncio
import logging
from typing import Final

import notes_app.configuration  # noqa: F401  loads the settings
from appkit_auth.clients import ClientCreate
from appkit_auth.database import init_user_database
from appkit_auth.users import UserCreate, UserUpdate
from appkit_auth.wiring import get_client_service, get_user_service
from appkit_commons.database.session import get_async_session_manager
from notes_app.notes import add_note, create_note_table
from notes_app.roles import EDITOR, READ_NOTES, VIEWER

logger = logging.getLogger(__name__)

# All demo users have this password. It is in the documentation, so the users are only
# for your own computer. Never run this module in an app that other people can reach.
DEMO_PASSWORD: Final = "Demo-Password-1"  # noqa: S105  betterleaks:allow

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
# An app without a user, so that the page "Apps" has a row. Its secret is not kept:
# create a new one on that page.
DEMO_APP: Final = ClientCreate(name="Reporting", permissions=[READ_NOTES])
NOTES: Final = {
    "ada@example.com": ["The office is closed on Friday."],
    "erin@example.com": [
        "The release is planned for Monday.",
        "Please add your topics to the agenda.",
    ],
}


async def seed(password: str) -> None:
    """Create the tables, the users, their notes and an app.

    Users from an earlier run keep their data, but get this password.
    """
    await init_user_database()
    await create_note_table()
    for user in USERS:
        await _add_user(user, password)
    await _add_demo_app()


async def _add_demo_app() -> None:
    clients = get_client_service()
    if all(app.name != DEMO_APP.name for app in await clients.list_clients()):
        await clients.create(DEMO_APP)
        logger.info("Registered the app %s", DEMO_APP.name)


async def _add_user(new_user: UserCreate, password: str) -> None:
    users = get_user_service()
    existing = await users.find_by_email(new_user.email)
    if existing is not None:
        await users.update(existing.user_id, UserUpdate(password=password))
        logger.info("%s exists already and gets the password", new_user.email)
        return
    user = await users.create(new_user.model_copy(update={"password": password}))
    for text in NOTES.get(user.email, []):
        await add_note(user, text)
    logger.info("Created %s", user.email)


async def main() -> None:
    try:
        await seed(DEMO_PASSWORD)
    finally:
        await get_async_session_manager().close()
    logger.info("Sign in as erin@example.com with the password from README.md")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(main())
