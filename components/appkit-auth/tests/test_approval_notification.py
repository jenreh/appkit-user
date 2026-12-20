"""Tests for the email that tells admins about a user awaiting approval."""

from dataclasses import dataclass, field

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth import wiring
from appkit_auth.background import wait_for_background_work
from appkit_auth.configuration import AuthConfiguration
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import ApprovalNotifier, User, UserCreate
from appkit_auth.wiring import get_approval_notifier, get_user_service

_PENDING = User(user_id=9, name="Neu", email="neu@example.com")
_ADMIN_URL = "https://x/admin/users"


@dataclass
class _Mailer:
    """Records the emails; refuses the addresses in ``undeliverable``."""

    undeliverable: set[str] = field(default_factory=set)
    sent: list[dict[str, str]] = field(default_factory=list)

    async def send_new_user_pending_email(self, **email: str) -> bool:
        self.sent.append(email)
        return email["to_email"] not in self.undeliverable


def _notifier(mailer: _Mailer | None) -> ApprovalNotifier:
    return ApprovalNotifier(sql_unit_of_work, lambda: mailer, _ADMIN_URL)


async def _add_users() -> None:
    service = get_user_service()
    for user in (
        UserCreate(email="a@example.com", name="Ada", is_admin=True),
        UserCreate(email="b@example.com", is_admin=True),
        UserCreate(email="gone@example.com", is_admin=True, is_active=False),
        UserCreate(email="user@example.com"),
    ):
        await service.create(user)


@pytest.mark.usefixtures("auth_database")
async def test_emails_every_active_admin() -> None:
    await _add_users()
    mailer = _Mailer(undeliverable={"b@example.com"})

    assert await _notifier(mailer).notify(_PENDING) == 1

    assert [email["to_email"] for email in mailer.sent] == [
        "a@example.com",
        "b@example.com",
    ]
    assert mailer.sent[0] == {
        "to_email": "a@example.com",
        "admin_name": "Ada",
        "user_name": "Neu",
        "user_email": "neu@example.com",
        "admin_url": _ADMIN_URL,
    }


async def test_without_email_provider_sends_nothing() -> None:
    assert await _notifier(None).notify(_PENDING) == 0


async def test_database_failure_is_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unreachable() -> None:
        raise RuntimeError("db")

    monkeypatch.setattr("appkit_auth.unit_of_work.get_asyncdb_session", unreachable)

    assert await _notifier(_Mailer()).notify(_PENDING) == 0


@pytest.mark.usefixtures("auth_database")
async def test_schedule_runs_in_the_background() -> None:
    await _add_users()
    mailer = _Mailer()

    _notifier(mailer).schedule(_PENDING)
    assert mailer.sent == []
    await wait_for_background_work()

    assert len(mailer.sent) == 2


async def test_link_uses_the_public_base_url(
    auth_database: async_sessionmaker[AsyncSession],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _add_users()
    mailer = _Mailer()
    config = AuthConfiguration(server_url="https://app.example.com", server_port=443)
    monkeypatch.setattr(wiring, "get_auth_config", lambda: config)
    monkeypatch.setattr(wiring, "get_email_service", lambda: mailer)

    await get_approval_notifier().notify(_PENDING)

    assert mailer.sent[0]["admin_url"] == "https://app.example.com/admin/users"
