"""Answers "is this session token still good?" for every transport.

The Reflex event filter, the page guard and the FastAPI dependencies all use
``SessionValidator``, so none of them re-implements the expiry rules.
"""

import logging
from datetime import UTC, datetime

from appkit_auth.database.entities import UserSessionEntity
from appkit_auth.sessions.domain import SessionStatus, SessionValidationResult
from appkit_auth.sessions.repositories import session_repo
from appkit_auth.users.domain import User
from appkit_commons.database.session import get_asyncdb_session

logger = logging.getLogger(__name__)


def _as_aware_utc(value: datetime) -> datetime:
    """Attach UTC to a naive datetime (the DB column stores naive UTC)."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _classify(row: UserSessionEntity | None) -> SessionValidationResult:
    """Turn a session row into a validation result."""
    if row is None:
        return SessionValidationResult(SessionStatus.ABSENT)

    if row.is_expired():
        return SessionValidationResult(SessionStatus.EXPIRED)

    if row.user is None:
        logger.warning("Session %s has no user row, denying", row.id)
        return SessionValidationResult(SessionStatus.EXPIRED)

    if not row.user.is_active:
        logger.warning(
            "Session %s belongs to inactive user_id=%s, denying", row.id, row.user_id
        )
        return SessionValidationResult(SessionStatus.EXPIRED)

    return SessionValidationResult(
        SessionStatus.VALID,
        user=User.model_validate(row.user),
        expires_at=_as_aware_utc(row.expires_at),
    )


class SessionValidator:
    """Looks a session id up in the session store and classifies it."""

    async def validate(
        self, session_id: str, user_id: int = 0
    ) -> SessionValidationResult:
        """Validate a session id, optionally scoped to a user.

        Never raises: an unreachable or failing database yields
        ``SessionStatus.ERROR`` so callers can fail closed.

        Args:
            session_id: The auth token identifying the session.
            user_id: Owning user id, when known, to scope the lookup.

        Returns:
            The validation result; ``user`` and ``expires_at`` are only set for
            a VALID session.
        """
        if not session_id or not session_id.strip():
            return SessionValidationResult(SessionStatus.ABSENT)

        try:
            async with get_asyncdb_session() as db:
                if user_id > 0:
                    row = await session_repo.find_by_user_and_session_id(
                        db, user_id, session_id
                    )
                else:
                    row = await session_repo.find_by_session_id(db, session_id)
                # Classified inside the session: ``row.user`` is a lazy-loaded
                # relationship and must be touched while the row is attached.
                return _classify(row)
        except Exception as e:
            logger.warning("Session validation failed for user_id=%s: %s", user_id, e)
            return SessionValidationResult(SessionStatus.ERROR)
