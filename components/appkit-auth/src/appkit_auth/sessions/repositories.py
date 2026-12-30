import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final, cast

from sqlalchemy import CursorResult, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, lazyload
from sqlalchemy.sql.base import ExecutableOption

from appkit_auth.database.entities import UserEntity, UserSessionEntity
from appkit_auth.hashing import hash_token
from appkit_auth.sessions.domain import StoredSession
from appkit_auth.users import User
from appkit_commons.database.base_repository import BaseRepository

_DIGEST_SHAPE: Final = re.compile(r"[0-9a-f]{64}")
_WITH_USER: Final = (
    joinedload(UserSessionEntity.user).options(lazyload(UserEntity.sessions)),
)
"""Reads the user in the same query, and none of the user's other sessions."""


def _is_digest_shaped(token: str) -> bool:
    """True if ``token`` looks like a stored session hash (64 lowercase hex)."""
    return _DIGEST_SHAPE.fullmatch(token) is not None


class UserSessionRepository(BaseRepository[UserSessionEntity, AsyncSession]):
    """Session store keyed by the SHA-256 hash of the browser's auth token.

    Callers always pass the raw token; only its hash is written to or matched
    against ``auth_sessions.session_id``, so a leaked row cannot be replayed.

    Transition: rows written by older releases (or by apps that have not run
    the hashing migration) still hold the raw token. When the hashed lookup
    misses, the raw value is looked up once and, if found, that row's
    ``session_id`` is rewritten to the hash in the caller's DB session.

    The raw fallback is skipped for any token shaped like a stored digest
    (exactly 64 lowercase hex chars), so a leaked hash can never be presented
    as a token. Auth tokens are ``secrets.token_urlsafe(48)``: 64 chars from
    the 64-symbol base64url alphabet (older releases: 64 chars from an
    88-symbol alphabet), so a real token is digest-shaped with probability
    at most 4**-64; such a token is simply not migrated.
    """

    @property
    def model_class(self) -> type[UserSessionEntity]:
        return UserSessionEntity

    async def _upgrade_raw_row(
        self, session: AsyncSession, token: str, user_id: int | None = None
    ) -> UserSessionEntity | None:
        """Find a legacy row storing ``token`` raw and rewrite it to the hash."""
        if _is_digest_shaped(token):
            return None
        stmt = select(UserSessionEntity).where(UserSessionEntity.session_id == token)
        if user_id is not None:
            stmt = stmt.where(UserSessionEntity.user_id == user_id)
        row = (await session.execute(stmt)).scalars().first()
        # Exact match in Python: a case- or pad-insensitive DB collation must not
        # let a variant of a stored hash pass as a raw token.
        if row is None or row.session_id != token:
            return None
        row.session_id = hash_token(token)
        await session.flush()
        return row

    async def find_by_user_and_session_id(
        self,
        session: AsyncSession,
        user_id: int,
        session_id: str,
        options: Sequence[ExecutableOption] = (),
    ) -> UserSessionEntity | None:  # Return type can be None if not found
        """Get a user session."""
        stmt = select(UserSessionEntity).where(
            UserSessionEntity.user_id == user_id,
            UserSessionEntity.session_id == hash_token(session_id),
        )
        result = await session.execute(stmt.options(*options))
        row = result.scalars().first()
        if row is None:
            row = await self._upgrade_raw_row(session, session_id, user_id)
        return row

    async def find_by_session_id(
        self,
        session: AsyncSession,
        session_id: str,
        options: Sequence[ExecutableOption] = (),
    ) -> UserSessionEntity | None:
        """Get a user session by session_id."""
        stmt = select(UserSessionEntity).where(
            UserSessionEntity.session_id == hash_token(session_id)
        )
        result = await session.execute(stmt.options(*options))
        row = result.scalars().first()
        if row is None:
            row = await self._upgrade_raw_row(session, session_id)
        return row

    async def save(  # type: ignore[override]  # domain-specific signature, not the base CRUD save
        self,
        session: AsyncSession,
        user_id: int,
        session_id: str,
        expires_at: datetime,
    ) -> UserSessionEntity:
        """Create or update a user session."""
        existing_session = await self.find_by_user_and_session_id(
            session, user_id, session_id
        )

        if not existing_session:
            new_session = UserSessionEntity(
                user_id=user_id,
                session_id=hash_token(session_id),
                expires_at=expires_at,
            )
            session.add(new_session)
            current_session = new_session
        else:
            existing_session.expires_at = expires_at
            current_session = existing_session

        await session.flush()
        await session.refresh(current_session)
        return current_session

    async def delete_by_user_and_session_id(
        self, session: AsyncSession, user_id: int, session_id: str
    ) -> None:
        """Delete a user session."""
        existing_session = await self.find_by_user_and_session_id(
            session, user_id, session_id
        )

        if existing_session:
            await session.delete(existing_session)
            await session.flush()

    async def delete_expired(self, session: AsyncSession) -> int:
        """Delete all expired sessions.

        Returns:
             int: The number of deleted sessions.
        """
        # SQLite returns times without a zone, which Python cannot compare here.
        stmt = (
            delete(UserSessionEntity)
            .where(UserSessionEntity.expires_at < datetime.now(UTC))
            .execution_options(synchronize_session="fetch")
        )
        result = cast("CursorResult[Any]", await session.execute(stmt))
        await session.flush()
        return result.rowcount

    async def delete_all_by_user_id(self, session: AsyncSession, user_id: int) -> int:
        """Delete all sessions for a user (force logout).

        Args:
            session: AsyncSession
            user_id: User ID

        Returns:
            int: The number of deleted sessions.
        """
        stmt = delete(UserSessionEntity).where(UserSessionEntity.user_id == user_id)
        result = cast("CursorResult[Any]", await session.execute(stmt))
        await session.flush()
        return result.rowcount


