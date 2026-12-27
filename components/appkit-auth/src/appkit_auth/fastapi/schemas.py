"""Bodies of requests and responses."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, StringConstraints

from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_auth.clients import Client, ClientName, NewSecret
from appkit_auth.users import EMAIL_REGEX, User

type EmailAddress = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=EMAIL_REGEX.pattern)
]


class _Request(BaseModel):
    """Refuses unknown fields, so a typo does not go unnoticed."""

    model_config = ConfigDict(extra="forbid")


class LoginRequest(_Request):
    email: str
    password: str


class ResetRequest(_Request):
    email: str


class ResetConfirmRequest(_Request):
    token: str
    new_password: str


class PasswordChangeRequest(_Request):
    current_password: str
    new_password: str


class RefreshRequest(_Request):
    refresh_token: str


class UserCreateRequest(_Request):
    """A new user. Without a password it can only sign in with OAuth."""

    email: EmailAddress
    name: str = ""
    password: str = ""
    avatar_url: str = ""
    is_verified: bool = False
    is_admin: bool = False
    is_active: bool = True
    needs_password_reset: bool = False
    roles: list[str] = []


class UserUpdateRequest(_Request):
    """Changes to a user. Fields that are missing or null stay as they are."""

    email: EmailAddress | None = None
    name: str | None = None
    password: str = ""
    avatar_url: str | None = None
    is_verified: bool | None = None
    is_admin: bool | None = None
    is_active: bool | None = None
    needs_password_reset: bool | None = None
    roles: list[str] | None = None


class ClientCreateRequest(_Request):
    """A new client app."""

    name: ClientName
    permissions: list[str] = []


class ClientUpdateRequest(_Request):
    """Changes to a client. Fields that are missing or null stay as they are."""

    name: ClientName | None = None
    permissions: list[str] | None = None
    is_active: bool | None = None


class UserResponse(BaseModel):
    """A user as clients see it."""

    user_id: int
    name: str
    email: str
    avatar_url: str
    is_verified: bool
    is_active: bool
    is_admin: bool
    needs_password_reset: bool
    passkey_only: bool
    passkey_review: bool
    roles: list[str]

    @classmethod
    def of(cls, user: User) -> Self:
        return cls.model_validate(user.model_dump())


class SessionResponse(BaseModel):
    """The session of the client.

    ``permissions`` only help to hide what the user can't do. The API checks
    them on every request.
    """

    user: UserResponse
    permissions: list[str]
    expires_at: datetime | None

    @classmethod
    def of(cls, user: User, expires_at: datetime | None, policy: AccessPolicy) -> Self:
        return cls(
            user=UserResponse.of(user),
            permissions=sorted(policy.permissions_of(user)),
            expires_at=expires_at,
        )


class ProlongedResponse(BaseModel):
    expires_at: datetime


class TokenResponse(BaseModel):
    """A bearer token. ``expires_in`` counts in seconds."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class JwtResponse(TokenResponse):
    """An access token and the refresh token that gets the next one."""

    refresh_token: str
    refresh_expires_in: int


class RoleResponse(BaseModel):
    """A role that the app declares."""

    name: str
    label: str
    description: str
    group: str
    permissions: list[str]

    @classmethod
    def of(cls, role: RoleDefinition) -> Self:
        return cls(
            name=role.name,
            label=role.label,
            description=role.description or "",
            group=role.group,
            permissions=sorted(role.permissions),
        )


class ClientResponse(BaseModel):
    """A client app. Its secret is never part of it."""

    client_id: str
    name: str
    permissions: list[str]
    is_active: bool
    last_used_at: datetime | None

    @classmethod
    def of(cls, client: Client) -> Self:
        return cls.model_validate(client.model_dump())


class ClientSecretResponse(ClientResponse):
    """A client with its new secret, which can't be read again."""

    client_secret: str

    @classmethod
    def with_secret(cls, new: NewSecret) -> Self:
        return cls(**new.client.model_dump(), client_secret=new.secret)


class ClientTokenResponse(TokenResponse):
    """The token of a client app. ``scope`` are its permissions."""

    scope: str
