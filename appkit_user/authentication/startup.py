"""Brings the appkit-user tables up to date when the app starts."""

import contextlib
from collections.abc import AsyncGenerator

from appkit_commons.registry import service_registry
from appkit_user.authentication.backend.database.schema import (
    check_user_database,
    init_user_database,
)
from appkit_user.configuration import AuthenticationConfiguration


# Reflex waits for a context manager and stops the start if it fails. It would
# run a coroutine in the background, while requests are already served.
@contextlib.asynccontextmanager
async def user_database_lifespan() -> AsyncGenerator[None]:
    """Upgrade the tables, or only check them if `auto_migrate` is off."""
    if service_registry().get(AuthenticationConfiguration).auto_migrate:
        await init_user_database()
    else:
        await check_user_database()
    yield
