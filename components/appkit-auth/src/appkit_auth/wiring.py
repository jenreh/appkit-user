"""Composition root: builds the services from the registered configuration.

The services keep no state, so they are built on every call and always follow
the current configuration.
"""

from collections.abc import Callable
from datetime import timedelta

from appkit_auth.access import AccessPolicy
from appkit_auth.clients import ClientGrantService, ClientService
from appkit_auth.clock import utc_now
from appkit_auth.configuration import (
    AuthConfiguration,
    JwtConfig,
    LoginRateLimitConfig,
    get_auth_config,
)
from appkit_auth.login import LoginService, LoginThrottle
from appkit_auth.login.approval import APPROVAL_PATH, EmailLoginApproval
from appkit_auth.mail.providers import get_email_service
from appkit_auth.oauth import OAuthLoginService
from appkit_auth.oauth.provider import OAuthProviderClient
from appkit_auth.passkeys import PasskeyError, PasskeyService
from appkit_auth.passkeys.adapters import WebAuthn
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
    "get_client_grant_service",
    "get_client_service",
    "get_email_login_approval",
    "get_jwt_service",
    "get_login_service",
    "get_oauth_login_service",
    "get_passkey_service",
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
        _codec(config, config.jwt),
        utc_now,
        access_lifetime=timedelta(minutes=config.jwt.access_token_minutes),
        refresh_lifetime=timedelta(days=config.jwt.refresh_token_days),
    )


def get_client_service() -> ClientService:
    """Administration of the client apps."""
    return ClientService(sql_unit_of_work, get_access_policy().permissions)


def get_client_grant_service() -> ClientGrantService | None:
    """Gives client apps their tokens. None if JWTs are not configured.

    Raises:
        ValueError: If a configured key is unusable.
    """
    config = get_auth_config()
    if config.jwt is None:
        return None
    return ClientGrantService(
        sql_unit_of_work,
        _codec(config, config.jwt),
        LoginThrottle(config.login_rate_limit, sql_unit_of_work, utc_now),
        get_access_policy().permissions,
        utc_now,
        lifetime=timedelta(minutes=config.jwt.access_token_minutes),
    )


def get_login_service() -> LoginService:
    """Signs users in with their password."""
    return LoginService(
        sql_unit_of_work,
        LoginThrottle(get_auth_config().login_rate_limit, sql_unit_of_work, utc_now),
        _session_issuer(),
        _reset_token_issuer(),
    )


def get_email_login_approval() -> EmailLoginApproval | None:
    config = get_auth_config()
    approval = config.email_login_approval
    if not approval.enabled:
        return None
    return EmailLoginApproval(
        sql_unit_of_work,
        utc_now,
        LoginThrottle(
            LoginRateLimitConfig(max_attempts=3, max_attempts_per_client=20),
            sql_unit_of_work,
            utc_now,
        ),
        get_login_service(),
        _session_issuer(),
        get_email_service,
        f"{config.public_base_url}{APPROVAL_PATH}",
        timeout_minutes=approval.link_timeout_minutes,
        passkeys_enabled=config.passkeys is not None,
    )


def get_passkey_service() -> PasskeyService:
    """Passkey login and management. Refuses calls unless configured."""
    config = get_auth_config()
    if config.passkeys is None:
        raise PasskeyError("disabled")
    return PasskeyService(
        sql_unit_of_work,
        WebAuthn(
            config.passkeys,
            config.passkeys.allowed_origins(config.effective_frontend_url),
        ),
        _session_issuer(),
        _reset_token_issuer(),
        LoginThrottle(config.login_rate_limit, sql_unit_of_work, utc_now),
        utc_now,
        timedelta(seconds=config.passkeys.challenge_lifetime_seconds),
        options_throttle=LoginThrottle(
            _options_limit(config.login_rate_limit), sql_unit_of_work, utc_now
        ),
        find_mailer=get_email_service,
        signal_unknown=config.passkeys.signal_unknown,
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


def _codec(config: AuthConfiguration, jwt: JwtConfig) -> PyJwtCodec:
    return PyJwtCodec(jwt, jwt.issuer or config.own_origin)


def _options_limit(limits: LoginRateLimitConfig) -> LoginRateLimitConfig:
    """Login pages ask for passkeys on load, far more often than anyone fails."""
    return limits.model_copy(
        update={"max_attempts_per_client": limits.max_attempts_per_client * 10}
    )


def _registered_policy() -> AccessPolicy | None:
    registry = service_registry()
    return registry.get(AccessPolicy) if registry.has(AccessPolicy) else None


def _reset_token_issuer() -> ResetTokenIssuer:
    minutes = get_auth_config().password_reset.token_expiry_minutes
    return ResetTokenIssuer(timedelta(minutes=minutes), utc_now)


def _session_issuer() -> SessionIssuer:
    return SessionIssuer(timedelta(minutes=get_auth_config().session_timeout), utc_now)
