"""Runs the app on a new SQLite file with the dummy data."""

import asyncio
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from _demo import PASSWORD
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

# The settings are read when the app is imported, so the key has to exist before.
os.environ["APP_DB_ENCRYPTION_KEY"] = Fernet.generate_key().decode()

from appkit_commons.database.configuration import DatabaseConfig
from appkit_commons.database.session import get_async_session_manager
from appkit_commons.registry import service_registry
from notes_api.main import app
from notes_api.seed import seed


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    config = service_registry().get(DatabaseConfig)
    url = f"sqlite+aiosqlite:///{tmp_path / 'notes.db'}"
    monkeypatch.setattr(config, "url_override", url)
    get_async_session_manager.cache_clear()
    asyncio.run(_seed())
    # The app opens its own connections, because it runs in another event loop.
    get_async_session_manager.cache_clear()
    yield
    get_async_session_manager.cache_clear()


async def _seed() -> None:
    await seed(PASSWORD)
    await get_async_session_manager().close()


@pytest.fixture
def browser(database: None) -> Iterator[TestClient]:
    """A browser that nobody has signed in. The cookie needs HTTPS or localhost."""
    with TestClient(app, base_url="https://testserver") as client:
        yield client
