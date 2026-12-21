"""Sign-in with an identity provider."""

from appkit_auth.oauth.domain import (
    AccountExistsError,
    AccountInactiveError,
    EmailNotConfirmedError,
    InvalidStateError,
    LoginRequest,
    OAuthLogin,
    OAuthLoginError,
    ProviderAnswerError,
    UnsupportedProviderError,
)
from appkit_auth.oauth.services import OAuthLoginService

__all__ = [
    "AccountExistsError",
    "AccountInactiveError",
    "EmailNotConfirmedError",
    "InvalidStateError",
    "LoginRequest",
    "OAuthLogin",
    "OAuthLoginError",
    "OAuthLoginService",
    "ProviderAnswerError",
    "UnsupportedProviderError",
]
