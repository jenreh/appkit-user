"""Signs users in with an identity provider."""

import asyncio
import logging
import secrets
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Any, Protocol

from appkit_auth.clock import Clock
from appkit_auth.oauth.domain import (
    AccountExistsError,
    AccountInactiveError,
    EmailNotConfirmedError,
    InvalidStateError,
    LoginRequest,
    OAuthLogin,
    PendingLogin,
    ProviderAnswerError,
    ProviderProfile,
    ProviderTokens,
    UnsupportedProviderError,
)
from appkit_auth.sessions import SessionIssuer
from appkit_auth.sessions.services import SessionAdder
from appkit_auth.users import EmailAlreadyUsedError, User, is_pending_approval

logger = logging.getLogger(__name__)


class ProviderClient(Protocol):
    """Talks to the identity providers. The calls block.

    A ``ValueError`` means that an answer of the provider can't be used.
    """

    def enabled_providers(self) -> list[str]: ...
    def get_auth_url(self, provider: str) -> tuple[str, str, str | None]: ...
    def exchange_code_for_token(
        self, provider: str, code: str, state: str, code_verifier: str | None = None
    ) -> dict[str, Any]: ...
    def get_user_info(self, provider: str, token: dict[str, Any]) -> dict[str, Any]: ...


class OAuthStateStore(Protocol):
    """The logins that were started."""

    async def add(
        self,
        state: str,
        provider: str,
        *,
        browser_id: str,
        code_verifier: str | None,
        expires_at: datetime,
    ) -> None: ...
    async def find(
        self, state: str, provider: str, now: datetime
    ) -> PendingLogin | None: ...

    async def remove(self, state: str, provider: str) -> bool:
        """False if another request was faster."""
        ...

    async def remove_expired(self, now: datetime) -> None: ...
    async def remove_of_browser(self, browser_id: str) -> None: ...


class OAuthAccountStore(Protocol):
    """Which account at a provider belongs to which user."""

    async def find_user(self, provider: str, account_id: str) -> User | None: ...
    async def add(
        self,
        user_id: int,
        provider: str,
        profile: ProviderProfile,
        tokens: ProviderTokens,
    ) -> None: ...
    async def update(
        self, provider: str, profile: ProviderProfile, tokens: ProviderTokens
    ) -> None: ...


class OAuthUserStore(Protocol):
    """The users. ``save`` raises ``EmailAlreadyUsedError``."""

    async def find_by_email(self, email: str) -> User | None: ...
    async def add(self, user: User, password_hash: str | None = None) -> User: ...
    async def save(self, user: User) -> User: ...
    async def record_login(self, user_id: int, at: datetime) -> None: ...


class OAuthUnitOfWork(Protocol):
    """One transaction."""

    @property
    def users(self) -> OAuthUserStore: ...
    @property
    def sessions(self) -> SessionAdder: ...
    @property
    def oauth_accounts(self) -> OAuthAccountStore: ...
    @property
    def oauth_states(self) -> OAuthStateStore: ...


class PendingUserNotifier(Protocol):
    """Tells the administrators about a user who awaits approval."""

    def schedule(self, user: User) -> None: ...


