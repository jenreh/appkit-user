"""Another app reads from the API without a user."""

from _demo import sign_in
from fastapi.testclient import TestClient

from notes_api.roles import READ_NOTES


def _app_token(browser: TestClient, *permissions: str) -> str:
    """An administrator registers an app, which then signs in by itself."""
    sign_in(browser, "ada")
    body = {"name": "Reporting", "permissions": list(permissions)}
    app = browser.post("/api/clients", json=body).json()
    browser.cookies.clear()
    response = browser.post(
        "/api/auth/client/token",
        data={"grant_type": "client_credentials"},
        auth=(app["client_id"], app["client_secret"]),
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def test_an_app_reads_what_its_permissions_allow(browser: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_app_token(browser, READ_NOTES)}"}

    count = browser.get("/api/notes/count", headers=headers)

    assert count.status_code == 200, count.text
    assert count.json()["count"] > 0
    assert browser.get("/api/notes", headers=headers).status_code == 401


def test_an_app_without_the_permission_is_refused(browser: TestClient) -> None:
    headers = {"Authorization": f"Bearer {_app_token(browser)}"}

    assert browser.get("/api/notes/count", headers=headers).status_code == 403
