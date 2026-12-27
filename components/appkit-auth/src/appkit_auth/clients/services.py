"""Manages the client apps and gives them tokens (RFC 6749, section 4.4)."""

import hmac
import logging
import re
import secrets
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Final, Protocol

from appkit_auth.clients.domain import (
    Client,
    ClientCreate,
    ClientNotFoundError,
    ClientUpdate,
    GrantedToken,
    GrantRefusedError,
    NewSecret,
    StoredClient,
    UnknownPermissionError,
)
from appkit_auth.clock import Clock
from appkit_auth.hashing import hash_token
from appkit_auth.login.throttle import LoginThrottle
from appkit_auth.tokens.domain import ClientPrincipal

logger = logging.getLogger(__name__)

_CLIENT_PREFIX: Final = "cl_"
_SECRET_PREFIX: Final = "cs_"  # noqa: S105
# Anything else can't be a client id, and the database must not see it.
_CLIENT_ID: Final = re.compile(r"cl_[A-Za-z0-9_-]{1,61}")


class ClientStore(Protocol):
    """Where the clients are kept."""

    async def find(self, client_id: str) -> StoredClient | None: ...
    async def find_page(self, limit: int, offset: int) -> list[Client]: ...
    async def add(self, client: Client, secret_hash: str) -> Client: ...
    async def save(self, client: Client) -> None: ...
    async def set_secret_hash(self, client_id: str, secret_hash: str) -> None: ...
    async def record_use(self, client_id: str, at: datetime) -> None: ...
    async def remove(self, client_id: str) -> bool: ...


class ClientUnitOfWork(Protocol):
    """One transaction."""

    @property
    def clients(self) -> ClientStore: ...


class ClientTokenEncoder(Protocol):
    """Signs the access tokens of client apps."""

    def encode_client(self, client: ClientPrincipal, issued_at: datetime) -> str: ...


type _UnitOfWork = Callable[[], AbstractAsyncContextManager[ClientUnitOfWork]]


class ClientService:
    """Creates, changes and deletes client apps.

    The caller has to check that the acting user may do this.
    """

    def __init__(
        self, unit_of_work: _UnitOfWork, known_permissions: frozenset[str]
    ) -> None:
        self._unit_of_work = unit_of_work
        self._known_permissions = known_permissions

    async def list_clients(self, limit: int = 200, offset: int = 0) -> list[Client]:
        """Clients ordered by name."""
        async with self._unit_of_work() as work:
            return await work.clients.find_page(limit, offset)

    async def get(self, client_id: str) -> Client:
        """Raises ``ClientNotFoundError`` for an unknown id."""
        async with self._unit_of_work() as work:
            return await self._require(work, client_id)

    async def create(self, new: ClientCreate) -> NewSecret:
        """Register an app.

        Raises:
            UnknownPermissionError: If no role declares a permission.
        """
        self._check_permissions(new.permissions)
        secret = _new_secret()
        client = Client(
            client_id=f"{_CLIENT_PREFIX}{secrets.token_urlsafe(16)}",
            name=new.name,
            permissions=sorted(set(new.permissions)),
            is_active=new.is_active,
        )
        async with self._unit_of_work() as work:
            created = await work.clients.add(client, hash_token(secret))
        logger.info("Created client_id=%s", created.client_id)
        return NewSecret(created, secret)

    async def update(self, client_id: str, changes: ClientUpdate) -> Client:
        """Change a client. Tokens that it already has stay as they are.

        Raises:
            ClientNotFoundError: If there is no such client.
            UnknownPermissionError: If no role declares a new permission.
        """
        async with self._unit_of_work() as work:
            before = await self._require(work, client_id)
            self._check_permissions(changes.permissions or [], before.permissions)
            after = changes.apply_to(before)
            after = after.model_copy(
                update={"permissions": sorted(set(after.permissions))}
            )
            await work.clients.save(after)
        logger.info("Changed client_id=%s", client_id)
        return after

    async def rotate_secret(self, client_id: str) -> NewSecret:
        """Replace the secret. The old one stops working at once.

        Raises:
            ClientNotFoundError: If there is no such client.
        """
        secret = _new_secret()
        async with self._unit_of_work() as work:
            client = await self._require(work, client_id)
            await work.clients.set_secret_hash(client_id, hash_token(secret))
        logger.info("Replaced the secret of client_id=%s", client_id)
        return NewSecret(client, secret)

    async def delete(self, client_id: str) -> None:
        """Raises ``ClientNotFoundError`` for an unknown id."""
        async with self._unit_of_work() as work:
            if not await work.clients.remove(client_id):
                raise ClientNotFoundError(client_id)
        logger.info("Deleted client_id=%s", client_id)

    async def _require(self, work: ClientUnitOfWork, client_id: str) -> Client:
        stored = await work.clients.find(client_id)
        if stored is None:
            raise ClientNotFoundError(client_id)
        return stored.client

    def _check_permissions(
        self, wanted: list[str], already_given: list[str] | None = None
    ) -> None:
        unknown = set(wanted) - self._known_permissions - set(already_given or [])
        if unknown:
            raise UnknownPermissionError(sorted(unknown))


