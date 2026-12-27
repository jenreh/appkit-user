"""The client apps in the database."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.clients.domain import Client, StoredClient
from appkit_auth.database.entities import AuthClientEntity
from appkit_commons.database.base_repository import BaseRepository


class ClientRepository(BaseRepository[AuthClientEntity, AsyncSession]):
    @property
    def model_class(self) -> type[AuthClientEntity]:
        return AuthClientEntity

    async def find_by_client_id(
        self, session: AsyncSession, client_id: str
    ) -> AuthClientEntity | None:
        """Find a client by the id with which it signs in."""
        stmt = select(AuthClientEntity).where(AuthClientEntity.client_id == client_id)
        result = await session.execute(stmt)
        return result.scalars().first()

    async def find_all_paginated(
        self, session: AsyncSession, limit: int = 200, offset: int = 0
    ) -> list[AuthClientEntity]:
        """Find all clients, ordered by name."""
        stmt = (
            select(AuthClientEntity)
            .order_by(AuthClientEntity.name, AuthClientEntity.id)
            .offset(offset)
            .limit(limit)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())


client_repo = ClientRepository()


class SqlClientStore:
    """The clients in one open transaction, as domain models."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find(self, client_id: str) -> StoredClient | None:
        entity = await client_repo.find_by_client_id(self._session, client_id)
        if entity is None:
            return None
        return StoredClient(Client.model_validate(entity), entity.secret_hash)

    async def find_page(self, limit: int, offset: int) -> list[Client]:
        entities = await client_repo.find_all_paginated(self._session, limit, offset)
        return [Client.model_validate(entity) for entity in entities]

    async def add(self, client: Client, secret_hash: str) -> Client:
        entity = AuthClientEntity(**client.model_dump(), secret_hash=secret_hash)
        return Client.model_validate(await client_repo.create(self._session, entity))

    async def save(self, client: Client) -> None:
        await self._change(
            client.client_id,
            name=client.name,
            permissions=client.permissions,
            is_active=client.is_active,
        )

    async def set_secret_hash(self, client_id: str, secret_hash: str) -> None:
        await self._change(client_id, secret_hash=secret_hash)

    async def record_use(self, client_id: str, at: datetime) -> None:
        await self._change(client_id, last_used_at=at)

    async def remove(self, client_id: str) -> bool:
        entity = await client_repo.find_by_client_id(self._session, client_id)
        if entity is None:
            return False
        return await client_repo.delete(self._session, entity)

    async def _change(self, client_id: str, **values: object) -> None:
        """Change a client. One that was deleted in the meantime stays gone."""
        entity = await client_repo.find_by_client_id(self._session, client_id)
        if entity is None:
            return
        for column, value in values.items():
            setattr(entity, column, value)
        await self._session.flush()
