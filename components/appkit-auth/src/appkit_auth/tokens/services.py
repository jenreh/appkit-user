"""Issues access tokens and renews them."""

import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Protocol

from appkit_auth.clock import Clock
from appkit_auth.sessions import (
    REFRESH_TOKEN_PREFIX,
    IssuedSession,
    SessionAdder,
    SessionIssuer,
    SessionStatus,
    SessionValidationResult,
    StoredSession,
    is_refresh_token,
)
from appkit_auth.tokens.domain import (
    AccessClaims,
    ClientPrincipal,
    InvalidAccessTokenError,
    TokenPair,
)
from appkit_auth.users import User, is_pending_approval

logger = logging.getLogger(__name__)


class AccessTokenCodec(Protocol):
    """Signs access tokens and checks them."""

    def encode(self, claims: AccessClaims, issued_at: datetime) -> str: ...

    def decode(self, token: str) -> AccessClaims:
        """Raises ``InvalidAccessTokenError`` for every unacceptable token."""
        ...

    def decode_client(self, token: str) -> ClientPrincipal:
        """Like ``decode``, for the token of a client app."""
        ...


class RefreshTokenStore(SessionAdder, Protocol):
    """The refresh tokens. They are stored like sessions."""

    async def find(self, token: str) -> StoredSession | None: ...
    async def find_by_id(
        self, session_id: int, user_id: int
    ) -> StoredSession | None: ...

    async def replace(
        self, session_id: int, old: str, new: str, expires_at: datetime
    ) -> bool:
        """Exchange the token. False if another request was faster."""
        ...

    async def remove(self, token: str) -> None: ...
    async def remove_by_id(self, session_id: int, user_id: int) -> None: ...


class TokenUnitOfWork(Protocol):
    """One transaction."""

    @property
    def sessions(self) -> RefreshTokenStore: ...


class JwtService:
    """Access tokens that are checked without a database query.

    So a revoked access token works until it expires. ``check`` also asks the
    database. The refresh token is a row in the table of the sessions, and
    everything that ends the sessions of a user ends it too.
    """

    def __init__(
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[TokenUnitOfWork]],
        codec: AccessTokenCodec,
        clock: Clock,
        *,
        access_lifetime: timedelta,
        refresh_lifetime: timedelta,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._codec = codec
        self._clock = clock
        self._access_lifetime = access_lifetime
        self._refresh_tokens = SessionIssuer(
            refresh_lifetime, clock, prefix=REFRESH_TOKEN_PREFIX
        )

    async def issue(self, user: User) -> TokenPair:
        """Sign ``user`` in. The caller has to make sure that this is allowed."""
        async with self._unit_of_work() as work:
            refresh = await self._refresh_tokens.issue(work.sessions, user)
        return self._pair(refresh)

    def verify(self, access_token: str) -> User | None:
        """The user that the token names, or None for an invalid token.

        Only the signature and the claims are checked. The user may have lost
        rights since the token was issued.
        """
        claims = self._claims(access_token)
        return claims.user if claims else None

    def verify_client(self, access_token: str) -> ClientPrincipal | None:
        """The client app that the token names, or None.

        A token of a user is no error here: the caller checks it next.
        """
        try:
            return self._codec.decode_client(access_token)
        except InvalidAccessTokenError as e:
            logger.debug("No client token: %s", e)
            return None

    async def check(self, access_token: str) -> SessionValidationResult:
        """Like ``verify``, but the database decides. It never raises."""
        claims = self._claims(access_token)
        if claims is None:
            return SessionValidationResult(SessionStatus.ABSENT)
        try:
            async with self._unit_of_work() as work:
                stored = await work.sessions.find_by_id(
                    claims.session_id, claims.user_id
                )
        except Exception as e:
            logger.warning("Session check failed: user_id=%s: %s", claims.user_id, e)
            return SessionValidationResult(SessionStatus.ERROR)
        if stored is None:
            return SessionValidationResult(SessionStatus.ABSENT)
        return stored.check(self._clock())

    async def refresh(self, refresh_token: str) -> TokenPair | None:
        """Exchange the refresh token for a new pair. Each one works once.

        Returns:
            The new tokens, or None if the token is unknown, used or expired,
            or if its user may not sign in any more.
        """
        if not is_refresh_token(refresh_token):
            return None
        async with self._unit_of_work() as work:
            stored = await work.sessions.find(refresh_token)
            user = stored.check(self._clock()).user if stored else None
            if stored is None or user is None or is_pending_approval(user):
                return None
            renewed = self._refresh_tokens.renew(stored.session_id, user)
            if not await work.sessions.replace(
                stored.session_id, refresh_token, renewed.token, renewed.expires_at
            ):
                return None
        return self._pair(renewed)

    async def revoke(self, refresh_token: str) -> None:
        """End the session of the refresh token. An unknown one is no error."""
        if is_refresh_token(refresh_token):
            async with self._unit_of_work() as work:
                await work.sessions.remove(refresh_token)

    async def end_session(self, access_token: str) -> None:
        """End the session of the access token. An invalid one is no error."""
        claims = self._claims(access_token)
        if claims is not None:
            async with self._unit_of_work() as work:
                await work.sessions.remove_by_id(claims.session_id, claims.user_id)

    def _claims(self, access_token: str) -> AccessClaims | None:
        try:
            return self._codec.decode(access_token)
        except InvalidAccessTokenError as e:
            logger.warning("Access token refused: %s", e)
            return None

    def _pair(self, refresh: IssuedSession) -> TokenPair:
        now = self._clock()
        claims = AccessClaims.of(
            refresh.user, refresh.session_id, now + self._access_lifetime
        )
        return TokenPair(
            access_token=self._codec.encode(claims, now),
            access_expires_at=claims.expires_at,
            refresh_token=refresh.token,
            refresh_expires_at=refresh.expires_at,
        )
