"""Brings the appkit-user tables up to date when the app starts."""

import contextlib
from collections.abc import AsyncGenerator

from appkit_auth.configuration import get_auth_config
from appkit_auth.database.schema import check_user_database, init_user_database


# Reflex waits for a context manager and stops the start if it fails. It would
# run a coroutine in the background, while requests are already served.
@contextlib.asynccontextmanager
async def user_database_lifespan() -> AsyncGenerator[None]:
    """Upgrade the tables, or only check them if `auto_migrate` is off."""
    if get_auth_config().auto_migrate:
        await init_user_database()
    else:
        await check_user_database()
    yield
