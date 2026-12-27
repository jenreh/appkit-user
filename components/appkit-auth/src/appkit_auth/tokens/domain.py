"""What an access token says about its user or client app."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Self

from appkit_auth.users import User


class InvalidAccessTokenError(Exception):
    """The token is forged, expired or meant for something else.

    The message is for the log. It does not hold the token.
    """


@dataclass(frozen=True, slots=True)
class AccessClaims:
    """The content of an access token. Its holder can read it."""

    user_id: int
    # Row of the refresh token. It is an id and no secret.
    session_id: int
    name: str
    email: str
    roles: tuple[str, ...]
    is_admin: bool
    is_verified: bool
    expires_at: datetime

    @classmethod
    def of(cls, user: User, session_id: int, expires_at: datetime) -> Self:
        return cls(
            user_id=user.user_id,
            session_id=session_id,
            name=user.name,
            email=user.email,
            roles=tuple(user.roles),
            is_admin=user.is_admin,
            is_verified=user.is_verified,
            expires_at=expires_at,
        )

    @property
    def user(self) -> User:
        """The user as of the moment when the token was issued."""
        return User(
            user_id=self.user_id,
            name=self.name,
            email=self.email,
            roles=list(self.roles),
            is_admin=self.is_admin,
            is_verified=self.is_verified,
        )


@dataclass(frozen=True, slots=True)
class ClientPrincipal:
    """An app that acts for itself, as its access token names it."""

    client_id: str
    permissions: frozenset[str]
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class TokenPair:
    """An access token and the refresh token that gets the next one."""

    access_token: str = field(repr=False)
    access_expires_at: datetime
    refresh_token: str = field(repr=False)
    refresh_expires_at: datetime
