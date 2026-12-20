"""The app. Reflex imports this module, because it has the name of the app."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import reflex as rx

import notes_app.pages
import notes_app.roles  # noqa: F401  registers the roles
from appkit_user.authentication import add_session_guard, install_session_filter
from notes_app.notes import create_note_table

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def note_table_lifespan() -> AsyncGenerator[None]:
    await create_note_table()
    yield


# Guards page loads in production, when Reflex serves the pages itself.
app = rx.App(api_transformer=add_session_guard)
# Guards every event, and creates or upgrades the auth_* tables at the start.
install_session_filter(app)
# After install_session_filter, because the notes refer to auth_users.
app.register_lifespan_task(note_table_lifespan)
