"""The password of the demo users."""

import asyncio

from fastapi.testclient import TestClient

from appkit_auth.passwords.policy import broken_rules
from notes_api.seed import DEMO_PASSWORD, main


def test_demo_password_meets_the_rules() -> None:
    assert not broken_rules(DEMO_PASSWORD)


def test_demo_users_sign_in_with_the_demo_password(browser: TestClient) -> None:
    """Users from an earlier run with another password get the demo password."""
    asyncio.run(main())

    body = {"email": "erin@example.com", "password": DEMO_PASSWORD}
    response = browser.post("/api/auth/login", json=body)

    assert response.status_code == 200, response.text
