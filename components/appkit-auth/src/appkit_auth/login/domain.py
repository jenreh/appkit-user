"""Result of a password login."""

from dataclasses import dataclass, field
from enum import StrEnum

from appkit_auth.sessions import IssuedSession
from appkit_auth.users import User


class LoginOutcome(StrEnum):
    """How a password login ended."""

    SUCCESS = "success"
    LOCKED = "locked"
    INVALID_CREDENTIALS = "invalid_credentials"
    INACTIVE = "inactive"
    NOT_VERIFIED = "not_verified"
    PASSWORD_RESET_REQUIRED = "password_reset_required"  # noqa: S105


@dataclass(frozen=True, slots=True)
class LoginResult:
    """Outcome of a login and what belongs to it.

    ``user`` is set after ``SUCCESS`` and ``PASSWORD_RESET_REQUIRED``,
    ``retry_after`` (seconds) for ``LOCKED``, ``reset_token`` for
    ``PASSWORD_RESET_REQUIRED``.
    """

    outcome: LoginOutcome
    user: User | None = None
    session: IssuedSession | None = None
    retry_after: int = 0
    reset_token: str = field(default="", repr=False)
