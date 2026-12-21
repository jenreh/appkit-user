"""Tests for PasswordHistoryRepository."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database.entities import PasswordHistoryEntity
from appkit_auth.passwords.repositories import PasswordHistoryRepository
from appkit_commons.security import generate_password_hash
from appkit_commons.testing import TEST_PASSWORD


@pytest.fixture
def password_history_repository() -> PasswordHistoryRepository:
    """Provide PasswordHistoryRepository instance."""
    return PasswordHistoryRepository()


@pytest.fixture
def password_hash_factory() -> Callable[[str], str]:
    """Factory for creating password hashes."""

    def _create_hash(password: str) -> str:  # noqa: S107
        return generate_password_hash(password)

    return _create_hash


class TestPasswordHistoryRepository:
    """Test suite for PasswordHistoryRepository."""

    @pytest.mark.asyncio
    async def test_get_last_n_password_hashes_empty(
        self,
        async_session: AsyncSession,
        password_history_repository: PasswordHistoryRepository,
    ) -> None:
        """get_last_n_password_hashes returns empty list for user with no history."""
        # Act
        result = await password_history_repository.get_last_n_password_hashes(
            async_session, user_id=999, n=6
        )

        # Assert
        assert result == []

    @pytest.mark.asyncio
    async def test_get_last_n_password_hashes_returns_ordered_by_recent(
        self,
        async_session: AsyncSession,
        user_factory,
        password_history_repository: PasswordHistoryRepository,
        password_hash_factory,
    ) -> None:
        """get_last_n_password_hashes returns hashes ordered by most recent."""
        # Arrange
        user = await user_factory()
        old_hash = password_hash_factory(TEST_PASSWORD)
        middle_hash = password_hash_factory(f"{TEST_PASSWORD}-middle")
        new_hash = password_hash_factory(f"{TEST_PASSWORD}-new")

        # Create entities with different timestamps
        old_entity = PasswordHistoryEntity(
            user_id=user.id,
            password_hash=old_hash,
            changed_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2),
            change_reason="password_change",
        )
        middle_entity = PasswordHistoryEntity(
            user_id=user.id,
            password_hash=middle_hash,
            changed_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1),
            change_reason="password_change",
        )
        new_entity = PasswordHistoryEntity(
            user_id=user.id,
            password_hash=new_hash,
            changed_at=datetime.now(UTC).replace(tzinfo=None),
            change_reason="password_change",
        )

        async_session.add(old_entity)
        async_session.add(middle_entity)
        async_session.add(new_entity)
        await async_session.flush()

        # Act
        result = await password_history_repository.get_last_n_password_hashes(
            async_session, user_id=user.id, n=10
        )

        # Assert
        assert len(result) == 3
        assert result[0] == new_hash  # Most recent first
        assert result[1] == middle_hash
        assert result[2] == old_hash  # Oldest last

    @pytest.mark.asyncio
    async def test_get_last_n_password_hashes_respects_limit(
        self,
        async_session: AsyncSession,
        user_factory,
        password_history_repository: PasswordHistoryRepository,
        password_hash_factory,
    ) -> None:
        """get_last_n_password_hashes respects the n parameter."""
        # Arrange
        user = await user_factory()
        hashes = [password_hash_factory(f"{TEST_PASSWORD}{i}") for i in range(10)]

        for i, hash_val in enumerate(hashes):
            entity = PasswordHistoryEntity(
                user_id=user.id,
                password_hash=hash_val,
                changed_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=i),
                change_reason="password_change",
            )
            async_session.add(entity)
        await async_session.flush()

        # Act
        result = await password_history_repository.get_last_n_password_hashes(
            async_session, user_id=user.id, n=3
        )

        # Assert
        assert len(result) == 3

    @pytest.mark.asyncio
    async def test_model_class_property(
        self, password_history_repository: PasswordHistoryRepository
    ) -> None:
        """model_class property returns PasswordHistoryEntity."""
        # Act
        model_class = password_history_repository.model_class

        # Assert
        assert model_class == PasswordHistoryEntity
