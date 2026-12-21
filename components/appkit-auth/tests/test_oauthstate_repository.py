"""Tests for OAuthStateRepository."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database.entities import OAuthStateEntity


class TestOAuthStateRepository:
    """Test suite for OAuthStateRepository."""

    @pytest.mark.asyncio
    async def test_delete_expired_logic(
        self, async_session: AsyncSession, oauth_state_factory, oauth_state_repository
    ) -> None:
        """delete_expired removes only expired states."""
        expired_time = datetime.now(UTC) - timedelta(minutes=10)
        valid_time = datetime.now(UTC) + timedelta(minutes=10)

        # Create mix of expired and valid states
        expired1 = await oauth_state_factory(
            provider="github", state="expired_1", expires_at=expired_time
        )
        expired2 = await oauth_state_factory(
            provider="azure", state="expired_2", expires_at=expired_time
        )
        valid_state = await oauth_state_factory(
            provider="github", state="valid", expires_at=valid_time
        )

        # Test boundary condition (expired exactly now or slightly in past)
        boundary_state = await oauth_state_factory(
            provider="github", state="boundary", expires_at=datetime.now(UTC)
        )

        deleted_count = await oauth_state_repository.delete_expired(async_session)

        # Expect 2 definitely expired + 1 boundary (likely expired by execution time)
        assert deleted_count >= 2

        # Verify expired states are gone
        result = await async_session.execute(
            select(OAuthStateEntity).where(
                OAuthStateEntity.id.in_([expired1.id, expired2.id, boundary_state.id])
            )
        )
        assert len(list(result.scalars().all())) == 0

        # Verify valid state still exists
        result = await async_session.execute(
            select(OAuthStateEntity).where(OAuthStateEntity.id == valid_state.id)
        )
        assert result.scalar_one_or_none() is not None

    @pytest.mark.asyncio
    async def test_delete_expired_returns_zero_when_no_expired(
        self, async_session: AsyncSession, oauth_state_factory, oauth_state_repository
    ) -> None:
        """delete_expired returns 0 when no expired states exist."""
        valid_time = datetime.now(UTC) + timedelta(minutes=10)
        await oauth_state_factory(
            provider="github", state="valid1", expires_at=valid_time
        )

        deleted_count = await oauth_state_repository.delete_expired(async_session)

        assert deleted_count == 0

    @pytest.mark.asyncio
    async def test_delete_by_session_id(
        self, async_session: AsyncSession, oauth_state_factory, oauth_state_repository
    ) -> None:
        """delete_by_session_id removes all states for a session."""
        session_id = "session_abc123"
        state1 = await oauth_state_factory(
            provider="github", session_id=session_id, state="state1"
        )
        state2 = await oauth_state_factory(
            provider="azure", session_id=session_id, state="state2"
        )
        other_state = await oauth_state_factory(
            provider="github", session_id="other_session", state="other"
        )

        deleted_count = await oauth_state_repository.delete_by_session_id(
            async_session, session_id
        )

        assert deleted_count == 2

        # Verify states for session_id are gone
        result = await async_session.execute(
            select(OAuthStateEntity).where(
                OAuthStateEntity.id.in_([state1.id, state2.id])
            )
        )
        assert len(list(result.scalars().all())) == 0

        # Verify other_state still exists
        result = await async_session.execute(
            select(OAuthStateEntity).where(OAuthStateEntity.id == other_state.id)
        )
        assert result.scalar_one_or_none() is not None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("session_id", ["nonexistent_session", ""])
    async def test_delete_by_session_id_no_match(
        self,
        async_session: AsyncSession,
        oauth_state_factory,
        oauth_state_repository,
        session_id: str,
    ) -> None:
        """delete_by_session_id returns 0 when no states match session_id."""
        await oauth_state_factory(
            provider="github", session_id="real_session", state="state1"
        )

        deleted_count = await oauth_state_repository.delete_by_session_id(
            async_session, session_id
        )

        assert deleted_count == 0
