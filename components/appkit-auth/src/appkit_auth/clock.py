"""The current time, as a dependency that tests can replace."""

from collections.abc import Callable
from datetime import UTC, datetime

type Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """The current time with time zone."""
    return datetime.now(UTC)
