"""Reset tokens and the outcomes of password use cases."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from appkit_auth.users import User


class PasswordResetType(StrEnum):
    """Type of password reset process."""

    USER_INITIATED = "user_initiated"
    ADMIN_FORCED = "admin_forced"


class ResetTokenStatus(StrEnum):
    """Whether a reset token can be used."""

    VALID = "valid"
    UNKNOWN = "unknown"
    USED = "used"
    EXPIRED = "expired"
    USER_NOT_FOUND = "user_not_found"


@dataclass(frozen=True, slots=True)
class ResetToken:
    """A reset token as it is in the database."""

    token_id: int
    user_id: int
    reset_type: str
    is_used: bool
    expires_at: datetime

    def status(self, now: datetime) -> ResetTokenStatus:
        if self.is_used:
            return ResetTokenStatus.USED
        if now >= self.expires_at:
            return ResetTokenStatus.EXPIRED
        return ResetTokenStatus.VALID


@dataclass(frozen=True, slots=True)
class TokenInspection:
    """What the reset page shows. ``user`` is only set for a valid token."""

    status: ResetTokenStatus
    user: User | None = None


class RequestResetOutcome(StrEnum):
    """Result of asking for a reset.

    ``ACCEPTED`` does not say whether the address exists.
    """

    INVALID_EMAIL = "invalid_email"
    ACCEPTED = "accepted"


class ConfirmResetOutcome(StrEnum):
    """Result of setting a new password with a reset token."""

    INVALID_PASSWORD = "invalid_password"  # noqa: S105 - betterleaks:allow
    INVALID_TOKEN = "invalid_token"  # noqa: S105
    PASSWORD_REUSED = "password_reused"  # noqa: S105
    USER_NOT_FOUND = "user_not_found"
    SUCCESS = "success"


class ChangePasswordOutcome(StrEnum):
    """Result of changing the password of a signed-in user."""

    INVALID_PASSWORD = "invalid_password"  # noqa: S105 - betterleaks:allow
    INCORRECT_CURRENT_PASSWORD = "incorrect_current_password"  # noqa: S105 - betterleaks:allow
    PASSWORD_REUSED = "password_reused"  # noqa: S105
    USER_NOT_FOUND = "user_not_found"
    SUCCESS = "success"
