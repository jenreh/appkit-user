"""Composition root: builds the services from the registered configuration.

The services keep no state, so they are built on every call and always follow
the current configuration.
"""

from appkit_auth.configuration import get_auth_config
from appkit_auth.mail.providers import get_email_service
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users.approval import ApprovalNotifier
from appkit_auth.users.services import UserService

__all__ = ["get_approval_notifier", "get_user_service"]


def get_user_service() -> UserService:
    """Administration of users."""
    return UserService(sql_unit_of_work)


def get_approval_notifier() -> ApprovalNotifier:
    """Tells the administrators about users who await approval."""
    config = get_auth_config()
    return ApprovalNotifier(
        sql_unit_of_work,
        get_email_service,
        f"{config.public_base_url}{config.user_admin_route}",
    )
