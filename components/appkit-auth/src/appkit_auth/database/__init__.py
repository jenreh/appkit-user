"""The tables of the authentication, and the routines that create them."""

from appkit_auth.database.entities import (
    LoginThrottleEntity,
    OAuthAccountEntity,
    OAuthStateEntity,
    PasswordHistoryEntity,
    PasswordResetRequestEntity,
    PasswordResetTokenEntity,
    UserEntity,
    UserSessionEntity,
)
from appkit_auth.database.schema import (
    UserSchemaError,
    check_user_database,
    create_user_tables,
    drop_user_tables,
    init_user_database,
    is_app_name,
    is_app_object,
)

__all__ = [
    "LoginThrottleEntity",
    "OAuthAccountEntity",
    "OAuthStateEntity",
    "PasswordHistoryEntity",
    "PasswordResetRequestEntity",
    "PasswordResetTokenEntity",
    "UserEntity",
    "UserSchemaError",
    "UserSessionEntity",
    "check_user_database",
    "create_user_tables",
    "drop_user_tables",
    "init_user_database",
    "is_app_name",
    "is_app_object",
]
