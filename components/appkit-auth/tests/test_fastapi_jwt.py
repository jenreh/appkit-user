"""Tests for JWT access tokens over HTTP."""

import httpx2
import pytest
from _api import COOKIE, add_user, bearer, build_app, error_code, sign_in
from fastapi import FastAPI

from appkit_auth.configuration import JwtConfig
from appkit_auth.fastapi import jwt_router
from appkit_auth.users import User, UserUpdate
from appkit_auth.wiring import get_auth_config, get_user_service
from appkit_commons.testing import TEST_PASSWORD

_FORM = {"username": "ada@example.com", "password": TEST_PASSWORD}


@pytest.fixture(autouse=True)
def jwt_config(monkeypatch: pytest.MonkeyPatch) -> JwtConfig:
    config = JwtConfig.model_validate({"signing_key": "a" * 32, "audience": "api"})
    monkeypatch.setattr(get_auth_config(), "jwt", config)
    return config


async def _tokens(client: httpx2.AsyncClient) -> dict:
    response = await client.post("/api/auth/jwt/token", data=_FORM)
    assert response.status_code == 200, response.text
    return response.json()


async def _refresh(client: httpx2.AsyncClient, token: str) -> httpx2.Response:
    return await client.post("/api/auth/jwt/refresh", json={"refresh_token": token})


@pytest.fixture
async def user(client: httpx2.AsyncClient) -> User:  # noqa: ARG001
    return await add_user(roles=["editor"])


@pytest.mark.usefixtures("user")
class TestToken:
    async def test_signs_in(self, client: httpx2.AsyncClient) -> None:
        response = await client.post("/api/auth/jwt/token", data=_FORM)

        assert response.headers["cache-control"] == "no-store"
        assert "set-cookie" not in response.headers
        body = response.json()
        assert body["token_type"] == "bearer"
        assert body["expires_in"] == pytest.approx(5 * 60, abs=5)
        assert body["refresh_expires_in"] == pytest.approx(14 * 86400, abs=5)
        things = await client.get("/editors", headers=bearer(body["access_token"]))
        assert things.status_code == 200

    async def test_follows_the_rules_of_the_login(
        self, client: httpx2.AsyncClient
    ) -> None:
        await add_user("reset@x.de", needs_password_reset=True)

        wrong = await client.post(
            "/api/auth/jwt/token", data=_FORM | {"password": "wrong"}
        )
        reset = await client.post(
            "/api/auth/jwt/token", data=_FORM | {"username": "reset@x.de"}
        )

        assert wrong.status_code == 401
        assert error_code(wrong) == "invalid_credentials"
        assert reset.json()["detail"]["reset_token"]


@pytest.mark.usefixtures("user")
class TestRefresh:
    async def test_works_once(self, client: httpx2.AsyncClient) -> None:
        tokens = await _tokens(client)

        first = await _refresh(client, tokens["refresh_token"])
        second = await _refresh(client, tokens["refresh_token"])

        assert first.status_code == 200
        assert set(first.json()) == set(tokens)
        assert second.status_code == 401
        assert error_code(second) == "invalid_refresh_token"

    async def test_revoke(self, client: httpx2.AsyncClient) -> None:
        tokens = await _tokens(client)
        body = {"refresh_token": tokens["refresh_token"]}

        for _ in range(2):
            response = await client.post("/api/auth/jwt/revoke", json=body)
            assert response.status_code == 204

        refused = await _refresh(client, tokens["refresh_token"])
        assert refused.status_code == 401

    async def test_refresh_token_opens_nothing(
        self, client: httpx2.AsyncClient
    ) -> None:
        token = (await _tokens(client))["refresh_token"]

        header = await client.get("/things", headers=bearer(token))
        client.cookies.set(COOKIE, token)
        cookie = await client.get("/things")

        assert header.status_code == cookie.status_code == 401

    async def test_access_token_is_no_cookie(self, client: httpx2.AsyncClient) -> None:
        client.cookies.set(COOKIE, (await _tokens(client))["access_token"])

        assert (await client.get("/things")).status_code == 401


