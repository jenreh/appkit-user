"""Composition root: builds the services from the registered configuration.

The services keep no state, so they are built on every call and always follow
the current configuration.
"""

from collections.abc import Callable
from datetime import timedelta

from appkit_auth.access import AccessPolicy
from appkit_auth.clock import utc_now
from appkit_auth.configuration import get_auth_config
from appkit_auth.login import LoginService, LoginThrottle
from appkit_auth.mail.providers import get_email_service
from appkit_auth.oauth import OAuthLoginService
from appkit_auth.oauth.provider import OAuthProviderClient
from appkit_auth.passwords import PasswordResetService, ResetTokenIssuer
from appkit_auth.sessions import SessionIssuer, SessionService, SessionValidator
from appkit_auth.tokens import JwtService
from appkit_auth.tokens.adapters import PyJwtCodec
from appkit_auth.unit_of_work import sql_session_reader, sql_unit_of_work
from appkit_auth.users import ApprovalNotifier, UserService
from appkit_commons.registry import service_registry

__all__ = [
    "get_access_policy",
    "get_approval_notifier",
    "get_jwt_service",
    "get_login_service",
    "get_oauth_login_service",
    "get_password_reset_service",
    "get_session_service",
    "get_session_validator",
    "get_user_service",
]


def get_user_service() -> UserService:
    """Administration of users. With an access policy, only its roles exist."""
    policy = _registered_policy()
    return UserService(sql_unit_of_work, policy.role_names if policy else None)


def get_access_policy() -> AccessPolicy:
    """The roles of the app. Without a registered policy there are none."""
    return _registered_policy() or AccessPolicy([])


def get_approval_notifier() -> ApprovalNotifier:
    """Tells the administrators about users who await approval."""
    config = get_auth_config()
    return ApprovalNotifier(
        sql_unit_of_work,
        get_email_service,
        f"{config.effective_frontend_url}{config.user_admin_route}",
    )


def get_session_service() -> SessionService:
    """Creates, prolongs and ends sessions."""
    return SessionService(sql_unit_of_work, _session_issuer(), utc_now)


def get_session_validator() -> SessionValidator:
    """Checks sessions. It needs no configuration, so it can be kept."""
    return SessionValidator(sql_session_reader, utc_now)


def get_jwt_service() -> JwtService | None:
    """Issues and checks JWTs. None if they are not configured.

    Raises:
        ValueError: If a configured key is unusable.
    """
    config = get_auth_config()
    if config.jwt is None:
        return None
    return JwtService(
        sql_unit_of_work,
        PyJwtCodec(config.jwt, config.jwt.issuer or config.own_origin),
        utc_now,
        access_lifetime=timedelta(minutes=config.jwt.access_token_minutes),
        refresh_lifetime=timedelta(days=config.jwt.refresh_token_days),
    )


def get_login_service() -> LoginService:
    """Signs users in with their password."""
    return LoginService(
        sql_unit_of_work,
        LoginThrottle(get_auth_config().login_rate_limit, sql_unit_of_work, utc_now),
        _session_issuer(),
        _reset_token_issuer(),
    )


def get_oauth_login_service(
    callback_url: Callable[[str], str] | None = None,
) -> OAuthLoginService:
    """Signs users in with an identity provider.

    Args:
        callback_url: Gives the address for the answer of a provider. By default
            it is the page that appkit-user serves.
    """
    config = get_auth_config()
    return OAuthLoginService(
        sql_unit_of_work,
        OAuthProviderClient(config, callback_url),
        _session_issuer(),
        utc_now,
        notifier=get_approval_notifier(),
        require_approval=config.require_admin_approval,
        state_lifetime=timedelta(minutes=config.session_timeout),
    )


def get_password_reset_service() -> PasswordResetService:
    """Resets and changes passwords."""
    config = get_auth_config()
    return PasswordResetService(
        sql_unit_of_work,
        _reset_token_issuer(),
        utc_now,
        config=config.password_reset,
        reset_url=f"{config.effective_frontend_url}{config.password_reset.confirm_route}",
        find_mailer=get_email_service,
    )


def _registered_policy() -> AccessPolicy | None:
    registry = service_registry()
    return registry.get(AccessPolicy) if registry.has(AccessPolicy) else None


def _reset_token_issuer() -> ResetTokenIssuer:
    minutes = get_auth_config().password_reset.token_expiry_minutes
    return ResetTokenIssuer(timedelta(minutes=minutes), utc_now)


def _session_issuer() -> SessionIssuer:
    return SessionIssuer(timedelta(minutes=get_auth_config().session_timeout), utc_now)
