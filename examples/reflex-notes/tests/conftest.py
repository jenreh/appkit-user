"""Runs the handlers on a new SQLite file with the dummy data."""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

# The settings are read when the app is imported, so the key has to exist before.
os.environ["APP_DB_ENCRYPTION_KEY"] = Fernet.generate_key().decode()

import notes_app.configuration  # noqa: F401  like rxconfig.py
from appkit_commons.database.configuration import DatabaseConfig
from appkit_commons.database.session import get_async_session_manager
from appkit_commons.registry import service_registry
from notes_app.seed import seed

PASSWORD = "Only-for-tests-1"  # noqa: S105  betterleaks:allow


@pytest.fixture
def demo_password() -> str:
    return PASSWORD


@pytest.fixture
async def database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[None]:
    config = service_registry().get(DatabaseConfig)
    url = f"sqlite+aiosqlite:///{tmp_path / 'notes.db'}"
    monkeypatch.setattr(config, "url_override", url)
    get_async_session_manager.cache_clear()
    await seed(PASSWORD)
    yield
    await get_async_session_manager().close()
    get_async_session_manager.cache_clear()
