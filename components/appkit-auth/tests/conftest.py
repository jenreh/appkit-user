"""Package-specific fixtures for the appkit-auth tests."""

from typing import Any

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


# ============================================================================
# Mock OAuth Provider Responses
# ============================================================================


@pytest.fixture
def mock_github_user_response() -> dict[str, Any]:
    """Mock GitHub user info as OAuthService._normalize_user_data returns it.

    ``email_verified`` and ``email_linkable`` are part of the normalized
    contract: the repository refuses to create an account from an unconfirmed
    provider address, or to link one the provider does not vouch for.
    """
    return {
        "id": 12345678,
        "login": "testuser",
        "email": "test@example.com",
        "email_verified": True,
        "email_linkable": True,
        "name": "Test User",
        "avatar_url": "https://avatars.githubusercontent.com/u/12345678",
        "bio": "Test bio",
        "company": "Test Company",
    }


@pytest.fixture
def mock_github_token_response() -> dict[str, Any]:
    """Mock GitHub OAuth token response."""
    return {
        "access_token": "gho_test_access_token_1234567890",
        "token_type": "bearer",
        "scope": "read:user,user:email",
    }


@pytest.fixture
def mock_azure_user_response() -> dict[str, Any]:
    """Mock Azure AD user API response."""
    return {
        "id": "azure-user-id-123",
        "userPrincipalName": "test@example.com",
        "displayName": "Test User",
        "mail": "test@example.com",
        "jobTitle": "Developer",
    }


@pytest.fixture
def mock_azure_token_response() -> dict[str, Any]:
    """Mock Azure AD OAuth token response."""
    return {
        "access_token": "azure_access_token_test",
        "token_type": "Bearer",
        "expires_in": 3600,
        "refresh_token": "azure_refresh_token_test",
        "scope": "User.Read",
    }