session_repo = UserSessionRepository()


def _to_aware_utc(value: datetime) -> datetime:
    """SQLite returns UTC without the time zone."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _stored(row: UserSessionEntity) -> StoredSession:
    return StoredSession(
        session_id=row.id,
        user=User.model_validate(row.user) if row.user else None,
        expires_at=_to_aware_utc(row.expires_at),
        created_at=_to_aware_utc(row.created),
    )


class SqlSessionStore:
    """The sessions in one open transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find(self, token: str, user_id: int = 0) -> StoredSession | None:
        row = await self._row(token, user_id)
        if row is None:
            return None
        return _stored(row)

    async def find_by_id(self, session_id: int, user_id: int) -> StoredSession | None:
        row = await self._owned_row(session_id, user_id)
        return _stored(row) if row is not None else None

    async def add(self, user_id: int, token: str, expires_at: datetime) -> int:
        row = await session_repo.create(
            self._session,
            UserSessionEntity(
                user_id=user_id,
                session_id=hash_token(token),
                expires_at=expires_at.astimezone(UTC),
            ),
        )
        return row.id

    async def replace(
        self, session_id: int, old: str, new: str, expires_at: datetime
    ) -> bool:
        """One statement, so only one of two parallel requests succeeds."""
        result = await self._session.execute(
            update(UserSessionEntity)
            .where(
                UserSessionEntity.id == session_id,
                UserSessionEntity.session_id == hash_token(old),
            )
            .values(session_id=hash_token(new), expires_at=expires_at.astimezone(UTC))
            .execution_options(synchronize_session=False)
        )
        return cast("CursorResult[Any]", result).rowcount == 1

    async def extend(self, session_id: int, expires_at: datetime) -> None:
        row = await session_repo.find_by_id(self._session, session_id)
        if row is not None:
            row.expires_at = expires_at.astimezone(UTC)

    async def remove(self, token: str, user_id: int = 0) -> None:
        row = await self._row(token, user_id)
        if row is not None:
            await self._session.delete(row)

    async def remove_by_id(self, session_id: int, user_id: int) -> None:
        row = await self._owned_row(session_id, user_id)
        if row is not None:
            await self._session.delete(row)

    async def remove_all(self, user_id: int) -> int:
        return await session_repo.delete_all_by_user_id(self._session, user_id)

    async def remove_others(self, user_id: int, session_id: int) -> None:
        await self._session.execute(
            delete(UserSessionEntity).where(
                UserSessionEntity.user_id == user_id,
                UserSessionEntity.id != session_id,
            )
        )

    async def _owned_row(
        self, session_id: int, user_id: int
    ) -> UserSessionEntity | None:
        row = await session_repo.find_by_id(self._session, session_id)
        return row if row is not None and row.user_id == user_id else None

    async def _row(self, token: str, user_id: int) -> UserSessionEntity | None:
        if user_id > 0:
            return await session_repo.find_by_user_and_session_id(
                self._session, user_id, token, _WITH_USER
            )
        return await session_repo.find_by_session_id(self._session, token, _WITH_USER)
