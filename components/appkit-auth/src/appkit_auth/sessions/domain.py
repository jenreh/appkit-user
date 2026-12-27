"""Login sessions and the rules for accepting them."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from appkit_auth.users import User

# Refresh tokens share the table of the sessions. The prefix tells them apart.
REFRESH_TOKEN_PREFIX: Final = "rt."  # noqa: S105


def is_refresh_token(token: str) -> bool:
    """Whether the token can only be exchanged and is no session token."""
    return token.startswith(REFRESH_TOKEN_PREFIX)


class SessionStatus(StrEnum):
    """Outcome of a session validation."""

    VALID = "valid"
    EXPIRED = "expired"
    ABSENT = "absent"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class SessionValidationResult:
    """Result of validating a session id against the session store."""

    status: SessionStatus
    user: User | None = None
    expires_at: datetime | None = None

    @property
    def is_valid(self) -> bool:
        """Whether the session may be used to serve the request."""
        return self.status is SessionStatus.VALID


@dataclass(frozen=True, slots=True)
class StoredSession:
    """A session as it is in the database. ``user`` is None for a deleted user."""

    session_id: int
    user: User | None
    expires_at: datetime
    created_at: datetime | None = None
    """When the user signed in. Prolonging the session does not change it."""

    def signed_in_within(self, age: timedelta, now: datetime) -> bool:
        return self.created_at is not None and now - self.created_at <= age

    def check(self, now: datetime) -> SessionValidationResult:
        """Accept the session only before its expiry and for an active user."""
        if now >= self.expires_at or self.user is None or not self.user.is_active:
            return SessionValidationResult(SessionStatus.EXPIRED)
        return SessionValidationResult(
            SessionStatus.VALID, user=self.user, expires_at=self.expires_at
        )


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """A new session. This is the only time when its token is known."""

    session_id: int
    token: str = field(repr=False)
    expires_at: datetime
    user: User
