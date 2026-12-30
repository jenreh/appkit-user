"""Persistence of reset tokens, password history and reset requests."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database.entities import (
    PasswordHistoryEntity,
    PasswordResetRequestEntity,
    PasswordResetTokenEntity,
)
from appkit_auth.hashing import hash_token
from appkit_auth.passwords.domain import PasswordResetType, ResetToken
from appkit_auth.users import User
from appkit_commons.database.base_repository import BaseRepository

logger = logging.getLogger(__name__)


class PasswordResetTokenRepository(
    BaseRepository[PasswordResetTokenEntity, AsyncSession]
):
    """Repository for managing password reset tokens."""

    @property
    def model_class(self) -> type[PasswordResetTokenEntity]:
        return PasswordResetTokenEntity

    async def find_by_token(
        self, session: AsyncSession, token: str
    ) -> PasswordResetTokenEntity | None:
        """Find a password reset token by its raw token value.

        The raw token (from the emailed link) is hashed and matched against the
        stored hash — the plaintext token is never persisted.

        Args:
            session: Database session
            token: The raw reset token string (as it appears in the reset link)

        Returns:
            PasswordResetTokenEntity if found, None otherwise
        """
        stmt = select(PasswordResetTokenEntity).where(
            PasswordResetTokenEntity.token == hash_token(token)
        )
        result = await session.execute(stmt)
        return result.scalars().first()

    async def delete_expired(self, session: AsyncSession) -> int:
        """Delete expired tokens.

        Args:
            session: Database session

        Returns:
            Number of tokens deleted
        """
        now = datetime.now(UTC).replace(tzinfo=None)
        stmt = delete(PasswordResetTokenEntity).where(
            PasswordResetTokenEntity.expires_at < now
        )
        result = await session.execute(stmt)
        await session.flush()

        deleted_count = cast("CursorResult[Any]", result).rowcount or 0
        if deleted_count > 0:
            logger.info("Deleted %d expired password reset tokens", deleted_count)

        return deleted_count

    async def delete_by_user_id(self, session: AsyncSession, user_id: int) -> int:
        """Delete all tokens for a specific user.

        Args:
            session: Database session
            user_id: User ID

        Returns:
            Number of tokens deleted
        """
        stmt = delete(PasswordResetTokenEntity).where(
            PasswordResetTokenEntity.user_id == user_id
        )
        result = await session.execute(stmt)
        await session.flush()

        deleted_count = cast("CursorResult[Any]", result).rowcount or 0
        if deleted_count > 0:
            logger.info(
                "Deleted %d password reset tokens for user_id=%d",
                deleted_count,
                user_id,
            )

        return deleted_count


# Singleton instance
password_reset_token_repo = PasswordResetTokenRepository()


class PasswordHistoryRepository(BaseRepository[PasswordHistoryEntity, AsyncSession]):
    """Repository for managing password history."""

    @property
    def model_class(self) -> type[PasswordHistoryEntity]:
        return PasswordHistoryEntity

    async def get_last_n_password_hashes(
        self, session: AsyncSession, user_id: int, n: int = 6
    ) -> list[str]:
        """Get last N password hashes for a user.

        Args:
            session: Database session
            user_id: User ID
            n: Number of recent passwords to retrieve (default 6)

        Returns:
            List of password hashes, ordered by most recent first
        """
        stmt = (
            select(PasswordHistoryEntity.password_hash)
            .where(PasswordHistoryEntity.user_id == user_id)
            .order_by(PasswordHistoryEntity.changed_at.desc())
            .limit(n)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())


# Singleton instance
password_history_repo = PasswordHistoryRepository()


class PasswordResetRequestRepository(
    BaseRepository[PasswordResetRequestEntity, AsyncSession]
):
    """Repository for managing password reset request rate limiting."""

    @property
    def model_class(self) -> type[PasswordResetRequestEntity]:
        return PasswordResetRequestEntity

    async def count_requests_since(
        self, session: AsyncSession, email: str, since: datetime
    ) -> int:
        """Count the reset requests for an email after ``since``."""
        stmt = (
            select(func.count())
            .select_from(PasswordResetRequestEntity)
            .where(
                PasswordResetRequestEntity.email == email,
                PasswordResetRequestEntity.created >= since.astimezone(UTC),
            )
        )
        result = await session.execute(stmt)
        return result.scalar() or 0

    async def cleanup_old_requests(self, session: AsyncSession, days: int = 7) -> int:
        """Clean up old password reset requests.

        Args:
            session: Database session
            days: Age threshold in days (default 7)

        Returns:
            Number of requests deleted
        """
        cutoff = datetime.now(UTC) - timedelta(days=days)
        # SQLite returns times without a zone, which Python cannot compare here.
        stmt = (
            delete(PasswordResetRequestEntity)
            .where(PasswordResetRequestEntity.created < cutoff)
            .execution_options(synchronize_session="fetch")
        )
        result = await session.execute(stmt)
        await session.flush()

        deleted_count = cast("CursorResult[Any]", result).rowcount or 0
        if deleted_count > 0:
            logger.info("Cleaned up %d old password reset requests", deleted_count)

        return deleted_count


# Singleton instance
password_reset_request_repo = PasswordResetRequestRepository()


class SqlResetTokenStore:
    """The reset tokens in one open transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(
        self,
        user: User,
        token: str,
        reset_type: PasswordResetType,
        expires_at: datetime,
    ) -> None:
        await password_reset_token_repo.create(
            self._session,
            PasswordResetTokenEntity(
                user_id=user.user_id,
                token=hash_token(token),
                email=user.email,
                reset_type=reset_type,
                is_used=False,
                expires_at=expires_at.astimezone(UTC).replace(tzinfo=None),
            ),
        )

    async def find(self, token: str) -> ResetToken | None:
        row = await password_reset_token_repo.find_by_token(self._session, token)
        if row is None:
            return None
        return ResetToken(
            token_id=row.id,
            user_id=row.user_id,
            reset_type=row.reset_type,
            is_used=row.is_used,
            expires_at=row.expires_at.replace(tzinfo=UTC),
        )

    async def use(self, token_id: int) -> bool:
        result = await self._session.execute(
            update(PasswordResetTokenEntity)
            .where(
                PasswordResetTokenEntity.id == token_id,
                PasswordResetTokenEntity.is_used.is_(False),
            )
            .values(is_used=True)
        )
        return cast("CursorResult[Any]", result).rowcount == 1

    async def use_all(self, user_id: int) -> None:
        await self._session.execute(
            update(PasswordResetTokenEntity)
            .where(
                PasswordResetTokenEntity.user_id == user_id,
                PasswordResetTokenEntity.is_used.is_(False),
            )
            .values(is_used=True)
        )


class SqlPasswordHistory:
    """The password history in one open transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def recent_hashes(self, user_id: int, limit: int) -> list[str]:
        return await password_history_repo.get_last_n_password_hashes(
            self._session, user_id, limit
        )

    async def add(
        self, user_id: int, password_hash: str, reason: str, changed_at: datetime
    ) -> None:
        await password_history_repo.create(
            self._session,
            PasswordHistoryEntity(
                user_id=user_id,
                password_hash=password_hash,
                changed_at=changed_at.astimezone(UTC).replace(tzinfo=None),
                change_reason=reason,
            ),
        )


class SqlResetRequestLog:
    """The reset requests in one open transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def count_since(self, email: str, since: datetime) -> int:
        return await password_reset_request_repo.count_requests_since(
            self._session, email, since
        )

    async def add(self, email: str) -> None:
        await password_reset_request_repo.create(
            self._session, PasswordResetRequestEntity(email=email)
        )