class ClientGrantService:
    """The client credentials grant: a secret buys a short-lived access token."""

    def __init__(  # noqa: PLR0913 - its collaborators
        self,
        unit_of_work: _UnitOfWork,
        encoder: ClientTokenEncoder,
        throttle: LoginThrottle,
        known_permissions: frozenset[str],
        clock: Clock,
        *,
        lifetime: timedelta,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._encoder = encoder
        self._throttle = throttle
        self._known_permissions = known_permissions
        self._clock = clock
        self._lifetime = lifetime

    async def grant(
        self, client_id: str, secret: str, scope: str = "", address: str = ""
    ) -> GrantedToken:
        """A token for the client.

        Args:
            scope: Space separated permissions. Without it, the token has all
                permissions of the client.
            address: Where the request comes from, to lock out guessing.

        Raises:
            GrantRefusedError: With ``invalid_client`` or ``invalid_scope``.
        """
        # The prefix keeps a client id apart from the email address of a user.
        key = f"client:{client_id}"
        if wait := await self._throttle.begin_attempt(key, address):
            raise GrantRefusedError("invalid_client", retry_after=wait)
        client = await self._authenticate(client_id, secret)
        await self._throttle.forgive(key, address)
        return await self._issue(client, set(scope.split()))

    async def _authenticate(self, client_id: str, secret: str) -> Client:
        stored = None
        if _CLIENT_ID.fullmatch(client_id):
            async with self._unit_of_work() as work:
                stored = await work.clients.find(client_id)
        expected = stored.secret_hash if stored else ""
        if (
            not hmac.compare_digest(hash_token(secret), expected)
            or stored is None
            or not stored.client.is_active
        ):
            logger.warning("Client refused: client_id=%r", client_id[:64])
            raise GrantRefusedError("invalid_client")
        return stored.client

    async def _issue(self, client: Client, requested: set[str]) -> GrantedToken:
        allowed = self._known_permissions.intersection(client.permissions)
        if requested - allowed:
            raise GrantRefusedError("invalid_scope")
        now = self._clock()
        principal = ClientPrincipal(
            client_id=client.client_id,
            permissions=frozenset(requested or allowed),
            expires_at=now + self._lifetime,
        )
        token = self._encoder.encode_client(principal, now)
        async with self._unit_of_work() as work:
            await work.clients.record_use(client.client_id, now)
        return GrantedToken(
            access_token=token,
            expires_at=principal.expires_at,
            scope=" ".join(sorted(principal.permissions)),
        )


def _new_secret() -> str:
    return f"{_SECRET_PREFIX}{secrets.token_urlsafe(32)}"
