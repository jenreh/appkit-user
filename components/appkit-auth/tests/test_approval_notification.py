"""Tests for the email that tells admins about a user awaiting approval."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from appkit_auth.configuration import AuthConfiguration
from appkit_auth.users import User
from appkit_auth.users import approval as approval_notification

_NOTIFY = "appkit_auth.users.approval"


def _admin(email: str | None, name: str | None = "Admin") -> MagicMock:
    admin = MagicMock()
    admin.email = email
    admin.name = name
    return admin


class TestNotifyAdmins:
    _PENDING = User(user_id=9, name="Neu", email="neu@example.com")

    @pytest.mark.asyncio
    async def test_without_email_provider_sends_nothing(self) -> None:
        with patch(f"{_NOTIFY}.get_email_service", return_value=None):
            sent = await approval_notification.notify_admins_of_pending_user(
                self._PENDING
            )

        assert sent == 0

    @pytest.mark.asyncio
    async def test_emails_every_admin_with_an_address(self) -> None:
        service = MagicMock()
        service.send_new_user_pending_email = AsyncMock(side_effect=[True, False])
        admins = [_admin("a@example.com"), _admin(None), _admin("b@example.com", None)]

        with (
            patch(f"{_NOTIFY}.get_email_service", return_value=service),
            patch(f"{_NOTIFY}.get_asyncdb_session") as mock_session,
            patch(f"{_NOTIFY}.user_repo") as mock_repo,
            patch(f"{_NOTIFY}._admin_url", return_value="http://x/admin/users"),
        ):
            mock_session.return_value.__aenter__ = AsyncMock(return_value=AsyncMock())
            mock_session.return_value.__aexit__ = AsyncMock(return_value=False)
            mock_repo.find_active_admins = AsyncMock(return_value=admins)

            sent = await approval_notification.notify_admins_of_pending_user(
                self._PENDING
            )

        assert sent == 1
        calls = service.send_new_user_pending_email.await_args_list
        assert [c.kwargs["to_email"] for c in calls] == [
            "a@example.com",
            "b@example.com",
        ]
        # An admin without a name is greeted by address.
        assert calls[1].kwargs["admin_name"] == "b@example.com"
        assert calls[0].kwargs["user_email"] == "neu@example.com"
        assert calls[0].kwargs["admin_url"] == "http://x/admin/users"

    @pytest.mark.asyncio
    async def test_database_failure_is_swallowed(self) -> None:
        with (
            patch(f"{_NOTIFY}.get_email_service", return_value=MagicMock()),
            patch(f"{_NOTIFY}.get_asyncdb_session", side_effect=RuntimeError("db")),
        ):
            sent = await approval_notification.notify_admins_of_pending_user(
                self._PENDING
            )

        assert sent == 0

    def test_admin_url_uses_public_base_url(self) -> None:
        config = AuthConfiguration(
            server_url="https://app.example.com", server_port=443
        )
        with patch(f"{_NOTIFY}.get_auth_config", return_value=config):
            assert (
                approval_notification._admin_url()
                == "https://app.example.com/admin/users"
            )

    @pytest.mark.asyncio
    async def test_schedule_runs_in_background_and_is_released(self) -> None:
        notify = AsyncMock(return_value=1)
        with patch(f"{_NOTIFY}.notify_admins_of_pending_user", notify):
            approval_notification.schedule_pending_user_notification(self._PENDING)
            assert len(approval_notification._BACKGROUND_TASKS) == 1
            await asyncio.gather(*approval_notification._BACKGROUND_TASKS)
            await asyncio.sleep(0)

        notify.assert_awaited_once_with(self._PENDING)
        assert not approval_notification._BACKGROUND_TASKS
