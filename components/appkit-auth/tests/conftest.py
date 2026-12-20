"""Package-specific fixtures for the appkit-auth tests."""

from collections.abc import AsyncIterator, Iterator

import httpx2
import pytest
from _api import build_app, open_client
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_auth.oauth.repositories import OAuthStateRepository
from appkit_auth.passwords.repositories import (
    PasswordHistoryRepository,
    PasswordResetRequestRepository,
    PasswordResetTokenRepository,
)
from appkit_auth.sessions.repositories import UserSessionRepository
from appkit_auth.users.repositories import UserRepository
from appkit_commons.registry import service_registry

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
# An API on the test database
# ============================================================================


@pytest.fixture
async def client(
    auth_database: async_sessionmaker[AsyncSession],  # noqa: ARG001
) -> AsyncIterator[httpx2.AsyncClient]:
    """A browser in front of the API of ``_api.build_app``."""
    async with open_client(build_app()) as browser:
        yield browser


@pytest.fixture
def policy() -> Iterator[AccessPolicy]:
    """The app declares the role "editor", who may read reports."""
    policy = AccessPolicy(
        [
            RoleDefinition(
                name="editor", label="Editor", permissions=frozenset({"report:read"})
            ),
            RoleDefinition(name="guest", label="Guest"),
        ]
    )
    service_registry().register(policy)
    yield policy
    service_registry().unregister(AccessPolicy)
