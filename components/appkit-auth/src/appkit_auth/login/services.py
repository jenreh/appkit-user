"""Signs users in with their password."""

import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from typing import Protocol

from appkit_auth.hashing import verify_password
from appkit_auth.login.domain import LoginOutcome, LoginResult
from appkit_auth.login.throttle import LoginThrottle
from appkit_auth.passwords import PasswordResetType, ResetTokenIssuer
from appkit_auth.passwords.services import ResetTokenAdder
from appkit_auth.sessions import SessionIssuer
from appkit_auth.sessions.services import SessionAdder
from appkit_auth.users import User

logger = logging.getLogger(__name__)


class CredentialStore(Protocol):
    """The users and their passwords."""

    async def find_by_email(self, email: str) -> User | None: ...
    async def password_hash(self, user_id: int) -> str | None: ...


class LoginUnitOfWork(Protocol):
    """One transaction."""

    @property
    def users(self) -> CredentialStore: ...
    @property
    def sessions(self) -> SessionAdder: ...
    @property
    def reset_tokens(self) -> ResetTokenAdder: ...


class LoginService:
    """Checks passwords and creates sessions.

    Repeated failures lock an address or a client for a while.
    """

    def __init__(
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[LoginUnitOfWork]],
        throttle: LoginThrottle,
        sessions: SessionIssuer,
        reset_tokens: ResetTokenIssuer,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._throttle = throttle
        self._sessions = sessions
        self._reset_tokens = reset_tokens

    async def login(self, email: str, password: str, client: str = "") -> LoginResult:
        """Check the password and create a session.

        Args:
            email: The address as the user typed it.
            password: The password as the user typed it.
            client: Network address of the browser, "" if it is not known.
        """
        result = await self.authenticate(email, password, client)
        if result.outcome is not LoginOutcome.SUCCESS or result.user is None:
            return result
        async with self._unit_of_work() as work:
            session = await self._sessions.issue(work.sessions, result.user)
        return replace(result, session=session)

    async def authenticate(
        self, email: str, password: str, client: str = ""
    ) -> LoginResult:
        """Like ``login``, but without creating a session."""
        retry_after = await self._throttle.retry_after(email, client)
        if retry_after:
            logger.warning("Login refused for a locked key: client=%s", client)
            return LoginResult(LoginOutcome.LOCKED, retry_after=retry_after)

        user = await self._verified_user(email, password)
        if user is None:
            await self._throttle.record_failure(email, client)
            logger.warning("Login denied: wrong credentials, client=%s", client)
            return LoginResult(LoginOutcome.INVALID_CREDENTIALS)

        # Told only to someone who knows the password.
        refusal = _refusal(user)
        if refusal is not None:
            logger.warning(
                "Login denied: %s, user_id=%s client=%s", refusal, user.user_id, client
            )
            return LoginResult(refusal)

        await self._throttle.record_success(email)
        logger.info("Login succeeded: user_id=%s client=%s", user.user_id, client)
        if user.needs_password_reset:
            return await self._force_reset(user)
        return LoginResult(LoginOutcome.SUCCESS, user=user)

    async def _verified_user(self, email: str, password: str) -> User | None:
        async with self._unit_of_work() as work:
            user = await work.users.find_by_email(email)
            stored = await work.users.password_hash(user.user_id) if user else None
        # Outside of the transaction, because hashing takes about 100 ms. It
        # takes as long without a stored hash.
        return user if await verify_password(stored, password) else None

    async def _force_reset(self, user: User) -> LoginResult:
        async with self._unit_of_work() as work:
            token = await self._reset_tokens.issue(
                work.reset_tokens, user, PasswordResetType.ADMIN_FORCED
            )
        return LoginResult(
            LoginOutcome.PASSWORD_RESET_REQUIRED, user=user, reset_token=token
        )


def _refusal(user: User) -> LoginOutcome | None:
    if not user.is_active:
        return LoginOutcome.INACTIVE
    if not user.is_verified:
        return LoginOutcome.NOT_VERIFIED
    return None
