"""Outcome of checking a session."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from appkit_auth.users.domain import User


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
