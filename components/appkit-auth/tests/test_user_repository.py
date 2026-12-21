"""Tests for UserRepository."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


class TestUserRepository:
    """Test suite for UserRepository."""

    @pytest.mark.asyncio
    async def test_find_by_email_existing_user(
        self, async_session: AsyncSession, user_factory, user_repository
    ) -> None:
        """find_by_email returns existing user."""
        # Arrange
        user = await user_factory(email="find@example.com")

        # Act
        found = await user_repository.find_by_email(async_session, "find@example.com")

        # Assert
        assert found is not None
        assert found.id == user.id
        assert found.email == "find@example.com"

    @pytest.mark.asyncio
    async def test_find_by_email_nonexistent_user(
        self, async_session: AsyncSession, user_repository
    ) -> None:
        """find_by_email returns None for nonexistent user."""
        # Act
        found = await user_repository.find_by_email(
            async_session, "nonexistent@example.com"
        )

        # Assert
        assert found is None

    @pytest.mark.asyncio
    async def test_find_all_paginated(
        self, async_session: AsyncSession, user_factory, user_repository
    ) -> None:
        """find_all_paginated returns paginated users."""
        # Arrange
        await user_factory(email="user1@example.com")
        await user_factory(email="user2@example.com")
        await user_factory(email="user3@example.com")

        # Act
        users = await user_repository.find_all_paginated(
            async_session, limit=2, offset=0
        )

        # Assert
        assert len(users) == 2

    @pytest.mark.asyncio
    async def test_find_all_paginated_offset(
        self, async_session: AsyncSession, user_factory, user_repository
    ) -> None:
        """find_all_paginated respects offset parameter."""
        # Arrange
        await user_factory(email="a@example.com")
        await user_factory(email="b@example.com")
        await user_factory(email="c@example.com")

        # Act
        users = await user_repository.find_all_paginated(
            async_session, limit=2, offset=1
        )

        # Assert
        assert len(users) == 2
        # Should skip first user alphabetically

    @pytest.mark.asyncio
    async def test_find_active_admins(
        self, async_session: AsyncSession, user_factory, user_repository
    ) -> None:
        await user_factory(email="b-admin@example.com", is_admin=True)
        await user_factory(email="a-admin@example.com", is_admin=True)
        await user_factory(email="off@example.com", is_admin=True, is_active=False)
        await user_factory(email="user@example.com", is_admin=False)

        admins = await user_repository.find_active_admins(async_session)

        assert [a.email for a in admins] == [
            "a-admin@example.com",
            "b-admin@example.com",
        ]
