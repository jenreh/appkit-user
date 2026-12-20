"""Users and their approval."""

from appkit_auth.users.approval import ApprovalNotifier
from appkit_auth.users.domain import (
    DefaultUserRoles,
    EmailAlreadyUsedError,
    UnknownRoleError,
    User,
    UserCreate,
    UserError,
    UserNotFoundError,
    UserUpdate,
    get_name_from_email,
    is_pending_approval,
)
from appkit_auth.users.services import UserService

__all__ = [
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
    "get_name_from_email",
    "is_pending_approval",
]
