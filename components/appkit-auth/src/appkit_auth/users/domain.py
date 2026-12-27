"""Users as the rest of the app sees them, and the rules about them."""

import re
from enum import StrEnum
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, field_validator

from appkit_auth.users.password_policy import PasswordRule, broken_rules

EMAIL_REGEX: Final = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


class UserError(Exception):
    """A user can't be read or changed as asked."""


class UserNotFoundError(UserError):
    """There is no user with this id."""

    def __init__(self, user_id: int) -> None:
        super().__init__(f"User {user_id} was not found.")
        self.user_id = user_id


class EmailAlreadyUsedError(UserError):
    """Another user has this email address."""

    def __init__(self) -> None:
        super().__init__("This email address is already in use.")


class UnknownRoleError(UserError):
    """The app does not declare these roles."""

    def __init__(self, roles: list[str]) -> None:
        super().__init__(f"Unknown roles: {', '.join(roles)}.")
        self.roles = roles


class WeakPasswordError(UserError):
    """The password does not meet the password policy."""

    def __init__(self, rules: list[PasswordRule]) -> None:
        super().__init__("The password does not meet the requirements.")
        self.rules = rules


class DefaultUserRoles(StrEnum):
    """Default user roles."""

    USER = "user"
    ADMIN = "admin"
    GUEST = "guest"


class User(BaseModel):
    """User model for managing user data and relationships."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    user_id: int = Field(default=0, validation_alias="id")
    name: str = ""
    email: str = ""
    avatar_url: str = ""

    is_verified: bool = False
    is_admin: bool = False
    is_active: bool = True
    needs_password_reset: bool = False
    passkey_only: bool = False
    """The user signs in with passkeys only."""
    passkey_review: bool = False
    """The password was reset, so the user should check the passkeys."""
    roles: list[str] = []

    @field_validator("name", "avatar_url", mode="before")
    @classmethod
    def coerce_none_to_empty(cls, v: Any) -> Any:
        """Tolerate NULL DB columns: nullable ``name``/``avatar_url`` -> ""."""
        return "" if v is None else v

    @field_validator("roles", mode="before")
    @classmethod
    def extract_roles(cls, v: Any) -> list[str]:
        if not v:
            return []
        return [str(r.name) if hasattr(r, "name") else str(r) for r in v]


class UserCreate(User):
    """Model for creating a new user."""

    password: str = ""


class UserUpdate(BaseModel):
    """Changes to a user. A field that is not given, or None, stays as it is."""

    name: str | None = None
    email: str | None = None
    avatar_url: str | None = None
    is_verified: bool | None = None
    is_admin: bool | None = None
    is_active: bool | None = None
    needs_password_reset: bool | None = None
    roles: list[str] | None = None
    # An empty password keeps the current one, like an empty form field.
    password: str = ""

    def apply_to(self, user: User) -> User:
        """The user after the change, without the password."""
        changes = self.model_dump(exclude_none=True, exclude={"password"})
        return with_defaults(user.model_copy(update=changes))


def get_name_from_email(
    email: str | None, fallback_name: str | None = None
) -> str | None:
    """Extract name from email address if name is empty or None."""
    if fallback_name and fallback_name.strip():
        return fallback_name
    if email and "@" in email:
        return email.split("@")[0]
    return fallback_name


def with_defaults(user: User) -> User:
    """The user with a name and at least the default role."""
    return user.model_copy(
        update={
            "name": get_name_from_email(user.email, user.name) or "",
            "roles": user.roles or [DefaultUserRoles.USER.value],
        }
    )


def loses_rights(before: User, after: User) -> bool:
    """Whether a change takes rights away, so that open sessions have to end.

    The default role is only a placeholder for "no roles" and grants nothing,
    so losing it does not count.
    """
    removed_roles = set(before.roles) - set(after.roles) - {DefaultUserRoles.USER}
    return (
        (before.is_active and not after.is_active)
        or (before.is_admin and not after.is_admin)
        or bool(removed_roles)
    )


def check_password(password: str) -> None:
    """Raise ``WeakPasswordError`` if ``password`` breaks the policy."""
    if rules := broken_rules(password):
        raise WeakPasswordError(rules)


def is_pending_approval(user: User | None) -> bool:
    """Whether a signed-in user still awaits admin approval (unverified)."""
    return user is not None and not user.is_verified