class OAuthLoginService:
    """Starts logins at a provider and finishes them.

    Every refusal is an ``OAuthLoginError``.
    """

    def __init__(  # noqa: PLR0913 - all of them are dependencies
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[OAuthUnitOfWork]],
        client: ProviderClient,
        sessions: SessionIssuer,
        clock: Clock,
        *,
        notifier: PendingUserNotifier,
        require_approval: bool,
        state_lifetime: timedelta,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._client = client
        self._sessions = sessions
        self._clock = clock
        self._notifier = notifier
        self._require_approval = require_approval
        self._state_lifetime = state_lifetime

    def enabled_providers(self) -> list[str]:
        """Names of the configured providers."""
        return self._client.enabled_providers()

    async def begin(self, provider: str, browser_id: str = "") -> LoginRequest:
        """Start a login.

        The caller has to keep the state in the browser, for example in a
        cookie, and to give it back to ``complete``.

        Args:
            provider: Name of the provider.
            browser_id: Names the browser, if it has a name. A new login then
                replaces an unfinished one of the same browser.
        """
        if provider not in self._client.enabled_providers():
            raise UnsupportedProviderError
        url, state, code_verifier = self._client.get_auth_url(provider)
        now = self._clock()
        async with self._unit_of_work() as work:
            await work.oauth_states.remove_expired(now)
            if browser_id:
                await work.oauth_states.remove_of_browser(browser_id)
            await work.oauth_states.add(
                state,
                provider,
                browser_id=browser_id or state,
                code_verifier=code_verifier,
                expires_at=now + self._state_lifetime,
            )
        return LoginRequest(url, state)

    async def complete(
        self, provider: str, code: str, state: str, expected_state: str
    ) -> OAuthLogin:
        """Finish a login with the answer of the provider.

        Args:
            provider: Name of the provider.
            code: The code from the callback URL.
            state: The state from the callback URL.
            expected_state: The state that ``begin`` returned to this browser.
                Without this check an attacker could log somebody into the
                attacker's account.
        """
        if not expected_state or not secrets.compare_digest(
            expected_state.encode(), state.encode()
        ):
            logger.warning("OAuth state of another browser: provider=%s", provider)
            raise InvalidStateError
        async with self._unit_of_work() as work:
            pending = await work.oauth_states.find(state, provider, self._clock())
        if pending is None:
            raise InvalidStateError

        profile, tokens = await self._ask_provider(provider, code, state, pending)

        async with self._unit_of_work() as work:
            if not await work.oauth_states.remove(state, provider):
                raise InvalidStateError
            user, created = await self._resolve_user(work, provider, profile, tokens)
            await work.users.record_login(user.user_id, self._clock())
            session = await self._sessions.issue(work.sessions, user)
        # Only now the new user is committed.
        if created and is_pending_approval(user):
            logger.info("New user_id=%s awaits admin approval", user.user_id)
            self._notifier.schedule(user)
        logger.info("OAuth login: user_id=%s provider=%s", user.user_id, provider)
        return OAuthLogin(session, created)

    async def _ask_provider(
        self, provider: str, code: str, state: str, pending: PendingLogin
    ) -> tuple[ProviderProfile, ProviderTokens]:
        """Two blocking requests, so they run on a worker thread."""
        try:
            token = await asyncio.to_thread(
                self._client.exchange_code_for_token,
                provider,
                code,
                state,
                pending.code_verifier,
            )
            info = await asyncio.to_thread(self._client.get_user_info, provider, token)
        except ValueError as error:
            # The text may hold what the provider sent, so it is not shown.
            logger.warning("Unusable answer of %s: %s", provider, error)
            raise ProviderAnswerError from error
        return (
            ProviderProfile.from_user_info(info),
            ProviderTokens.from_response(token, self._clock()),
        )

    async def _resolve_user(
        self,
        work: OAuthUnitOfWork,
        provider: str,
        profile: ProviderProfile,
        tokens: ProviderTokens,
    ) -> tuple[User, bool]:
        """Find or create the user, and tell whether it is new."""
        linked = await work.oauth_accounts.find_user(provider, profile.account_id)
        if linked is not None:
            user = await self._refresh(work, linked, profile)
            await work.oauth_accounts.update(provider, profile, tokens)
            return user, False

        if not profile.email_verified:
            raise EmailNotConfirmedError
        known = await work.users.find_by_email(profile.email)
        if known is None:
            user = await work.users.add(
                profile.new_user(require_approval=self._require_approval)
            )
        elif not profile.email_linkable:
            raise AccountExistsError
        else:
            user = await self._refresh(work, known, profile)
        await work.oauth_accounts.add(user.user_id, provider, profile, tokens)
        return user, known is None

    @staticmethod
    async def _refresh(
        work: OAuthUnitOfWork, user: User, profile: ProviderProfile
    ) -> User:
        if not user.is_active:
            raise AccountInactiveError
        try:
            return await work.users.save(profile.refresh(user))
        except EmailAlreadyUsedError as error:
            raise AccountExistsError from error
