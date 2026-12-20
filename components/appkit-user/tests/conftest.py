"""Package-specific fixtures for appkit-user tests."""

from collections.abc import Iterator
from unittest.mock import patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.configuration import LoginRateLimitConfig
from appkit_auth.login.throttle import LoginThrottle
from appkit_auth.testing import SessionThrottleStore


@pytest.fixture(autouse=True)
def login_throttle(async_session: AsyncSession) -> Iterator[LoginThrottle]:
    """Give every test its own login throttle instead of the configured one."""
    throttle = LoginThrottle(
        LoginRateLimitConfig(), store=SessionThrottleStore(async_session)
    )
    with patch(
        "appkit_user.authentication.states.get_login_throttle",
        return_value=throttle,
    ):
        yield throttle
