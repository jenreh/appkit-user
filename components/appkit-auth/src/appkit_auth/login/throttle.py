"""Database-backed throttle for password logins.

Password attempts are counted per normalized email and, with a higher limit,
per client address (many users can share one office address). An attempt is
counted before its password is checked, in one step with the lock check, so
parallel requests can't all get past the check. A correct password takes the
attempt back and clears the email's counter. A key that reaches its limit within
``window_minutes`` is locked for ``lockout_minutes``; a locked login is refused
before the password is checked, so it also costs no scrypt run.

The counters live in ``auth_login_throttle``, so every worker and every restart
sees the same state. Keys are stored as SHA-256 hashes, never as the email or
address. The window is fixed (it starts at the first failure of a series), not
sliding. Behind a proxy set ``trusted_proxy_hops``, or all users share the
proxy's client address.
"""

import hashlib
import math
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Protocol

from appkit_auth.clock import Clock
from appkit_auth.configuration import LoginRateLimitConfig


class ThrottleStore(Protocol):
    """Persistence behind the throttle."""

    async def count_attempt(
        self,
        key: str,
        *,
        limit: int,
        window: timedelta,
        lockout: timedelta,
        now: datetime,
    ) -> datetime | None:
        """Count an attempt. Returns the end of the lock of a locked key."""
        ...

    async def give_back(self, key: str) -> None: ...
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

    def _keys(self, email: str | None, client: str) -> list[tuple[str, int]]:
        """Throttle keys of a login with the failure limit of each."""
        keys = (
            []
            if email is None
            else [
                (
                    self._digest("email", email.strip().lower()),
                    self._config.max_attempts,
                )
            ]
        )
        if client:
            keys.append(
                (
                    self._digest("client", client),
                    self._config.max_attempts_per_client,
                )
            )
        return keys

    async def begin_attempt(self, email: str | None, client: str = "") -> int:
        """Count a login attempt before its password is checked.

        Returns:
            Seconds until a login may be tried again, 0 if it may go ahead.
            A refused attempt counts on no key.
        """
        if not self._config.enabled:
            return 0
        now = self._clock()
        window = timedelta(minutes=self._config.window_minutes)
        lockout = timedelta(minutes=self._config.lockout_minutes)
        counted: list[str] = []
        for key, limit in self._keys(email, client):
            # One transaction per key, so that no login waits for two rows.
            async with self._unit_of_work() as work:
                until = await work.throttle.count_attempt(
                    key, limit=limit, window=window, lockout=lockout, now=now
                )
            if until is not None:
                await self._give_back(counted)
                return max(1, math.ceil((until - now).total_seconds()))
            counted.append(key)
        return 0

    async def forgive(self, email: str | None, client: str = "") -> None:
        """The password was correct: clear the email, give the client its try back."""
        if not self._config.enabled:
            return
        if email is None:
            await self._give_back([key for key, _ in self._keys(None, client)])
            return
        email_key, *client_keys = [key for key, _ in self._keys(email, client)]
        async with self._unit_of_work() as work:
            await work.throttle.clear(email_key)
        await self._give_back(client_keys)

    async def _give_back(self, keys: list[str]) -> None:
        for key in keys:
            async with self._unit_of_work() as work:
                await work.throttle.give_back(key)
