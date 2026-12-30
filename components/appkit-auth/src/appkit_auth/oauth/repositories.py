from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from appkit_auth.database.entities import OAuthAccountEntity, OAuthStateEntity
from appkit_auth.oauth.domain import PendingLogin, ProviderProfile, ProviderTokens
from appkit_auth.users import User
from appkit_commons.database.base_repository import BaseRepository


class OAuthStateRepository(BaseRepository[OAuthStateEntity, AsyncSession]):
    @property
    def model_class(self) -> type[OAuthStateEntity]:
        return OAuthStateEntity

    async def delete_expired(self, session: AsyncSession) -> int:
        """Clean up expired OAuth states and return count of deleted records."""
        # SQLite returns times without a zone, which Python cannot compare here.
        stmt = (
            delete(OAuthStateEntity)
            .where(OAuthStateEntity.expires_at < datetime.now(UTC))
            .execution_options(synchronize_session="fetch")
        )
        result = cast("CursorResult[Any]", await session.execute(stmt))
        await session.flush()
        return result.rowcount

    async def delete_by_session_id(self, session: AsyncSession, session_id: str) -> int:
        """Clean up OAuth states for a specific session."""
        stmt = delete(OAuthStateEntity).where(OAuthStateEntity.session_id == session_id)
        result = cast("CursorResult[Any]", await session.execute(stmt))
        await session.flush()
        return result.rowcount


oauth_state_repo = OAuthStateRepository()


class SqlOAuthStateStore:
    """The started logins in one open transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(
        self,
        state: str,
        provider: str,
        *,
        browser_id: str,
        code_verifier: str | None,
        expires_at: datetime,
    ) -> None:
        await oauth_state_repo.create(
            self._session,
            OAuthStateEntity(
                session_id=browser_id,
                state=state,
                provider=provider,
                code_verifier=code_verifier,
                expires_at=expires_at,
            ),
        )

    async def find(
        self, state: str, provider: str, now: datetime
    ) -> PendingLogin | None:
        row = (
            await self._session.execute(
                select(OAuthStateEntity).where(
                    OAuthStateEntity.state == state,
                    OAuthStateEntity.provider == provider,
                    OAuthStateEntity.expires_at > now,
                )
            )
        ).scalar_one_or_none()
        return PendingLogin(row.code_verifier) if row else None

    async def remove(self, state: str, provider: str) -> bool:
        result = await self._session.execute(
            delete(OAuthStateEntity).where(
                OAuthStateEntity.state == state, OAuthStateEntity.provider == provider
            )
        )
        return cast("CursorResult[Any]", result).rowcount == 1

    async def remove_expired(self, now: datetime) -> None:
        await self._session.execute(
            delete(OAuthStateEntity).where(OAuthStateEntity.expires_at < now)
        )

    async def remove_of_browser(self, browser_id: str) -> None:
        await oauth_state_repo.delete_by_session_id(self._session, browser_id)


class SqlOAuthAccountStore:
    """The accounts at providers in one open transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_user(self, provider: str, account_id: str) -> User | None:
        account = await self._find(provider, account_id)
        return User.model_validate(account.user) if account else None

    async def add(
        self,
        user_id: int,
        provider: str,
        profile: ProviderProfile,
        tokens: ProviderTokens,
    ) -> None:
        self._session.add(
            OAuthAccountEntity(
                user_id=user_id,
                provider=provider,
                account_id=profile.account_id,
                account_email=profile.email,
                access_token=tokens.access_token,
                refresh_token=tokens.refresh_token,
                token_type=tokens.token_type,
                scope=tokens.scope,
                expires_at=tokens.expires_at,
            )
        )
        await self._session.flush()

    async def update(
        self, provider: str, profile: ProviderProfile, tokens: ProviderTokens
    ) -> None:
        account = await self._find(provider, profile.account_id)
        if account is None:
            return
        account.access_token = tokens.access_token or account.access_token
        account.refresh_token = tokens.refresh_token
        account.account_email = profile.email or account.account_email
        account.scope = tokens.scope
        if tokens.has_expiry:
            account.expires_at = tokens.expires_at
        await self._session.flush()

    async def _find(self, provider: str, account_id: str) -> OAuthAccountEntity | None:
        result = await self._session.execute(
            select(OAuthAccountEntity)
            .where(
                OAuthAccountEntity.provider == provider,
                OAuthAccountEntity.account_id == account_id,
            )
            .options(selectinload(OAuthAccountEntity.user))
        )
        return result.scalars().first()
