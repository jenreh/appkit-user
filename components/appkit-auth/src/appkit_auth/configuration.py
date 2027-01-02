"""Settings of the authentication, read from the `authentication` config section."""

import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import (
    Field,
    FilePath,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings

from appkit_auth.origins import DEFAULT_PORTS, exact_origin, origin_of
from appkit_auth.public_path import default_session_cookie_name, public_url
from appkit_commons.configuration.base import BaseConfig
from appkit_commons.configuration.secret_provider import SECRET, get_secret
from appkit_commons.registry import service_registry


class OAuthProvider(StrEnum):
    GITHUB = "github"
    AZURE = "azure"
    GOOGLE = "google"
    APPLE = "apple"


class OAuthConfig(BaseConfig):
    provider: OAuthProvider
    client_id: str
    # SecretStr so the value is masked in repr()/model_dump() and cannot leak
    # into logs or tracebacks alongside the rest of the config object.
    client_secret: SecretStr
    scopes: list[str] = []
    auth_url: str = ""
    token_url: str = ""
    user_url: str = ""
    redirect_url: str | None = None


class GithubOAuthConfig(OAuthConfig):
    provider: Literal[OAuthProvider.GITHUB] = OAuthProvider.GITHUB
    scopes: list[str] = ["user", "user:email"]
    auth_url: str = "https://github.com/login/oauth/authorize"
    token_url: str = "https://github.com/login/oauth/access_token"  # noqa: S105
    user_url: str = "https://api.github.com/user"
    redirect_url: str | None = None

    user_email_url: str = "https://api.github.com/user/emails"


class AzureOAuthConfig(OAuthConfig):
    provider: Literal[OAuthProvider.AZURE] = OAuthProvider.AZURE
    scopes: list[str] = ["openid", "profile", "email", "User.Read"]
    auth_url: str = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize"
    token_url: str = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"  # noqa: S105
    user_url: str = "https://graph.microsoft.com/v1.0/me"
    redirect_url: str | None = None

    tenant_id: str = "common"  # Default to common tenant
    # If True, treat the Azure app as a public client (PKCE only, no client_secret)
    is_public_client: bool = False


class GoogleOAuthConfig(OAuthConfig):
    provider: Literal[OAuthProvider.GOOGLE] = OAuthProvider.GOOGLE
    scopes: list[str] = ["openid", "profile", "email"]
    auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    token_url: str = "https://oauth2.googleapis.com/token"  # noqa: S105
    user_url: str = "https://www.googleapis.com/oauth2/v3/userinfo"
    redirect_url: str | None = None


class AppleOAuthConfig(OAuthConfig):
    provider: Literal[OAuthProvider.APPLE] = OAuthProvider.APPLE
    scopes: list[str] = ["name", "email"]
    auth_url: str = "https://appleid.apple.com/auth/authorize"
    token_url: str = "https://appleid.apple.com/auth/token"  # noqa: S105
    # Apple serves no userinfo endpoint; identity claims come from the
    # `id_token` in the token response (see OAuthProviderClient._apple_user_info).
    user_url: str = ""
    redirect_url: str | None = None


type AnyOAuthSetting = Annotated[
    GithubOAuthConfig | AzureOAuthConfig | GoogleOAuthConfig | AppleOAuthConfig,
    Field(discriminator="provider"),
]


class EmailProvider(StrEnum):
    RESEND = "resend"
    AZURE = "azure"
    SMTP = "smtp"
    MOCK = "mock"


class EmailProviderConfig(BaseConfig):
    """Base configuration for email providers."""

    provider: EmailProvider
    from_email: str
    from_name: str = "AppKit"


class ResendEmailConfig(EmailProviderConfig):
    """Configuration for Resend email provider."""

    provider: Literal[EmailProvider.RESEND] = EmailProvider.RESEND
    api_key: SecretStr


class AzureEmailConfig(EmailProviderConfig):
    """Configuration for Azure Communication Services email provider."""

    provider: Literal[EmailProvider.AZURE] = EmailProvider.AZURE
    connection_string: SecretStr


class SmtpEmailConfig(EmailProviderConfig):
    """Configuration for an authenticated SMTP server using STARTTLS."""

    provider: Literal[EmailProvider.SMTP] = EmailProvider.SMTP
    host: str = Field(min_length=1)
    port: int = Field(default=587, ge=1, le=65535)
    username: SecretStr
    password: SecretStr
    inline_favicon: FilePath | None = None


class MockEmailConfig(EmailProviderConfig):
    """Configuration for Mock email provider (development/testing)."""

    provider: Literal[EmailProvider.MOCK] = EmailProvider.MOCK
    from_email: str = "noreply@localhost"


type AnyEmailProviderConfig = Annotated[
    ResendEmailConfig | AzureEmailConfig | SmtpEmailConfig | MockEmailConfig,
    Field(discriminator="provider"),
]


class PasswordResetConfig(BaseConfig):
    """Configuration for password reset feature."""

    token_expiry_minutes: int = 30
    max_requests_per_hour: int = 3
    templates_dir: Path | None = None
    # Page of the frontend that takes the token from the link in the email.
    confirm_route: str = "/password-reset/confirm"


class EmailLoginApprovalConfig(BaseConfig):
    """Email approval before sign-in using an email address."""

    enabled: bool = False
    link_timeout_minutes: int = Field(default=5, ge=1, le=60)


class LoginRateLimitConfig(BaseConfig):
    """Throttle for failed password logins.

    A key (the email, or the client address) that reaches its limit of failed
    attempts within ``window_minutes`` is locked for ``lockout_minutes``. The
    client limit is higher because users of one office share an address.
    """

    enabled: bool = True
    max_attempts: int = Field(default=5, ge=1)
    max_attempts_per_client: int = Field(default=20, ge=1)
    window_minutes: int = Field(default=15, ge=1)
    lockout_minutes: int = Field(default=15, ge=1)


class JwtConfig(BaseConfig):
    """Settings for JWT access tokens.

    The keys are checked when they are used first, not here: pydantic would
    repeat an unusable key in its error message.
    """

    # HS256 signs with a shared secret of at least 32 bytes, ES256 with a
    # private P-256 key in PEM format. With ES256, other services can verify
    # the tokens with the public key.
    algorithm: Literal["HS256", "ES256"] = "HS256"
    signing_key: SecretStr
    # Name of the signing key. Change it together with the key.
    key_id: str = Field(default="1", min_length=1)
    # Older keys by their key_id, until their last tokens have expired. For
    # ES256 the public keys.
    verification_keys: dict[str, SecretStr] = {}
    # Who issues the tokens. By default the origin of the app.
    issuer: str = ""
    # The API for which the tokens are meant.
    audience: str = Field(min_length=1)
    # A revoked access token works until it expires, so keep this short.
    access_token_minutes: int = Field(default=5, ge=1)
    refresh_token_days: int = Field(default=14, ge=1)
    leeway_seconds: int = Field(default=10, ge=0)

    @field_validator("verification_keys", mode="before")
    @classmethod
    def _read_secrets(cls, keys: Any) -> Any:
        """Look ``secret:`` values up. appkit-commons does so on the top level only.

        Without this, the name of the secret would become the key.
        """
        if not isinstance(keys, dict):
            return keys
        return {
            key_id: get_secret(key[len(SECRET) :])
            if isinstance(key, str) and key.lower().startswith(SECRET)
            else key
            for key_id, key in keys.items()
        }

    @field_validator("verification_keys")
    @classmethod
    def _check_key_ids(
        cls, keys: dict[str, SecretStr], info: ValidationInfo
    ) -> dict[str, SecretStr]:
        if info.data.get("key_id") in keys:
            raise ValueError(f"{info.data['key_id']!r} is the id of the signing key")
        return keys


class PasskeyConfig(BaseConfig):
    """Opt-in WebAuthn settings. RP IDs are hostnames, origins include a scheme."""

    rp_id: str
    rp_name: str = Field(min_length=1, max_length=100)
    origins: list[str] = []
    challenge_lifetime_seconds: int = Field(default=300, ge=30, le=600)
    signal_unknown: bool = True
    """Let the browser remove a passkey that a login doesn't know.

    Turn off if another app with its own database uses the same ``rp_id``.
    """

    @field_validator("rp_id")
    @classmethod
    def _rp_id(cls, value: str) -> str:
        value = value.lower()
        if len(value) > 253 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
            for part in value.split(".")
        ):
            raise ValueError("Passkey rp_id must be a hostname without a port or path")
        return value

    def allowed_origins(self, frontend_url: str) -> list[str]:
        origins = self.origins or [origin_of(frontend_url)]
        for origin in origins:
            exact_origin(origin)
            parts = urlsplit(origin)
            host = parts.hostname or ""
            if parts.scheme != "https" and not (
                parts.scheme == "http" and host == "localhost"
            ):
                raise ValueError("Passkeys need HTTPS, or HTTP on localhost")
            if host != self.rp_id and not host.endswith(f".{self.rp_id}"):
                raise ValueError("Passkey origins must belong to rp_id")
        return origins


