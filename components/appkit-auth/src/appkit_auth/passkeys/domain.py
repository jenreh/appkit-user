"""Framework-independent passkey records and errors."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "PasskeyAccount",
    "PasskeyError",
    "PasskeyInfo",
    "PasskeyOptions",
    "PendingPasskey",
    "StoredPasskey",
    "has_backup",
    "password_removal_blocker",
]


class PasskeyError(ValueError):
    """A fixed error code, safe to translate at the framework boundary."""

    def __init__(self, code: str = "invalid_credential", retry_after: int = 0) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class PasskeyInfo(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)
    id: int
    name: str
    created: datetime
    last_used_at: datetime | None = None
    backed_up: bool = False
    """Synced by the passkey provider, so it survives the loss of a device."""


class PasskeyAccount(BaseModel):
    """What a user sees about the own ways to sign in."""

    model_config = ConfigDict(frozen=True)
    passkeys: list[PasskeyInfo]
    passkey_only: bool
    review: bool


class StoredPasskey(PasskeyInfo):
    user_id: int
    credential_id: bytes = Field(repr=False)
    public_key: bytes = Field(repr=False)
    sign_count: int
    version: int = 0
    transports: list[str] = []
    device_type: str
    algorithm: int | None = None


class PasskeyOptions(BaseModel):
    model_config = ConfigDict(frozen=True)
    request_id: str
    options: dict[str, Any] = Field(repr=False)


class PendingPasskey(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)
    request_id: str
    challenge: bytes = Field(repr=False)
    operation: str
    browser: str = Field(repr=False)
    session: str = Field(repr=False)
    user_id: int | None
    expires_at: datetime


def has_backup(keys: Sequence[PasskeyInfo]) -> bool:
    """Whether losing one device leaves a way to sign in."""
    return len(keys) > 1 or any(key.backed_up for key in keys)


def password_removal_blocker(keys: Sequence[PasskeyInfo]) -> str | None:
    """Why the password has to stay, as an error code. None if it can go."""
    if not any(key.last_used_at for key in keys):
        return "untested"
    return None if has_backup(keys) else "backup_required"
