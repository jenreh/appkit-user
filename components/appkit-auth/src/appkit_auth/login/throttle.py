"""Database-backed throttle for password logins.

Failed password attempts are counted per normalized email and, with a higher
limit, per client address (many users can share one office address). A key that
reaches its limit within ``window_minutes`` is locked for ``lockout_minutes``; a
locked login is refused before the password is checked, so it also costs no
scrypt run. A successful login clears the email's counter.

The counters live in ``auth_login_throttle``, so every worker and every restart
sees the same state. Keys are stored as SHA-256 hashes, never as the email or
address. The window is fixed (it starts at the first failure of a series), not
sliding. Behind a proxy set ``trusted_proxy_hops``, or all users share the
proxy's client address.
"""

import hashlib
import logging
import math
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Protocol

from appkit_auth.clock import Clock
from appkit_auth.configuration import LoginRateLimitConfig

logger = logging.getLogger(__name__)


class ThrottleStore(Protocol):
    """Persistence behind the throttle."""

    async def locked_until(self, keys: list[str], now: datetime) -> datetime | None: ...

    async def register_failure(
        self,
        key: str,
        *,
        limit: int,
        window: timedelta,
        lockout: timedelta,
        now: datetime,
    ) -> bool: ...

    async def clear(self, key: str) -> None: ...


class ThrottleUnitOfWork(Protocol):
    """One transaction."""

    @property
    def throttle(self) -> ThrottleStore: ...


class LoginThrottle:
    """Counts failed logins and reports how long a key stays locked."""

    def __init__(
        self,
        config: LoginRateLimitConfig,
        unit_of_work: Callable[[], AbstractAsyncContextManager[ThrottleUnitOfWork]],
        clock: Clock,
    ) -> None:
        self._config = config
        self._unit_of_work = unit_of_work
        self._clock = clock

    @staticmethod
    def _digest(kind: str, value: str) -> str:
        return hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()

    def _keys(self, email: str, client: str) -> list[tuple[str, int]]:
        """Throttle keys of a login with the failure limit of each."""
        keys = [
            (self._digest("email", email.strip().lower()), self._config.max_attempts)
        ]
        if client:
            keys.append(
                (
                    self._digest("client", client),
                    self._config.max_attempts_per_client,
                )
            )
        return keys

    async def retry_after(self, email: str, client: str = "") -> int:
        """Seconds until a login may be tried again; 0 when it may be tried now."""
        if not self._config.enabled:
            return 0
        now = self._clock()
        keys = [key for key, _ in self._keys(email, client)]
        async with self._unit_of_work() as work:
            until = await work.throttle.locked_until(keys, now)
        if until is None:
            return 0
        return max(0, math.ceil((until - now).total_seconds()))

    async def record_failure(self, email: str, client: str = "") -> None:
        """Count one failed password attempt; lock a key that reached its limit."""
        if not self._config.enabled:
            return
        now = self._clock()
        window = timedelta(minutes=self._config.window_minutes)
        lockout = timedelta(minutes=self._config.lockout_minutes)
        for key, limit in self._keys(email, client):
            # One transaction per key, so that no login waits for two rows.
            async with self._unit_of_work() as work:
                locked = await work.throttle.register_failure(
                    key, limit=limit, window=window, lockout=lockout, now=now
                )
            if locked:
                logger.warning(
                    "Login locked for key %.12s after repeated failures", key
                )

    async def record_success(self, email: str) -> None:
        """Forget the failed attempts of ``email``."""
        if not self._config.enabled:
            return
        async with self._unit_of_work() as work:
            await work.throttle.clear(self._keys(email, "")[0][0])