class TestAccess:
    async def test_revoked_session(
        self, client: httpx2.AsyncClient, user: User
    ) -> None:
        """Only the routes that ask the database notice it at once."""
        await get_user_service().update(user.user_id, UserUpdate(is_admin=True))
        headers = bearer((await _tokens(client))["access_token"])
        assert (await client.get("/admin", headers=headers)).status_code == 200

        await get_user_service().update(user.user_id, UserUpdate(is_admin=False))

        statuses = {
            path: (await client.get(path, headers=headers)).status_code
            for path in ("/admin", "/api/users", "/session", "/things", "/editors")
        }
        assert statuses == {
            "/admin": 401,
            "/api/users": 401,
            "/session": 401,
            "/things": 200,
            "/editors": 200,
        }

    async def test_logout(self, client: httpx2.AsyncClient, user: User) -> None:
        other = await sign_in(user)
        tokens = await _tokens(client)
        headers = bearer(tokens["access_token"])

        response = await client.post("/api/auth/logout", headers=headers)

        assert response.status_code == 204
        refused = await _refresh(client, tokens["refresh_token"])
        assert refused.status_code == 401
        kept = await client.get("/things", headers=bearer(other.token))
        assert kept.status_code == 200

    @pytest.mark.usefixtures("user")
    async def test_prolong_is_for_sessions(self, client: httpx2.AsyncClient) -> None:
        headers = bearer((await _tokens(client))["access_token"])

        response = await client.post("/api/auth/session/prolong", headers=headers)

        assert response.status_code == 400
        assert error_code(response) == "use_refresh"

    @pytest.mark.usefixtures("user")
    async def test_password_change(self, client: httpx2.AsyncClient) -> None:
        tokens = await _tokens(client)
        headers = bearer(tokens["access_token"])
        body = {"current_password": TEST_PASSWORD, "new_password": "Another-Passw0rd!"}

        first = await client.post(
            "/api/auth/password/change", json=body, headers=headers
        )
        # The first change has ended the session.
        second = await client.post(
            "/api/auth/password/change", json=body, headers=headers
        )

        assert first.status_code == 204
        assert second.status_code == 401
        refused = await _refresh(client, tokens["refresh_token"])
        assert refused.status_code == 401

    async def test_forged_token(self, client: httpx2.AsyncClient) -> None:
        for path in ("/things", "/session", "/admin"):
            response = await client.get(path, headers=bearer("a.b.c"))
            assert response.status_code == 401
            assert response.headers["www-authenticate"] == "Bearer"


class TestWithoutConfiguration:
    @pytest.mark.usefixtures("user")
    async def test_tokens_are_refused(
        self, client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        headers = bearer((await _tokens(client))["access_token"])
        monkeypatch.setattr(get_auth_config(), "jwt", None)

        for path in ("/things", "/session", "/admin"):
            assert (await client.get(path, headers=headers)).status_code == 401
        logout = await client.post("/api/auth/logout", headers=headers)
        assert logout.status_code == 204

    async def test_app_does_not_start(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(get_auth_config(), "jwt", None)

        with pytest.raises(RuntimeError, match=r"authentication\.jwt"):
            async with _started(build_app()):
                pass


async def test_app_does_not_start_with_an_unusable_key(
    jwt_config: JwtConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    short = JwtConfig.model_validate({"signing_key": "short", "audience": "api"})
    monkeypatch.setattr(jwt_config, "signing_key", short.signing_key)

    with pytest.raises(ValueError, match="JWT key"):
        async with _started(build_app()):
            pass


async def test_app_starts() -> None:
    app = FastAPI()
    app.include_router(jwt_router)

    async with _started(app):
        pass


def _started(app: FastAPI):  # noqa: ANN202
    return app.router.lifespan_context(app)