class AuthConfiguration(BaseSettings):
    """Settings of the authentication backend.

    Register one instance in the service registry, or one of a subclass.
    """

    session_timeout: int = 25  # minutes
    server_url: str
    server_port: int

    # Address of the frontend, if it is not served by this app. Links in emails
    # and the end of an OAuth login lead there.
    frontend_url: str | None = None
    # Other origins whose pages may call this API with the session cookie, e.g.
    # "https://app.example.com". A subdomain is an origin of its own.
    trusted_origins: list[str] = []

    # Apps on one origin need distinct cookie names. "" derives the name from
    # the app path prefix: "knai_session" under /knai, "reflex_session" at the
    # site root.
    session_cookie_name: str = ""
    # Secure by default: the cookie carries the session token, so it must not
    # be transmittable (or settable) over plaintext HTTP. Browsers exempt
    # localhost, so local HTTP dev still works; set False only for a non-TLS
    # deployment reached by hostname.
    session_cookie_secure: bool = True

    # Create and upgrade the database tables when the app starts. When off,
    # the app refuses to start on an outdated schema.
    auto_migrate: bool = True

    oauth_providers: list[AnyOAuthSetting] = []

    # Users created by a first OAuth login start unverified and get no access
    # until an admin approves them.
    require_admin_approval: bool = True
    # Linked from the "new user pending approval" email sent to admins.
    user_admin_route: str = "/admin/users"

    # Module of the app that registers the AccessPolicy, e.g. "my_app.roles".
    # Only the command line reads it, because it does not load the app.
    roles_module: str | None = None

    # Email provider configuration
    email_provider: AnyEmailProviderConfig | None = None

    # Password reset configuration
    password_reset: PasswordResetConfig = PasswordResetConfig()
    email_login_approval: EmailLoginApprovalConfig = EmailLoginApprovalConfig()

    # Throttle for failed password logins
    login_rate_limit: LoginRateLimitConfig = LoginRateLimitConfig()

    # JWT access tokens. Without these settings every JWT is refused.
    jwt: JwtConfig | None = None

    passkeys: PasskeyConfig | None = None

    @model_validator(mode="after")
    def _check_passkeys(self) -> AuthConfiguration:
        if self.passkeys is not None:
            # Without the path prefix: an origin has no path, and Reflex apps load
            # their settings before the prefix is known.
            self.passkeys.allowed_origins(self.frontend_url or self.public_origin)
        return self

    @field_validator("trusted_origins")
    @classmethod
    def _check_trusted_origins(cls, origins: list[str]) -> list[str]:
        return [exact_origin(origin) for origin in origins]

    @field_validator("frontend_url")
    @classmethod
    def _check_frontend_url(cls, url: str | None) -> str | None:
        if url is None:
            return None
        origin_of(url)
        return url.rstrip("/")

    @property
    def public_origin(self) -> str:
        """server_url with server_port, without a port that is 0 or the default.

        A port already in server_url wins over server_port.
        """
        url = self.server_url.rstrip("/")
        parts = urlsplit(url)
        port = self.server_port
        if not port or parts.port or DEFAULT_PORTS.get(parts.scheme) == port:
            return url
        return urlunsplit(parts._replace(netloc=f"{parts.netloc}:{port}"))

    @property
    def effective_session_cookie_name(self) -> str:
        """session_cookie_name, or the one derived from the app path prefix."""
        return self.session_cookie_name or default_session_cookie_name()

    @property
    def public_base_url(self) -> str:
        """public_origin plus the app path prefix, e.g. ``https://x/knai``.

        Not added twice when server_url already ends with the prefix.
        """
        return public_url(self.public_origin)

    @property
    def own_origin(self) -> str:
        """public_origin as a browser names it, so without a path."""
        return origin_of(self.public_origin)

    @property
    def effective_frontend_url(self) -> str:
        """frontend_url, or the address of this app."""
        return self.frontend_url or self.public_base_url


def get_auth_config() -> AuthConfiguration:
    """The registered authentication settings.

    The registry only finds the exact class. Apps may register a subclass, as
    Reflex apps do with the one of appkit-user, so subclasses count too.

    Raises:
        LookupError: If no settings are registered.
    """
    registry = service_registry()
    for registered in registry.list_registered():
        if issubclass(registered, AuthConfiguration):
            return registry.get(registered)
    raise LookupError(
        "No AuthConfiguration is registered. Configure the service registry first."
    )
