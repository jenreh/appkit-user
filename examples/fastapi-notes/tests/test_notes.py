"""What each demo user may do, through the same requests as the frontend."""

import pytest
from _demo import PASSWORD, sign_in
from fastapi.testclient import TestClient


def _code(response) -> str:
    return response.json()["detail"]["code"]


def _note_of(browser: TestClient, author: str) -> int:
    notes = browser.get("/api/notes").json()
    return next(n["note_id"] for n in notes if n["author"] == author)


def test_frontend_is_public(browser: TestClient) -> None:
    assert "<title>Team notes</title>" in browser.get("/").text
    assert browser.get("/app.js").status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/notes"), ("POST", "/api/notes"), ("DELETE", "/api/notes/1")],
)
def test_notes_need_a_login(browser: TestClient, method: str, path: str) -> None:
    response = browser.request(method, path, json={"text": "Hello"})

    assert response.status_code == 401
    assert _code(response) == "not_authenticated"


def test_viewer_reads_but_does_not_write(browser: TestClient) -> None:
    sign_in(browser, "vic")

    notes = browser.get("/api/notes").json()
    refused = browser.post("/api/notes", json={"text": "Hello"})

    assert len(notes) == 3
    assert not any(note["can_delete"] for note in notes)
    assert (refused.status_code, _code(refused)) == (403, "permission_denied")


def test_editor_deletes_only_own_notes(browser: TestClient) -> None:
    sign_in(browser, "erin")
    created = browser.post("/api/notes", json={"text": " Hello "})

    own = browser.delete(f"/api/notes/{created.json()['note_id']}")
    foreign = browser.delete(f"/api/notes/{_note_of(browser, 'Ada Admin')}")
    missing = browser.delete("/api/notes/999")

    assert created.status_code == 201
    assert created.json()["text"] == "Hello"
    assert own.status_code == 204
    assert (foreign.status_code, _code(foreign)) == (403, "not_your_note")
    assert (missing.status_code, _code(missing)) == (404, "note_not_found")


def test_empty_note_is_refused(browser: TestClient) -> None:
    sign_in(browser, "erin")
    assert browser.post("/api/notes", json={"text": "  "}).status_code == 422


def test_administrator_lets_a_new_user_in(browser: TestClient) -> None:
    body = {"email": "nora@example.com", "password": PASSWORD}
    waiting = browser.post("/api/auth/login", json=body)

    sign_in(browser, "ada")
    users = {u["email"]: u["user_id"] for u in browser.get("/api/users").json()}
    browser.post(f"/api/users/{users['nora@example.com']}/approve")

    assert (waiting.status_code, _code(waiting)) == (403, "not_verified")
    sign_in(browser, "nora")


def test_only_administrators_see_the_users(browser: TestClient) -> None:
    sign_in(browser, "erin")
    assert browser.get("/api/users").status_code == 403


def test_notes_of_a_deleted_user_are_gone(browser: TestClient) -> None:
    """Otherwise the next user with the same id would own them."""
    sign_in(browser, "ada")
    users = {u["email"]: u["user_id"] for u in browser.get("/api/users").json()}

    browser.delete(f"/api/users/{users['erin@example.com']}")

    authors = {note["author"] for note in browser.get("/api/notes").json()}
    assert authors == {"Ada Admin"}


def test_logout_ends_the_session(browser: TestClient) -> None:
    sign_in(browser, "erin")
    browser.post("/api/auth/logout")
    assert browser.get("/api/notes").status_code == 401
