"""The example exposes passkeys with the same cookie as password login."""

from _demo import sign_in
from fastapi.testclient import TestClient

ORIGIN = {"Origin": "http://localhost:8000"}


def test_passkey_login_can_start_without_a_session(browser: TestClient) -> None:
    response = browser.post("/api/auth/passkeys/login/options", headers=ORIGIN)

    assert response.status_code == 200, response.text
    assert response.json()["options"]["rpId"] == "localhost"
    assert response.json()["request_id"]


def test_profile_passkeys_need_a_session(browser: TestClient) -> None:
    assert browser.get("/api/auth/passkeys").status_code == 401
    response = browser.post("/api/auth/passkeys/register/options", headers=ORIGIN)
    assert response.status_code == 401


def test_signed_in_user_can_start_adding_a_passkey(browser: TestClient) -> None:
    sign_in(browser, "erin")

    assert browser.get("/api/auth/passkeys").json() == []
    response = browser.post("/api/auth/passkeys/register/options", headers=ORIGIN)

    assert response.status_code == 200, response.text
    options = response.json()["options"]
    assert options["rp"] == {"id": "localhost", "name": "Team notes"}
    assert options["user"]["name"] == "erin@example.com"
    assert options["authenticatorSelection"]["residentKey"] == "required"


def test_passkeys_refuse_another_origin(browser: TestClient) -> None:
    response = browser.post(
        "/api/auth/passkeys/login/options", headers={"Origin": "https://other.example"}
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "origin_refused"


def test_loopback_address_redirects_to_localhost(browser: TestClient) -> None:
    """Browsers refuse passkeys of `localhost` on a page from 127.0.0.1."""
    response = browser.get("http://127.0.0.1:8000/?a=1", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "http://localhost:8000/?a=1"
