"""Tells the administrators when a new user awaits approval."""

import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from appkit_auth.background import run_in_background
from appkit_auth.users.domain import User

logger = logging.getLogger(__name__)


class ApprovalMailer(Protocol):
    """Sends the notification."""

    async def send_new_user_pending_email(
        self,
        to_email: str,
        admin_name: str,
        user_name: str,
        user_email: str,
        admin_url: str,
    ) -> bool: ...


class AdminStore(Protocol):
    """Knows the administrators."""

    async def find_active_admins(self) -> list[User]: ...


class AdminUnitOfWork(Protocol):
    """One transaction."""

    @property
    def users(self) -> AdminStore: ...


class ApprovalNotifier:
    """Emails every active administrator about a user who awaits approval."""

    def __init__(
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[AdminUnitOfWork]],
        find_mailer: Callable[[], ApprovalMailer | None],
        admin_url: str,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._find_mailer = find_mailer
        self._admin_url = admin_url

    def schedule(self, user: User) -> None:
        """Notify in the background, so that the login does not wait for it."""
        run_in_background(self.notify(user))

    async def notify(self, user: User) -> int:
        """Send the emails and return how many administrators got one.

        Never raises: a missing email provider or a failing send must not
        affect the login that caused the notification.
        """
        mailer = self._find_mailer()
        if mailer is None:
            logger.debug("No email provider, skipping pending-approval notification")
            return 0

        try:
            async with self._unit_of_work() as work:
                admins = await work.users.find_active_admins()
            sent = [await self._send(mailer, admin, user) for admin in admins]
        except Exception as e:
            logger.warning("Could not notify the admins of a pending user: %s", e)
            return 0

        logger.info(
            "Pending-approval notification for user_id=%s sent to %d admin(s)",
            user.user_id,
            sum(sent),
        )
        return sum(sent)

    async def _send(self, mailer: ApprovalMailer, admin: User, user: User) -> bool:
        if not admin.email:
            return False
        return await mailer.send_new_user_pending_email(
            to_email=admin.email,
            admin_name=admin.name or admin.email,
            user_name=user.name,
            user_email=user.email,
            admin_url=self._admin_url,
        )
