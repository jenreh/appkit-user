"""REST passkey login, ownership and browser binding."""

from collections.abc import AsyncIterator

import httpx2
import pytest
from _api import add_user, build_app, open_client, sign_in
from _passkeys import Authenticator

from appkit_auth.configuration import PasskeyConfig, get_auth_config
from appkit_auth.fastapi import passkey_router
from appkit_commons.testing import TEST_PASSWORD


@pytest.fixture
async def browser(auth_database, monkeypatch) -> AsyncIterator[httpx2.AsyncClient]:
    monkeypatch.setattr(
        get_auth_config(),
        "passkeys",
        PasskeyConfig(
            rp_id="testserver", rp_name="Test", origins=["https://testserver"]
        ),
    )
    app = build_app()
    app.include_router(passkey_router, prefix="/api")
    async with open_client(app) as client:
        yield client


async def test_profile_management_and_login(browser) -> None:
    user = await add_user()
    session = await sign_in(user)
    browser.cookies.set("reflex_session", session.token)
    device = Authenticator()
    begun = await browser.post("/api/auth/passkeys/register/options")
    assert begun.status_code == 200
    options = begun.json()
    response = await browser.post(
        "/api/auth/passkeys/register/verify",
        json={
            "request_id": options["request_id"],
            "credential": device.register(options["options"]),
            "name": "Laptop",
        },
    )
    assert response.status_code == 201
    key_id = response.json()["id"]
    assert "public_key" not in response.json()
    assert (
        await browser.patch(
            f"/api/auth/passkeys/{key_id}", json={"name": "Work laptop"}
        )
    ).status_code == 204
    assert (await browser.get("/api/auth/passkeys")).json()[0]["name"] == "Work laptop"
    await browser.post("/api/auth/logout")
    options = (await browser.post("/api/auth/passkeys/login/options")).json()
    response = await browser.post(
        "/api/auth/passkeys/login/verify",
        json={
            "request_id": options["request_id"],
            "credential": device.authenticate(options["options"]),
        },
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "HttpOnly" in response.headers["set-cookie"]
    assert (await browser.get("/api/auth/me")).status_code == 200
    assert (await browser.delete(f"/api/auth/passkeys/{key_id}")).status_code == 204
    assert (await browser.get("/api/auth/passkeys")).json() == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/passkeys", None),
        ("POST", "/passkeys/register/options", None),
        ("PATCH", "/passkeys/1", {"name": "Changed"}),
        ("DELETE", "/passkeys/1", None),
    ],
)
async def test_management_requires_current_session(
    browser, method: str, path: str, body: dict | None
) -> None:
    response = await browser.request(method, f"/api/auth{path}", json=body)
    assert response.status_code == 401


async def test_origin_check_blocks_foreign_login_and_management(browser) -> None:
    for path in ("login/options", "register/options"):
        response = await browser.post(
            f"/api/auth/passkeys/{path}", headers={"Origin": "https://evil.example"}
        )
        assert response.status_code == 403


async def test_disabled_configuration_hides_endpoints(browser, monkeypatch) -> None:
    monkeypatch.setattr(get_auth_config(), "passkeys", None)
    response = await browser.post("/api/auth/passkeys/login/options")
    assert response.status_code == 404


async def test_passkey_only_account_over_rest(browser) -> None:
    user = await add_user()
    browser.cookies.set("reflex_session", (await sign_in(user)).token)
    refused = await browser.post("/api/auth/passkeys/password/disable")
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "untested"

    device = Authenticator(synced=True)
    options = (await browser.post("/api/auth/passkeys/register/options")).json()
    await browser.post(
        "/api/auth/passkeys/register/verify",
        json={
            "request_id": options["request_id"],
            "credential": device.register(options["options"]),
            "name": "Laptop",
        },
    )
    options = (await browser.post("/api/auth/passkeys/login/options")).json()
    await browser.post(
        "/api/auth/passkeys/login/verify",
        json={
            "request_id": options["request_id"],
            "credential": device.authenticate(options["options"]),
        },
    )
    assert (
        await browser.post("/api/auth/passkeys/password/disable")
    ).status_code == 204
    assert (await browser.get("/api/auth/me")).json()["user"]["passkey_only"]
    assert (await browser.delete("/api/auth/passkeys")).status_code == 409
    assert (await browser.post("/api/auth/passkeys/review/keep")).status_code == 204
    response = await browser.post(
        "/api/auth/passkeys/password/enable",
        json={"new_password": f"{TEST_PASSWORD}-new1A!"},
    )
    assert response.status_code == 204
    assert (await browser.delete("/api/auth/passkeys")).status_code == 204


async def test_accepted_passkeys_for_the_signal_api(browser) -> None:
    assert (await browser.get("/api/auth/passkeys/accepted")).status_code == 401
    session = await sign_in(await add_user())
    browser.cookies.set("reflex_session", session.token)
    response = await browser.get("/api/auth/passkeys/accepted")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["rpId"] == "testserver"
    assert response.json()["allAcceptedCredentialIds"] == []
