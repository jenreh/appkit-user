"""Tests for client apps over HTTP."""

from typing import Any

import httpx2
import pytest
from _api import (
    COOKIE,
    add_user,
    bearer,
    build_app,
    error_code,
    open_client,
    sign_in,
)

from appkit_auth.access import AccessPolicy
from appkit_auth.configuration import JwtConfig
from appkit_auth.fastapi import client_token_router
from appkit_auth.wiring import get_auth_config
from appkit_commons.testing import TEST_PASSWORD

_TOKEN = "/api/auth/client/token"
_GRANT = {"grant_type": "client_credentials"}


@pytest.fixture(autouse=True)
def jwt_config(monkeypatch: pytest.MonkeyPatch) -> None:
    config = JwtConfig.model_validate({"signing_key": "a" * 32, "audience": "api"})
    monkeypatch.setattr(get_auth_config(), "jwt", config)


@pytest.fixture
async def admin(client: httpx2.AsyncClient, policy: AccessPolicy) -> dict[str, str]:
    """The header of an administrator."""
    user = await add_user("root@example.com", is_admin=True)
    return bearer((await sign_in(user)).token)


async def _register(
    client: httpx2.AsyncClient,
    admin: dict[str, str],
    *permissions: str,
) -> dict[str, Any]:
    body = {"name": "Billing", "permissions": list(permissions)}
    response = await client.post("/api/clients", json=body, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


async def _app_token(client: httpx2.AsyncClient, app: dict[str, Any]) -> str:
    response = await client.post(
        _TOKEN, data=_GRANT, auth=(app["client_id"], app["client_secret"])
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


class TestToken:
    async def test_signs_in_with_basic_and_with_the_form(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        app = await _register(client, admin, "report:read")
        login = {key: app[key] for key in ("client_id", "client_secret")}

        basic = await client.post(_TOKEN, data=_GRANT, auth=tuple(login.values()))
        form = await client.post(_TOKEN, data=_GRANT | login)

        for response in (basic, form):
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            body = response.json()
            assert body["token_type"] == "bearer"
            assert body["scope"] == "report:read"
            assert body["expires_in"] == pytest.approx(5 * 60, abs=5)
            assert "refresh_token" not in body

    @pytest.mark.parametrize(
        ("form", "status", "error"),
        [
            ({"client_secret": "cs_wrong"}, 401, "invalid_client"),
            ({"grant_type": "password"}, 400, "unsupported_grant_type"),
            ({"grant_type": ""}, 400, "invalid_request"),
            ({"scope": "report:read"}, 400, "invalid_scope"),
        ],
    )
    async def test_answers_as_rfc_6749(
        self,
        client: httpx2.AsyncClient,
        admin: dict[str, str],
        form: dict[str, str],
        status: int,
        error: str,
    ) -> None:
        app = await _register(client, admin)
        data = _GRANT | {k: app[k] for k in ("client_id", "client_secret")} | form

        response = await client.post(_TOKEN, data=data)

        assert response.status_code == status
        assert response.json() == {"error": error}

    async def test_refuses_two_ways_at_once(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        app = await _register(client, admin)
        login = (app["client_id"], app["client_secret"])

        response = await client.post(
            _TOKEN, data=_GRANT | {"client_secret": login[1]}, auth=login
        )

        assert response.json() == {"error": "invalid_request"}

    @pytest.mark.parametrize("header", ["Basic ???", "Basic /w==", "Bearer x"])
    async def test_refuses_an_unusable_header(
        self, client: httpx2.AsyncClient, admin: dict[str, str], header: str
    ) -> None:
        response = await client.post(
            _TOKEN, data=_GRANT, headers={"Authorization": header}
        )

        assert response.status_code == 401
        assert response.headers["www-authenticate"].startswith("Basic")

    async def test_locks_after_repeated_failures(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        app = await _register(client, admin)
        wrong = (app["client_id"], "cs_wrong")
        for _ in range(get_auth_config().login_rate_limit.max_attempts):
            await client.post(_TOKEN, data=_GRANT, auth=wrong)

        response = await client.post(_TOKEN, data=_GRANT, auth=wrong)

        assert response.status_code == 429
        assert int(response.headers["retry-after"]) > 0

    async def test_stops_the_start_without_jwt_settings(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(get_auth_config(), "jwt", None)

        with pytest.raises(RuntimeError, match="jwt"):
            async with client_token_router.lifespan_context(None):
                pass


class TestRoutes:
    async def test_app_with_the_permission(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        app = await _register(client, admin, "report:read")
        headers = bearer(await _app_token(client, app))

        for path in ("/apps", "/either"):
            response = await client.get(path, headers=headers)
            assert response.json() == {"client_id": app["client_id"]}

    async def test_app_without_the_permission(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        app = await _register(client, admin)
        headers = bearer(await _app_token(client, app))

        for path in ("/apps", "/either"):
            response = await client.get(path, headers=headers)
            assert response.status_code == 403
            assert error_code(response) == "permission_denied"

    async def test_an_app_is_no_user(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        app = await _register(client, admin, "report:read")
        headers = bearer(await _app_token(client, app))

        for path in (
            "/things",
            "/session",
            "/admin",
            "/editors",
            "/reports",
            "/api/auth/me",
            "/api/users",
            "/api/clients",
        ):
            response = await client.get(path, headers=headers)
            assert response.status_code == 401, path

    async def test_a_user_is_no_app(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        editor = await add_user("ed@example.com", roles=["editor"])
        session = (await sign_in(editor)).token
        login = {"username": editor.email, "password": TEST_PASSWORD}
        jwt = await client.post("/api/auth/jwt/token", data=login)

        for token in (session, jwt.json()["access_token"]):
            assert (await client.get("/apps", headers=bearer(token))).status_code == 401
            either = await client.get("/either", headers=bearer(token))
            assert either.json() == {"email": editor.email}

    async def test_users_without_the_permission_or_a_session(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        guest = await add_user("guest@example.com", roles=["guest"])
        headers = bearer((await sign_in(guest)).token)

        assert (await client.get("/either", headers=headers)).status_code == 403
        assert (await client.get("/either")).status_code == 401

    async def test_a_foreign_page_can_not_write_with_the_cookie(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        editor = await add_user("ed@example.com", roles=["editor"])
        async with open_client(build_app()) as browser:
            browser.cookies.set(COOKIE, (await sign_in(editor)).token)
            response = await browser.post(
                "/either", headers={"Origin": "https://evil.example"}
            )

        assert response.status_code == 403


class TestManagement:
    async def test_shows_the_secret_only_once(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        app = await _register(client, admin)
        path = f"/api/clients/{app['client_id']}"

        shown = (await client.get(path, headers=admin)).json()
        listed = (await client.get("/api/clients", headers=admin)).json()

        assert "client_secret" not in shown
        assert listed == [shown]

    async def test_changes_rotates_and_deletes(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        app = await _register(client, admin)
        path = f"/api/clients/{app['client_id']}"

        changed = await client.patch(
            path, json={"permissions": ["report:read"]}, headers=admin
        )
        rotated = await client.post(f"{path}/secret", headers=admin)
        permissions = await client.get("/api/permissions", headers=admin)

        assert changed.json()["permissions"] == ["report:read"]
        assert rotated.json()["client_secret"] != app["client_secret"]
        assert permissions.json() == ["report:read"]
        assert await _app_token(client, rotated.json())
        assert (await client.delete(path, headers=admin)).status_code == 204
        assert error_code(await client.get(path, headers=admin)) == "client_not_found"

    async def test_refuses_undeclared_permissions(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        response = await client.post(
            "/api/clients",
            json={"name": "x", "permissions": ["a:b"]},
            headers=admin,
        )

        assert response.status_code == 422
        assert error_code(response) == "unknown_permission"

    async def test_is_only_for_administrators(
        self, client: httpx2.AsyncClient, admin: dict[str, str]
    ) -> None:
        user = await add_user("bob@example.com")
        headers = bearer((await sign_in(user)).token)

        assert (await client.get("/api/clients", headers=headers)).status_code == 403
        assert (await client.get("/api/clients")).status_code == 401
