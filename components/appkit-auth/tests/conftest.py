"""Package-specific fixtures for the appkit-auth tests."""

import pytest

from appkit_auth.oauth.repositories import OAuthStateRepository
from appkit_auth.passwords.repositories import (
    PasswordHistoryRepository,
    PasswordResetRequestRepository,
    PasswordResetTokenRepository,
)
from appkit_auth.sessions.repositories import UserSessionRepository
from appkit_auth.users.repositories import UserRepository

# ============================================================================
# Repository Fixtures
# ============================================================================


@pytest.fixture
def user_repository() -> UserRepository:
    """Provide UserRepository instance."""
    return UserRepository()


@pytest.fixture
def user_session_repository() -> UserSessionRepository:
    """Provide UserSessionRepository instance."""
    return UserSessionRepository()


@pytest.fixture
def session_repo(
    user_session_repository: UserSessionRepository,
) -> UserSessionRepository:
    """Alias for user_session_repository for backwards compatibility."""
    return user_session_repository


@pytest.fixture
def oauth_state_repository() -> OAuthStateRepository:
    """Provide OAuthStateRepository instance."""
    return OAuthStateRepository()


@pytest.fixture
def password_reset_token_repository() -> PasswordResetTokenRepository:
    """Provide PasswordResetTokenRepository instance."""
    return PasswordResetTokenRepository()


@pytest.fixture
def password_history_repository() -> PasswordHistoryRepository:
    """Provide PasswordHistoryRepository instance."""
    return PasswordHistoryRepository()


@pytest.fixture
def password_reset_request_repository() -> PasswordResetRequestRepository:
    """Provide PasswordResetRequestRepository instance."""
    return PasswordResetRequestRepository()
