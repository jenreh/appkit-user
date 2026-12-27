"""Apps that sign in as themselves, without a user."""

from appkit_auth.clients.domain import (
    Client,
    ClientCreate,
    ClientError,
    ClientName,
    ClientNotFoundError,
    ClientUpdate,
    GrantedToken,
    GrantRefusedError,
    NewSecret,
    UnknownPermissionError,
)
from appkit_auth.clients.services import ClientGrantService, ClientService

__all__ = [
    "Client",
    "ClientCreate",
    "ClientError",
    "ClientGrantService",
    "ClientName",
    "ClientNotFoundError",
    "ClientService",
    "ClientUpdate",
    "GrantRefusedError",
    "GrantedToken",
    "NewSecret",
    "UnknownPermissionError",
]
