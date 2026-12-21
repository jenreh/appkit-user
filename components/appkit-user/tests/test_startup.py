"""Tests for upgrading the tables at the start of a Reflex app."""

import asyncio
from collections.abc import Iterator
from unittest.mock import AsyncMock

import pytest
import reflex as rx
from reflex_base.registry import RegistrationContext
from starlette.applications import Starlette

from appkit_auth import startup
from appkit_auth.database.schema import UserSchemaError
from appkit_commons.registry import service_registry
from appkit_user.authentication import install_session_filter
from appkit_user.configuration import AuthenticationConfiguration


@pytest.fixture
def app() -> rx.App:
    # Reflex allows one app per registration context.
    with RegistrationContext.get().fork():
        app = rx.App()
        # Reflex's own tasks need a running server.
        app._lifespan_tasks.clear()
        install_session_filter(app)
    return app


@pytest.fixture
def upgrade(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    mock = AsyncMock(return_value=[])
    monkeypatch.setattr(startup, "init_user_database", mock)
    return mock


@pytest.fixture
def check(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    mock = AsyncMock()
    monkeypatch.setattr(startup, "check_user_database", mock)
    return mock


@pytest.fixture
def auto_migrate_off() -> Iterator[None]:
    config = service_registry().get(AuthenticationConfiguration)
    config.auto_migrate = False
    yield
    config.auto_migrate = True


async def test_app_starts_only_after_the_upgrade(
    app: rx.App, upgrade: AsyncMock, check: AsyncMock
) -> None:
    finished = False

    async def slow_upgrade() -> list[str]:
        nonlocal finished
        await asyncio.sleep(0.05)
        finished = True
        return []

    upgrade.side_effect = slow_upgrade

    async with app._run_lifespan_tasks(Starlette()):
        assert finished
    check.assert_not_awaited()


async def test_failed_upgrade_stops_the_start(app: rx.App, upgrade: AsyncMock) -> None:
    upgrade.side_effect = UserSchemaError("wrong type")
    started = False

    with pytest.raises(UserSchemaError, match="wrong type"):
        async with app._run_lifespan_tasks(Starlette()):
            started = True
    assert not started


@pytest.mark.usefixtures("auto_migrate_off")
async def test_without_auto_migrate_the_schema_is_only_checked(
    app: rx.App, upgrade: AsyncMock, check: AsyncMock
) -> None:
    check.side_effect = UserSchemaError("out of date")

    with pytest.raises(UserSchemaError, match="out of date"):
        async with app._run_lifespan_tasks(Starlette()):
            pass
    upgrade.assert_not_awaited()
