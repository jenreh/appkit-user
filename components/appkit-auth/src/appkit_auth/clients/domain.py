"""Other apps that sign in as themselves, without a user."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

type ClientName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class ClientError(Exception):
    """A client can't be read or changed as asked."""


class ClientNotFoundError(ClientError):
    """There is no client with this id."""

    def __init__(self, client_id: str) -> None:
        super().__init__(f"Client {client_id} was not found.")


class UnknownPermissionError(ClientError):
    """No role of the app declares these permissions."""

    def __init__(self, permissions: list[str]) -> None:
        super().__init__(f"Unknown permissions: {', '.join(permissions)}.")
        self.permissions = permissions


class GrantRefusedError(Exception):
    """No token for this request. ``code`` is an error code of RFC 6749."""

    def __init__(self, code: str, retry_after: int = 0) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class Client(BaseModel):
    """A registered app. Its secret is not part of it."""

    model_config = ConfigDict(from_attributes=True)

    client_id: str
    name: str
    permissions: list[str] = []
    is_active: bool = True
    last_used_at: datetime | None = None


class ClientCreate(BaseModel):
    name: ClientName
    permissions: list[str] = []
    is_active: bool = True


class ClientUpdate(BaseModel):
    """Changes to a client. Fields that are None stay as they are."""

    name: ClientName | None = None
    permissions: list[str] | None = None
    is_active: bool | None = None

    def apply_to(self, client: Client) -> Client:
        return client.model_copy(update=self.model_dump(exclude_none=True))


@dataclass(frozen=True, slots=True)
class NewSecret:
    """A secret, which can be read only now."""

    client: Client
    secret: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class GrantedToken:
    """The answer to a successful token request."""

    access_token: str = field(repr=False)
    expires_at: datetime
    scope: str


@dataclass(frozen=True, slots=True)
class StoredClient:
    """A client with the hash of its secret."""

    client: Client
    secret_hash: str = field(repr=False)
