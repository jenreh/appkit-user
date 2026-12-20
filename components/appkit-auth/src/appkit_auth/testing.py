"""Test helpers for packages and apps that use appkit-auth.

Register the fixtures as a pytest plugin, after the one of appkit-commons::

    pytest_plugins = ["appkit_commons.testing", "appkit_auth.testing"]
"""

import contextlib
import secrets
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from faker import Faker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth import public_path, unit_of_work
from appkit_auth.configuration import AuthConfiguration, get_auth_config
from appkit_auth.database.entities import (
    OAuthAccountEntity,
    OAuthStateEntity,
    PasswordHistoryEntity,
    PasswordResetRequestEntity,
    PasswordResetTokenEntity,
    UserEntity,
    UserSessionEntity,
)
from appkit_auth.login.repositories import login_throttle_repo
from appkit_auth.passwords.domain import PasswordResetType
from appkit_commons.registry import service_registry
from appkit_commons.security import generate_password_hash
from appkit_commons.testing import TEST_PASSWORD

# appkit-commons registers the settings of appkit-user, if that is installed.
try:
    get_auth_config()
except LookupError:
    service_registry().register(
        AuthConfiguration(server_url="http://localhost", server_port=3031)
    )


def set_public_path_prefix(monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    """Serve the app below ``prefix`` for one test ("" for the site root)."""
    monkeypatch.setattr(public_path, "_source", lambda: prefix)


@pytest.fixture
def auth_database(
    async_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> async_sessionmaker[AsyncSession]:
    """Let all services of appkit-auth work on the test database.

    Every unit of work commits or rolls back like in an app. Use the returned
    factory to prepare rows and to look at them.
    """

    @contextlib.asynccontextmanager
    async def session() -> AsyncGenerator[AsyncSession]:
        async with async_session_factory() as db, db.begin():
            yield db

    monkeypatch.setattr(unit_of_work, "get_asyncdb_session", session)
    return async_session_factory


class SessionThrottleStore:
    """Throttle store that runs the real repository on the test session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def locked_until(self, keys: list[str], now: datetime) -> datetime | None:
        return await login_throttle_repo.locked_until(self._session, keys, now)

    async def register_failure(
        self,
        key: str,
        *,
        limit: int,
        window: timedelta,
        lockout: timedelta,
        now: datetime,
    ) -> bool:
        return await login_throttle_repo.register_failure(
            self._session, key, limit=limit, window=window, lockout=lockout, now=now
        )

    async def clear(self, key: str) -> None:
        await login_throttle_repo.clear(self._session, key)


# ============================================================================
# User Entity Factories
# ============================================================================


@pytest_asyncio.fixture
async def user_factory(async_session: AsyncSession, faker_instance: Faker) -> Any:
    """Factory for creating test users."""

    async def _create_user(**kwargs: Any) -> UserEntity:
        """Create a user with optional field overrides."""
        defaults = {
            "email": faker_instance.email(),
            "name": faker_instance.name(),
            "avatar_url": faker_instance.image_url(),
            "is_verified": True,
            "is_active": True,
            "is_admin": False,
            "needs_password_reset": False,
            "roles": ["user"],
        }
        defaults.update(kwargs)

        user = UserEntity(**defaults)
        async_session.add(user)
        await async_session.flush()
        await async_session.refresh(user)
        return user

    return _create_user


@pytest_asyncio.fixture
async def user_with_password_factory(
    async_session: AsyncSession, faker_instance: Faker
) -> Any:
    """Factory for creating users with passwords."""

    async def _create_user(password: str | None = None, **kwargs: Any) -> UserEntity:
        """Create a user with a password."""
        if password is None:
            password = TEST_PASSWORD

        defaults = {
            "email": faker_instance.email(),
            "name": faker_instance.name(),
            "is_verified": True,
            "is_active": True,
        }
        defaults.update(kwargs)

        user = UserEntity(**defaults)
        user.password = password  # Use the setter to hash the password
        async_session.add(user)
        await async_session.flush()
        await async_session.refresh(user)
        return user

    return _create_user


# ============================================================================
# Session Entity Factories
# ============================================================================


@pytest_asyncio.fixture
async def session_factory(async_session: AsyncSession, user_factory: Any) -> Any:
    """Factory for creating test user sessions."""

    async def _create_session(
        user: UserEntity | None = None,
        session_id: str | None = None,
        expires_at: datetime | None = None,
        **kwargs: Any,
    ) -> UserSessionEntity:
        """Create a session for a user."""
        # Auto-create user if not provided
        if user is None:
            user = await user_factory()

        # Use naive datetime to match what SQLite stores
        if expires_at is None:
            expires_at_val = (datetime.now(UTC) + timedelta(hours=24)).replace(
                tzinfo=None
            )
        elif expires_at.tzinfo:
            expires_at_val = expires_at.replace(tzinfo=None)
        else:
            expires_at_val = expires_at

        defaults = {
            "user_id": user.id,
            "session_id": session_id or secrets.token_urlsafe(32),
            "expires_at": expires_at_val,
        }
        defaults.update(kwargs)

        session = UserSessionEntity(**defaults)
        async_session.add(session)
        await async_session.flush()
        await async_session.refresh(session)
        return session

    return _create_session


# ============================================================================
# OAuth Entity Factories
# ============================================================================


@pytest_asyncio.fixture
async def oauth_account_factory(
    async_session: AsyncSession, faker_instance: Faker
) -> Any:
    """Factory for creating OAuth accounts."""

    async def _create_oauth_account(
        user: UserEntity, provider: str = "github", **kwargs: Any
    ) -> OAuthAccountEntity:
        """Create an OAuth account for a user."""
        defaults = {
            "user_id": user.id,
            "provider": provider,
            "account_id": str(faker_instance.random_int(min=1000000, max=9999999)),
            "account_email": faker_instance.email(),
            "access_token": f"gho_{faker_instance.sha256()[:40]}",
            "refresh_token": None,
            "expires_at": datetime.now(UTC) + timedelta(hours=1),
            "token_type": "Bearer",
            "scope": "read:user user:email",
        }
        defaults.update(kwargs)

        oauth_account = OAuthAccountEntity(**defaults)
        async_session.add(oauth_account)
        await async_session.flush()
        await async_session.refresh(oauth_account)
        return oauth_account

    return _create_oauth_account


@pytest_asyncio.fixture
async def oauth_state_factory(async_session: AsyncSession) -> Any:
    """Factory for creating OAuth states."""

    async def _create_oauth_state(
        provider: str = "github",
        user: UserEntity | None = None,
        **kwargs: Any,
    ) -> OAuthStateEntity:
        """Create an OAuth state for CSRF protection."""
        expires_at = kwargs.pop("expires_at", None)
        if expires_at is None:
            expires_at = datetime.now(UTC) + timedelta(minutes=10)
        # Convert to naive datetime to match SQLite storage
        if expires_at.tzinfo:
            expires_at = expires_at.replace(tzinfo=None)

        defaults = {
            "user_id": user.id if user else None,
            "session_id": secrets.token_urlsafe(16),
            "state": secrets.token_urlsafe(32),
            "provider": provider,
            "code_verifier": secrets.token_urlsafe(32),
            "expires_at": expires_at,
        }
        defaults.update(kwargs)

        oauth_state = OAuthStateEntity(**defaults)
        async_session.add(oauth_state)
        await async_session.flush()
        await async_session.refresh(oauth_state)
        return oauth_state

    return _create_oauth_state


# ============================================================================
# Password Entity Factories
# ============================================================================


@pytest_asyncio.fixture
async def password_reset_token_factory(
    async_session: AsyncSession,
) -> Any:
    """Factory for creating password reset tokens."""

    async def _create_token(
        user: UserEntity,
        reset_type: PasswordResetType = PasswordResetType.USER_INITIATED,
        is_used: bool = False,
        expires_at: datetime | None = None,
        **kwargs: Any,
    ) -> PasswordResetTokenEntity:
        """Create a password reset token."""
        if expires_at is None:
            expires_at = datetime.now(UTC) + timedelta(hours=1)
        # Convert to naive datetime to match SQLite storage
        if expires_at.tzinfo:
            expires_at = expires_at.replace(tzinfo=None)

        defaults = {
            "user_id": user.id,
            "token": secrets.token_urlsafe(32),
            "email": user.email,
            "reset_type": reset_type,
            "is_used": is_used,
            "expires_at": expires_at,
        }
        defaults.update(kwargs)

        token = PasswordResetTokenEntity(**defaults)
        async_session.add(token)
        await async_session.flush()
        await async_session.refresh(token)
        return token

    return _create_token


@pytest_asyncio.fixture
async def password_history_factory(
    async_session: AsyncSession,
) -> Any:
    """Factory for creating password history entries."""

    async def _create_history(
        user: UserEntity,
        password: str | None = None,
        change_reason: str = "password_change",
        changed_at: datetime | None = None,
        **kwargs: Any,
    ) -> PasswordHistoryEntity:
        """Create a password history entry."""
        if password is None:
            password = TEST_PASSWORD

        password_hash = generate_password_hash(password)

        if changed_at is None:
            changed_at = datetime.now(UTC)
        # Convert to naive datetime to match SQLite storage
        if changed_at.tzinfo:
            changed_at = changed_at.replace(tzinfo=None)

        defaults = {
            "user_id": user.id,
            "password_hash": password_hash,
            "changed_at": changed_at,
            "change_reason": change_reason,
        }
        defaults.update(kwargs)

        history = PasswordHistoryEntity(**defaults)
        async_session.add(history)
        await async_session.flush()
        await async_session.refresh(history)
        return history

    return _create_history


@pytest_asyncio.fixture
async def password_reset_request_factory(
    async_session: AsyncSession, faker_instance: Faker
) -> Any:
    """Factory for creating password reset requests."""

    async def _create_request(
        email: str | None = None,
        ip_address: str | None = None,
        **kwargs: Any,
    ) -> PasswordResetRequestEntity:
        """Create a password reset request."""
        defaults = {
            "email": email or faker_instance.email(),
            "ip_address": ip_address or "192.168.1.1",
        }
        defaults.update(kwargs)

        request = PasswordResetRequestEntity(**defaults)
        async_session.add(request)
        await async_session.flush()
        await async_session.refresh(request)
        return request

    return _create_request
