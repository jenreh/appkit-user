"""Creates, checks, prolongs and ends sessions.

Every transport uses these classes: the Reflex event filter, the page guard and
the FastAPI dependencies. None of them has expiry rules of its own.
"""

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Final, Protocol

from appkit_auth.clock import Clock
from appkit_auth.sessions.domain import (
    IssuedSession,
    SessionStatus,
    SessionValidationResult,
    StoredSession,
    is_refresh_token,
)
from appkit_auth.users import User

logger = logging.getLogger(__name__)

_TOKEN_BYTES: Final = 48  # 384 bits of entropy
_ATTEMPTS: Final = 3
_FIRST_PAUSE: Final = 0.5  # seconds, doubled after each failure


class SessionReader(Protocol):
    """Looks sessions up. A ``user_id`` above 0 must match the owner."""

    async def find(self, token: str, user_id: int = 0) -> StoredSession | None: ...


class SessionAdder(Protocol):
    """Saves a new session."""

    async def add(self, user_id: int, token: str, expires_at: datetime) -> int:
        """Returns the id of the new row."""
        ...


class SessionStore(SessionReader, SessionAdder, Protocol):
    """Where the sessions are kept."""

    async def extend(self, session_id: int, expires_at: datetime) -> None: ...
    async def remove(self, token: str, user_id: int = 0) -> None: ...
    async def remove_all(self, user_id: int) -> int: ...


class ReaderUnitOfWork(Protocol):
    """One transaction that reads sessions."""

    @property
    def sessions(self) -> SessionReader: ...


class SessionUnitOfWork(Protocol):
    """One transaction."""

    @property
    def sessions(self) -> SessionStore: ...


class SessionIssuer:
    """Creates the token and the expiry of a new session.

    Login services use it to create the session in their own transaction.
    """

    def __init__(self, lifetime: timedelta, clock: Clock, prefix: str = "") -> None:
        self._lifetime = lifetime
        self._clock = clock
        self._prefix = prefix

    def expiry(self) -> datetime:
        """When a session ends that starts or is prolonged now."""
        return self._clock() + self._lifetime

    async def issue(self, sessions: SessionAdder, user: User) -> IssuedSession:
        """Create a session and save it."""
        new = self.renew(0, user)
        session_id = await sessions.add(user.user_id, new.token, new.expires_at)
        return replace(new, session_id=session_id)

    def renew(self, session_id: int, user: User) -> IssuedSession:
        """A new token and expiry for a saved session. Nothing is saved yet."""
        return IssuedSession(
            session_id=session_id,
            # URL-safe, so it survives cookie encoding.
            token=f"{self._prefix}{secrets.token_urlsafe(_TOKEN_BYTES)}",
            expires_at=self.expiry(),
            user=user,
        )


class SessionService:
    """Manages sessions.

    Each method repeats a failed transaction, because the pool may hand out
    connections that the server has closed. The last error is raised.
    """

    def __init__(
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[SessionUnitOfWork]],
        issuer: SessionIssuer,
        clock: Clock,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._issuer = issuer
        self._clock = clock

    async def create(self, user: User) -> IssuedSession:
        """Sign ``user`` in. The caller has to make sure that this is allowed."""
        return await self._transaction(
            lambda sessions: self._issuer.issue(sessions, user)
        )

    async def current_user(self, token: str, user_id: int = 0) -> User | None:
        """The user of a valid session. Users who await approval count too."""
        if not _is_session_token(token):
            return None

        async def read(sessions: SessionStore) -> User | None:
            stored = await sessions.find(token, user_id)
            return stored.check(self._clock()).user if stored else None

        return await self._transaction(read)

    async def prolong(self, token: str, user_id: int = 0) -> datetime | None:
        """Give a valid session its full lifetime again.

        Returns:
            The new expiry, or None if there is no valid session.
        """
        if not _is_session_token(token):
            return None

        async def extend(sessions: SessionStore) -> datetime | None:
            stored = await sessions.find(token, user_id)
            if stored is None or not stored.check(self._clock()).is_valid:
                return None
            expires_at = self._issuer.expiry()
            await sessions.extend(stored.session_id, expires_at)
            return expires_at

        return await self._transaction(extend)

    async def revoke(self, token: str, user_id: int = 0) -> None:
        """End one session. An unknown token is not an error."""
        if _is_session_token(token):
            await self._transaction(lambda sessions: sessions.remove(token, user_id))

    async def revoke_all(self, user_id: int) -> int:
        """End all sessions of a user and return how many there were."""
        return await self._transaction(lambda sessions: sessions.remove_all(user_id))

    async def _transaction[T](
        self, operation: Callable[[SessionStore], Awaitable[T]]
    ) -> T:
        pause = _FIRST_PAUSE
        for attempt in range(1, _ATTEMPTS):
            try:
                return await self._run(operation)
            except Exception as e:
                logger.warning(
                    "Session transaction failed (%d/%d): %s. Retry in %.1fs",
                    attempt,
                    _ATTEMPTS,
                    e,
                    pause,
                )
            await asyncio.sleep(pause)
            pause *= 2
        return await self._run(operation)

    async def _run[T](self, operation: Callable[[SessionStore], Awaitable[T]]) -> T:
        async with self._unit_of_work() as work:
            return await operation(work.sessions)


def _is_session_token(token: str) -> bool:
    return bool(token and token.strip()) and not is_refresh_token(token)


class SessionValidator:
    """Answers "is this session token still good?" without changing anything."""

    def __init__(
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[ReaderUnitOfWork]],
        clock: Clock,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def validate(
        self, session_id: str, user_id: int = 0
    ) -> SessionValidationResult:
        """Validate a session id, optionally scoped to a user.

        Never raises: an unreachable or failing database yields
        ``SessionStatus.ERROR`` so callers can fail closed.

        Args:
            session_id: The auth token identifying the session.
            user_id: Owning user id, when known, to scope the lookup.

        Returns:
            The validation result; ``user`` and ``expires_at`` are only set for
            a VALID session.
        """
        if not _is_session_token(session_id):
            return SessionValidationResult(SessionStatus.ABSENT)

        try:
            async with self._unit_of_work() as work:
                stored = await work.sessions.find(session_id, user_id)
            if stored is None:
                return SessionValidationResult(SessionStatus.ABSENT)
            return stored.check(self._clock())
        except Exception as e:
            logger.warning("Session validation failed for user_id=%s: %s", user_id, e)
            return SessionValidationResult(SessionStatus.ERROR)
