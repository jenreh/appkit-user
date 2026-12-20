"""Tests for the links that the composition root builds."""

import pytest
from _fakes import FakeMailer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth import wiring
from appkit_auth.background import wait_for_background_work
from appkit_auth.configuration import AuthConfiguration, PasswordResetConfig
from appkit_auth.users import User, UserCreate
from appkit_auth.wiring import (
    get_approval_notifier,
    get_password_reset_service,
    get_user_service,
)
from appkit_commons.registry import ServiceRegistry

type Database = async_sessionmaker[AsyncSession]


@pytest.fixture
def mailer(monkeypatch: pytest.MonkeyPatch) -> FakeMailer:
    fake = FakeMailer()
    monkeypatch.setattr(wiring, "get_email_service", lambda: fake)
    return fake


@pytest.fixture
def spa(clean_service_registry: ServiceRegistry) -> None:
    """The API and its frontend have different addresses."""
    clean_service_registry.register(
        AuthConfiguration(
            server_url="https://api.x.de",
            server_port=443,
            frontend_url="https://app.x.de",
            password_reset=PasswordResetConfig(confirm_route="/new-password"),
        )
    )


@pytest.mark.usefixtures("spa")
async def test_reset_link_leads_to_the_frontend(
    auth_database: Database,  # noqa: ARG001
    mailer: FakeMailer,
) -> None:
    await get_user_service().create(UserCreate(email="ada@x.de", is_verified=True))

    await get_password_reset_service().request_reset("ada@x.de")
    await wait_for_background_work()

    (email,) = mailer.sent
    assert email["reset_link"].startswith("https://app.x.de/new-password?token=")


@pytest.mark.usefixtures("spa")
async def test_approval_link_leads_to_the_frontend(
    auth_database: Database,  # noqa: ARG001
    mailer: FakeMailer,
) -> None:
    await get_user_service().create(UserCreate(email="admin@x.de", is_admin=True))

    get_approval_notifier().schedule(User(email="new@x.de"))
    await wait_for_background_work()

    (email,) = mailer.sent
    assert "https://app.x.de/admin/users" in email.values()
