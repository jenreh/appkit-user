"""SQL storage for credentials and atomic challenge consumption."""

import secrets
from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database.entities import (
    PasskeyChallengeEntity,
    PasskeyEntity,
    PasskeyUserEntity,
)
from appkit_auth.passkeys.domain import PasskeyError, PendingPasskey, StoredPasskey
from appkit_commons.database.base_repository import BaseRepository


class SqlPasskeyStore(BaseRepository[PasskeyEntity, AsyncSession]):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @property
    def model_class(self) -> type[PasskeyEntity]:
        return PasskeyEntity

    async def handle(self, user_id: int) -> bytes:
        stmt = select(PasskeyUserEntity.handle).where(
            PasskeyUserEntity.user_id == user_id
        )
        handle = await self._session.scalar(stmt)
        if handle is None:
            try:
                async with self._session.begin_nested():
                    self._session.add(
                        PasskeyUserEntity(
                            user_id=user_id, handle=secrets.token_bytes(32)
                        )
                    )
                    await self._session.flush()
            except IntegrityError:
                pass
            handle = await self._session.scalar(stmt)
        if handle is None:
            raise PasskeyError
        return handle

    async def list_for_user(self, user_id: int) -> list[StoredPasskey]:
        rows = (
            await self._session.scalars(
                select(PasskeyEntity)
                .where(PasskeyEntity.user_id == user_id)
                .order_by(PasskeyEntity.id)
            )
        ).all()
        return [StoredPasskey.model_validate(row) for row in rows]

    async def find_credential(self, credential_id: bytes) -> StoredPasskey | None:
        row = await self._session.scalar(
            select(PasskeyEntity).where(PasskeyEntity.credential_id == credential_id)
        )
        return StoredPasskey.model_validate(row) if row else None

    async def add(
        self, user_id: int, name: str, values: dict[str, Any]
    ) -> StoredPasskey:
        try:
            row = await self.create(
                self._session, PasskeyEntity(user_id=user_id, name=name, **values)
            )
            return StoredPasskey.model_validate(row)
        except IntegrityError as error:
            raise PasskeyError("already_registered") from error

    async def record_use(
        self, stored: StoredPasskey, count: int, backed_up: bool, now: datetime
    ) -> bool:
        result = await self._session.execute(
            update(PasskeyEntity)
            .where(
                PasskeyEntity.id == stored.id,
                PasskeyEntity.version == stored.version,
            )
            .values(
                sign_count=count,
                backed_up=backed_up,
                last_used_at=now,
                version=stored.version + 1,
            )
        )
        return cast("CursorResult[Any]", result).rowcount == 1

    async def rename(self, user_id: int, key_id: int, name: str) -> bool:
        result = await self._session.execute(
            update(PasskeyEntity)
            .where(PasskeyEntity.id == key_id, PasskeyEntity.user_id == user_id)
            .values(name=name)
        )
        return cast("CursorResult[Any]", result).rowcount == 1

    async def remove(self, user_id: int, key_id: int) -> bool:
        result = await self._session.execute(
            delete(PasskeyEntity).where(
                PasskeyEntity.id == key_id, PasskeyEntity.user_id == user_id
            )
        )
        return cast("CursorResult[Any]", result).rowcount == 1


class SqlPasskeyChallenges:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, pending: PendingPasskey) -> None:
        await self._session.execute(
            delete(PasskeyChallengeEntity).where(
                PasskeyChallengeEntity.browser == pending.browser,
                PasskeyChallengeEntity.operation == pending.operation,
            )
        )
        self._session.add(PasskeyChallengeEntity(**pending.model_dump()))
        await self._session.flush()

    async def consume(
        self, request_id: str, operation: str, browser: str, session: str, now: datetime
    ) -> PendingPasskey | None:
        row = (
            await self._session.scalars(
                delete(PasskeyChallengeEntity)
                .where(
                    PasskeyChallengeEntity.request_id == request_id,
                    PasskeyChallengeEntity.operation == operation,
                    PasskeyChallengeEntity.browser == browser,
                    PasskeyChallengeEntity.session == session,
                    PasskeyChallengeEntity.expires_at > now,
                )
                .returning(PasskeyChallengeEntity)
            )
        ).one_or_none()
        return PendingPasskey.model_validate(row) if row else None

    async def remove_expired(self, now: datetime) -> None:
        await self._session.execute(
            delete(PasskeyChallengeEntity).where(
                PasskeyChallengeEntity.expires_at <= now
            )
        )
