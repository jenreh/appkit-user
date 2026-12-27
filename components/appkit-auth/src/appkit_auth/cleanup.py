"""Session cleanup scheduler."""

import logging
from datetime import UTC, datetime, timedelta

from appkit_auth.configuration import get_auth_config
from appkit_auth.login.repositories import login_throttle_repo
from appkit_auth.passkeys.repositories import SqlPasskeyChallenges
from appkit_auth.sessions.repositories import session_repo
from appkit_commons.database.session import get_asyncdb_session
from appkit_commons.scheduler import (
    IntervalTrigger,
    ScheduledService,
    Trigger,
)

logger = logging.getLogger(__name__)


class SessionCleanupService(ScheduledService):
    """Service to clean up expired user sessions and stale login-throttle rows."""

    job_id = "session_cleanup"
    name = "Clean up expired user sessions"

    def __init__(self, interval_minutes: int = 30) -> None:
        """Initialize the service.

        Args:
            interval_minutes: How often to run the cleanup job (default: 30 min).
        """
        self.interval_minutes = interval_minutes

    @property
    def trigger(self) -> Trigger:
        """Run periodically based on configured interval."""
        return IntervalTrigger(minutes=self.interval_minutes)

    async def execute(self) -> None:
        """Execute the cleanup logic."""
        try:
            logger.info("Running session cleanup job")
            async with get_asyncdb_session() as session:
                await SqlPasskeyChallenges(session).remove_expired(datetime.now(UTC))
                count = await session_repo.delete_expired(session)
                if count > 0:
                    logger.info("Cleaned up %d expired user sessions", count)

                window = timedelta(
                    minutes=get_auth_config().login_rate_limit.window_minutes
                )
                stale = await login_throttle_repo.delete_stale(
                    session, window, datetime.now(UTC)
                )
                if stale > 0:
                    logger.info("Cleaned up %d stale login throttle rows", stale)
        except Exception as e:
            logger.error("Session cleanup failed: %s", e)
