"""Accounts at identity providers and the rules for trusting them."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, ClassVar, Self

from appkit_auth.sessions import IssuedSession
from appkit_auth.users import DefaultUserRoles, User, get_name_from_email


class OAuthLoginError(Exception):
    """The login was refused. The message may be shown to the user."""

    code: ClassVar[str] = "login_failed"
    message: ClassVar[str] = "The login failed."

    def __init__(self) -> None:
        super().__init__(self.message)


class UnsupportedProviderError(OAuthLoginError):
    """The provider is unknown or not configured."""

    code = "unsupported_provider"
    message = "This identity provider is not supported."


class InvalidStateError(OAuthLoginError):
    """The answer does not belong to a login that this browser has started."""

    code = "invalid_state"
    message = "Invalid or expired state"


class ProviderAnswerError(OAuthLoginError):
    """The provider sent something that can't be used."""

    code = "provider_error"
    message = "The identity provider sent an unusable answer. Please try again."


class EmailNotConfirmedError(OAuthLoginError):
    """The provider gave no address, or one that it has not confirmed."""

    code = "email_not_confirmed"
    message = (
        "Your email address has not been confirmed with the identity "
        "provider. Please verify it there and try again."
    )


class AccountExistsError(OAuthLoginError):
    """The address belongs to a user whom the provider can't speak for."""

    code = "account_exists"
    message = (
        "An account with this email address already exists, but "
        "the identity provider did not confirm that you own the "
        "address. Please sign in with your existing login method."
    )


class AccountInactiveError(OAuthLoginError):
    """The user was deactivated."""

    code = "account_inactive"
    message = "Your account has been deactivated. Please contact an administrator."


@dataclass(frozen=True, slots=True)
class ProviderProfile:
    """Who the user is according to the provider.

    ``email_verified`` allows to sign up with the address. ``email_linkable``
    also allows to match it with an existing user. Without it the address is
    text that the user of the provider may have made up.
    """

    account_id: str
    email: str
    email_verified: bool
    email_linkable: bool
    name: str
    avatar_url: str | None  # None if the provider does not say

    @classmethod
    def from_user_info(cls, info: dict[str, Any]) -> Self:
        account_id = str(info.get("id") or info.get("sub") or "")
        if not account_id:
            raise ProviderAnswerError
        email = info.get("email") or ""
        verified = bool(email and info.get("email_verified"))
        return cls(
            account_id=account_id,
            email=email,
            email_verified=verified,
            email_linkable=verified and bool(info.get("email_linkable")),
            name=info.get("name") or "",
            avatar_url=info.get("avatar_url"),
        )

    def new_user(self, *, require_approval: bool) -> User:
        """A user for this account. Without approval it gets no role."""
        return User(
            email=self.email,
            name=get_name_from_email(self.email, self.name) or "",
            avatar_url=self.avatar_url or "",
            is_verified=not require_approval,
            roles=[] if require_approval else [DefaultUserRoles.USER.value],
        )

    def refresh(self, user: User) -> User:
        """The user with the current name, picture and address.

        It never approves the user, so pending users can't approve themselves.
        """
        changes: dict[str, Any] = {
            "name": get_name_from_email(self.email, self.name) or user.name
        }
        if self.avatar_url is not None:
            changes["avatar_url"] = self.avatar_url
        if self.email_linkable:
            changes["email"] = self.email
        return user.model_copy(update=changes)


@dataclass(frozen=True, slots=True)
class ProviderTokens:
    """Tokens for the API of the provider."""

    access_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    token_type: str
    scope: str | None
    expires_at: datetime | None
    # False if the provider did not mention an expiry. Then the old one stays.
    has_expiry: bool

    @classmethod
    def from_response(cls, token: dict[str, Any], now: datetime) -> Self:
        scope = token.get("scope")
        seconds = token.get("expires_in")
        return cls(
            access_token=token.get("access_token") or "",
            refresh_token=token.get("refresh_token"),
            token_type=token.get("token_type") or "Bearer",
            scope=" ".join(scope) if isinstance(scope, list) else scope,
            expires_at=(
                None
                if seconds is None
                else now.replace(second=0, microsecond=0)
                + timedelta(seconds=int(seconds))
            ),
            has_expiry="expires_in" in token,
        )


@dataclass(frozen=True, slots=True)
class LoginRequest:
    """Where to send the browser, and the state it has to bring back."""

    url: str
    state: str


@dataclass(frozen=True, slots=True)
class PendingLogin:
    """A login that waits for the answer of the provider."""

    code_verifier: str | None = field(repr=False)


@dataclass(frozen=True, slots=True)
class OAuthLogin:
    """A finished login. ``created`` tells whether the user is new."""

    session: IssuedSession
    created: bool

    @property
    def user(self) -> User:
        return self.session.user
