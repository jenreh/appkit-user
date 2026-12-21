"""Signs the demo users in."""

from typing import Final

from fastapi.testclient import TestClient

PASSWORD: Final = "Only-for-tests-1"  # noqa: S105  betterleaks:allow


def sign_in(browser: TestClient, name: str) -> None:
    body = {"email": f"{name}@example.com", "password": PASSWORD}
    response = browser.post("/api/auth/login", json=body)
    assert response.status_code == 200, response.text
