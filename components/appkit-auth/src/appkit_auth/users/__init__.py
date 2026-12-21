"""Users and their approval."""

from appkit_auth.users.approval import ApprovalNotifier
from appkit_auth.users.domain import (
    EMAIL_REGEX,
    DefaultUserRoles,
    EmailAlreadyUsedError,
    UnknownRoleError,
    User,
    UserCreate,
    UserError,
    UserNotFoundError,
    UserUpdate,
    WeakPasswordError,
    get_name_from_email,
    is_pending_approval,
)
from appkit_auth.users.services import UserService

__all__ = [
    "EMAIL_REGEX",
    "ApprovalNotifier",
    "DefaultUserRoles",
    "EmailAlreadyUsedError",
    "UnknownRoleError",
    "User",
    "UserCreate",
    "UserError",
    "UserNotFoundError",
    "UserService",
    "UserUpdate",
    "WeakPasswordError",
    "get_name_from_email",
    "is_pending_approval",
]
