from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database.entities import UserEntity
from appkit_auth.users.domain import EmailAlreadyUsedError, User
from appkit_commons.database.base_repository import BaseRepository


class UserRepository(BaseRepository[UserEntity, AsyncSession]):
    @property
    def model_class(self) -> type[UserEntity]:
        return UserEntity

    async def find_by_email(
        self, session: AsyncSession, email: str
    ) -> UserEntity | None:
        """Find a user by email."""
        stmt = select(UserEntity).where(UserEntity.email == email)
        result = await session.execute(stmt)
        return result.scalars().first()

    async def find_active_admins(self, session: AsyncSession) -> list[UserEntity]:
        """All active admin users, ordered by email."""
        stmt = (
            select(UserEntity)
            .where(UserEntity.is_admin.is_(True), UserEntity.is_active.is_(True))
            .order_by(UserEntity.email)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def find_all_paginated(
        self, session: AsyncSession, limit: int = 200, offset: int = 0
    ) -> list[UserEntity]:
        """Find all users with pagination."""
        stmt = select(UserEntity).order_by(UserEntity.email).offset(offset).limit(limit)
        result = await session.execute(stmt)
        return list(result.scalars().all())


user_repo = UserRepository()


class SqlUserStore:
    """The users in one open transaction, as domain models."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find(self, user_id: int) -> User | None:
        entity = await user_repo.find_by_id(self._session, user_id)
        return User.model_validate(entity) if entity else None

    async def find_for_update(self, user_id: int) -> User | None:
        entity = await self._session.get(UserEntity, user_id, with_for_update=True)
        return User.model_validate(entity) if entity else None

    async def find_by_email(self, email: str) -> User | None:
        entity = await user_repo.find_by_email(self._session, email)
        return User.model_validate(entity) if entity else None

    async def find_page(self, limit: int, offset: int) -> list[User]:
        entities = await user_repo.find_all_paginated(self._session, limit, offset)
        return [User.model_validate(entity) for entity in entities]

    async def find_active_admins(self) -> list[User]:
        entities = await user_repo.find_active_admins(self._session)
        return [User.model_validate(entity) for entity in entities]

    async def add(self, user: User, password_hash: str | None = None) -> User:
        entity = UserEntity(**self._columns(user))
        if password_hash:
            entity._password = password_hash  # noqa: SLF001
        self._session.add(entity)
        return await self._flush(entity)

    async def save(self, user: User) -> User:
        entity = await self._session.get_one(UserEntity, user.user_id)
        for column, value in self._columns(user).items():
            setattr(entity, column, value)
        return await self._flush(entity)

    async def password_hash(self, user_id: int) -> str | None:
        entity = await user_repo.find_by_id(self._session, user_id)
        return entity._password if entity else None  # noqa: SLF001

    async def set_password(self, user_id: int, password_hash: str) -> None:
        entity = await self._session.get_one(UserEntity, user_id)
        entity._password = password_hash  # noqa: SLF001
        await self._session.flush()

    async def clear_password(self, user_id: int) -> None:
        entity = await self._session.get_one(UserEntity, user_id)
        entity._password = None  # noqa: SLF001
        await self._session.flush()

    async def record_login(self, user_id: int, at: datetime) -> None:
        entity = await self._session.get_one(UserEntity, user_id)
        entity.last_login = at
        await self._session.flush()

    async def remove(self, user_id: int) -> bool:
        return await user_repo.delete_by_id(self._session, user_id)

    @staticmethod
    def _columns(user: User) -> dict[str, Any]:
        return user.model_dump(include=set(User.model_fields) - {"user_id"})

    async def _flush(self, entity: UserEntity) -> User:
        try:
            await self._session.flush()
        except IntegrityError as error:
            # The address is the only unique column of the table.
            raise EmailAlreadyUsedError from error
        await self._session.refresh(entity)
        return User.model_validate(entity)
