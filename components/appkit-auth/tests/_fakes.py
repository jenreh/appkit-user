"""Stand-ins for the clock, the mailer and other things outside of the app."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any


class FakeClock:
    """A clock that only moves when the test says so."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **duration: float) -> None:
        self.now += timedelta(**duration)


@dataclass
class FakeMailer:
    """Records the emails. Refuses the addresses in ``undeliverable``."""

    undeliverable: set[str] = field(default_factory=set)
    sent: list[dict[str, Any]] = field(default_factory=list)

    async def send_new_user_pending_email(self, **email: str) -> bool:
        return self._send(email)

    async def send_password_reset_email(self, **email: str) -> bool:
        return self._send(email)

    def _send(self, email: dict[str, Any]) -> bool:
        self.sent.append(email)
        return email["to_email"] not in self.undeliverable
