"""Persistence of reset tokens, password history and reset requests."""

import asyncio
import logging
import secrets
import string
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database.entities import (
    PasswordHistoryEntity,
    PasswordResetRequestEntity,
    PasswordResetTokenEntity,
)
from appkit_auth.hashing import hash_token
from appkit_auth.passwords.domain import PasswordResetType
from appkit_commons.database.base_repository import BaseRepository
from appkit_commons.security import check_password_hash

logger = logging.getLogger(__name__)

TOKEN_CHARS = string.ascii_letters + string.digits + "-_"


def _generate_reset_token() -> str:
    """Generate a URL-safe password reset token (64 characters)."""
    return "".join(secrets.choice(TOKEN_CHARS) for _ in range(64))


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

    async def create_token(
        self,
        session: AsyncSession,
        user_id: int,
        email: str,
        reset_type: PasswordResetType = PasswordResetType.USER_INITIATED,
        expiry_minutes: int = 60,
    ) -> tuple[PasswordResetTokenEntity, str]:
        """Create a new password reset token.

        Only the token's SHA-256 hash is stored; the raw token is returned to
        the caller for inclusion in the emailed reset link and is never
        persisted.

        Args:
            session: Database session
            user_id: User ID for whom to create the token
            email: Email address associated with the reset
            reset_type: Type of reset
            expiry_minutes: Token expiration time in minutes (default 60)

        Returns:
            Tuple of (created PasswordResetTokenEntity storing the hash,
            raw token for the reset link)
        """
        raw_token = _generate_reset_token()
        expires_at = datetime.now(UTC) + timedelta(minutes=expiry_minutes)

        entity = PasswordResetTokenEntity(
            user_id=user_id,
            token=hash_token(raw_token),
            email=email,
            reset_type=reset_type,
            is_used=False,
            expires_at=expires_at.replace(tzinfo=None),
        )

        session.add(entity)
        await session.flush()

        logger.info(
            "Created password reset token for user_id=%d, type=%s", user_id, reset_type
        )
        return entity, raw_token

    async def mark_as_used(self, session: AsyncSession, token_id: int) -> None:
        """Mark a token as used.

        Args:
            session: Database session
            token_id: ID of the token to mark as used
        """
        stmt = select(PasswordResetTokenEntity).where(
            PasswordResetTokenEntity.id == token_id
        )
        result = await session.execute(stmt)
        token_entity = result.scalars().first()

        if token_entity:
            token_entity.is_used = True
            await session.flush()
            logger.info("Marked password reset token id=%d as used", token_id)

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

    async def check_password_reuse(
        self, session: AsyncSession, user_id: int, new_password: str, n: int = 6
    ) -> bool:
        """Check if a new password matches any of the last N passwords.

        Args:
            session: Database session
            user_id: User ID
            new_password: Plaintext password to check
            n: Number of recent passwords to check (default 6)

        Returns:
            True if password was previously used, False otherwise
        """
        recent_hashes = await self.get_last_n_password_hashes(session, user_id, n)

        # Each comparison runs scrypt, so checking N hashes inline would block
        # the event loop for N x ~100ms. Do the whole scan on a worker thread.
        def _matches_any() -> bool:
            return any(
                check_password_hash(password_hash, new_password)
                for password_hash in recent_hashes
            )

        reused = await asyncio.to_thread(_matches_any)
        if reused:
            logger.warning("Password reuse detected for user_id=%d", user_id)
        return reused

    async def save_password_to_history(
        self,
        session: AsyncSession,
        user_id: int,
        password_hash: str,
        change_reason: str,
    ) -> PasswordHistoryEntity:
        """Save a password hash to history.

        Args:
            session: Database session
            user_id: User ID
            password_hash: Hashed password
            change_reason: Reason for password change

        Returns:
            Created PasswordHistoryEntity
        """
        entity = PasswordHistoryEntity(
            user_id=user_id,
            password_hash=password_hash,
            changed_at=datetime.now(UTC).replace(tzinfo=None),
            change_reason=change_reason,
        )

        session.add(entity)
        await session.flush()

        logger.info(
            "Saved password to history for user_id=%d, reason=%s",
            user_id,
            change_reason,
        )
        return entity


# Singleton instance
password_history_repo = PasswordHistoryRepository()


class PasswordResetRequestRepository(
    BaseRepository[PasswordResetRequestEntity, AsyncSession]
):
    """Repository for managing password reset request rate limiting."""

    @property
    def model_class(self) -> type[PasswordResetRequestEntity]:
        return PasswordResetRequestEntity

    async def count_recent_requests(
        self, session: AsyncSession, email: str, hours: int = 1
    ) -> int:
        """Count recent password reset requests for an email.

        Args:
            session: Database session
            email: Email address
            hours: Time window in hours (default 1)

        Returns:
            Number of requests in the time window
        """
        since = datetime.now(UTC) - timedelta(hours=hours)
        since_naive = since.replace(tzinfo=None)

        stmt = (
            select(func.count())
            .select_from(PasswordResetRequestEntity)
            .where(
                PasswordResetRequestEntity.email == email,
                PasswordResetRequestEntity.created >= since_naive,
            )
        )
        result = await session.execute(stmt)
        return result.scalar() or 0

    async def log_request(
        self, session: AsyncSession, email: str, ip_address: str | None = None
    ) -> PasswordResetRequestEntity:
        """Log a password reset request.

        Args:
            session: Database session
            email: Email address
            ip_address: IP address of requester (optional)

        Returns:
            Created PasswordResetRequestEntity
        """
        entity = PasswordResetRequestEntity(
            email=email,
            ip_address=ip_address,
        )

        session.add(entity)
        await session.flush()

        logger.debug(
            "Logged password reset request for email=%s, ip=%s", email, ip_address
        )
        return entity

    async def cleanup_old_requests(self, session: AsyncSession, days: int = 7) -> int:
        """Clean up old password reset requests.

        Args:
            session: Database session
            days: Age threshold in days (default 7)

        Returns:
            Number of requests deleted
        """
        cutoff = datetime.now(UTC) - timedelta(days=days)
        cutoff_naive = cutoff.replace(tzinfo=None)

        stmt = delete(PasswordResetRequestEntity).where(
            PasswordResetRequestEntity.created < cutoff_naive
        )
        result = await session.execute(stmt)
        await session.flush()

        deleted_count = cast("CursorResult[Any]", result).rowcount or 0
        if deleted_count > 0:
            logger.info("Cleaned up %d old password reset requests", deleted_count)

        return deleted_count


# Singleton instance
password_reset_request_repo = PasswordResetRequestRepository()
