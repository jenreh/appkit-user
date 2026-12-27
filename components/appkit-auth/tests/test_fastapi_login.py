"""Tests for signing in and out over HTTP."""

from datetime import UTC, datetime

import httpx2
import pytest
from _api import COOKIE, HOST, add_user, bearer, error_code, sign_in

from appkit_auth.access import AccessPolicy
from appkit_auth.configuration import LoginRateLimitConfig
from appkit_auth.wiring import get_auth_config, get_session_service
from appkit_commons.testing import TEST_PASSWORD

_FOREIGN = {"Origin": "https://evil.example"}
_CREDENTIALS = {"email": "ada@example.com", "password": TEST_PASSWORD}


def _seconds_until(timestamp: str) -> float:
    return (datetime.fromisoformat(timestamp) - datetime.now(UTC)).total_seconds()


class TestLogin:
    async def test_signs_in_with_a_cookie(
        self,
        client: httpx2.AsyncClient,
        policy: AccessPolicy,  # noqa: ARG002
    ) -> None:
        user = await add_user(name="Ada", roles=["editor"])

        response = await client.post("/api/auth/login", json=_CREDENTIALS)

        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["user"] == {
            "user_id": user.user_id,
            "name": "Ada",
            "email": "ada@example.com",
            "avatar_url": "",
            "is_verified": True,
            "is_active": True,
            "is_admin": False,
            "needs_password_reset": False,
            "passkey_only": False,
            "passkey_review": False,
            "roles": ["editor"],
        }
        assert body["permissions"] == ["report:read"]
        timeout = get_auth_config().session_timeout * 60
        assert _seconds_until(body["expires_at"]) == pytest.approx(timeout, abs=5)
        assert (await client.get("/things")).status_code == 200

    async def test_cookie_is_out_of_reach_for_scripts(
        self, client: httpx2.AsyncClient
    ) -> None:
        await add_user()

        response = await client.post("/api/auth/login", json=_CREDENTIALS)

        (cookie,) = response.headers.get_list("set-cookie")
        name_and_value, *attributes = cookie.split("; ")
        name, _, token = name_and_value.partition("=")
        assert name == COOKIE
        assert {"HttpOnly", "Secure", "SameSite=lax", "Path=/"} <= set(attributes)
        max_age = next(a for a in attributes if a.startswith("Max-Age="))
        timeout = get_auth_config().session_timeout * 60
        assert int(max_age.removeprefix("Max-Age=")) == pytest.approx(timeout, abs=5)
        # The token is only in the cookie.
        assert token not in response.text

    async def test_cookie_without_https(
        self, client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(get_auth_config(), "session_cookie_secure", False)
        await add_user()

        response = await client.post("/api/auth/login", json=_CREDENTIALS)

        assert "Secure" not in response.headers["set-cookie"]

    async def test_wrong_password_and_unknown_user_look_the_same(
        self, client: httpx2.AsyncClient
    ) -> None:
        await add_user()

        wrong = await client.post(
            "/api/auth/login", json=_CREDENTIALS | {"password": "wrong"}
        )
        unknown = await client.post(
            "/api/auth/login", json=_CREDENTIALS | {"email": "nobody@x.de"}
        )

        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json()
        assert error_code(wrong) == "invalid_credentials"
        assert "set-cookie" not in wrong.headers

    @pytest.mark.parametrize(
        ("fields", "code"),
        [({"is_active": False}, "inactive"), ({"is_verified": False}, "not_verified")],
    )
    async def test_refused_users(
        self, client: httpx2.AsyncClient, fields: dict, code: str
    ) -> None:
        await add_user(**fields)

        response = await client.post("/api/auth/login", json=_CREDENTIALS)

        assert response.status_code == 403
        assert error_code(response) == code

    async def test_locked_after_too_many_failures(
        self, client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        limit = LoginRateLimitConfig(max_attempts=2, lockout_minutes=15)
        monkeypatch.setattr(get_auth_config(), "login_rate_limit", limit)
        await add_user()
        for _ in range(2):
            await client.post("/api/auth/login", json=_CREDENTIALS | {"password": "x"})

        response = await client.post("/api/auth/login", json=_CREDENTIALS)

        assert response.status_code == 429
        assert error_code(response) == "locked"
        assert int(response.headers["retry-after"]) == pytest.approx(900, abs=5)

    async def test_client_address_is_locked_too(
        self, client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        limit = LoginRateLimitConfig(max_attempts_per_client=2)
        monkeypatch.setattr(get_auth_config(), "login_rate_limit", limit)
        await add_user()
        for name in ("a", "b"):
            guess = {"email": f"{name}@x.de", "password": "x"}
            await client.post("/api/auth/login", json=guess)

        response = await client.post("/api/auth/login", json=_CREDENTIALS)

        assert response.status_code == 429

    async def test_forced_reset_hands_out_a_reset_token(
        self, client: httpx2.AsyncClient
    ) -> None:
        await add_user(needs_password_reset=True)

        response = await client.post("/api/auth/login", json=_CREDENTIALS)

        assert response.status_code == 403
        assert error_code(response) == "password_reset_required"
        assert "set-cookie" not in response.headers
        reset = await client.post(
            "/api/auth/password/reset-confirm",
            json={
                "token": response.json()["detail"]["reset_token"],
                "new_password": "Another-Passw0rd!",
            },
        )
        assert reset.status_code == 204

    async def test_foreign_page_can_not_sign_the_browser_in(
        self, client: httpx2.AsyncClient
    ) -> None:
        """Otherwise the user would work in the account of an attacker."""
        await add_user()

        response = await client.post(
            "/api/auth/login", json=_CREDENTIALS, headers=_FOREIGN
        )

        assert response.status_code == 403
        assert error_code(response) == "origin_refused"
        assert "set-cookie" not in response.headers

    async def test_malformed_request(self, client: httpx2.AsyncClient) -> None:
        response = await client.post("/api/auth/login", json={"email": "a@x.de"})

        assert response.status_code == 422


class TestToken:
    _FORM = {"username": "ada@example.com", "password": TEST_PASSWORD}  # noqa: RUF012

    async def test_returns_a_bearer_token(self, client: httpx2.AsyncClient) -> None:
        await add_user()

        response = await client.post("/api/auth/token", data=self._FORM)

        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "set-cookie" not in response.headers
        body = response.json()
        assert body["token_type"] == "bearer"
        timeout = get_auth_config().session_timeout * 60
        assert body["expires_in"] == pytest.approx(timeout, abs=5)
        things = await client.get("/things", headers=bearer(body["access_token"]))
        assert things.status_code == 200

    async def test_follows_the_rules_of_the_login(
        self, client: httpx2.AsyncClient
    ) -> None:
        await add_user(is_active=False)

        response = await client.post("/api/auth/token", data=self._FORM)

        assert response.status_code == 403
        assert error_code(response) == "inactive"


class TestMe:
    async def test_current_user(
        self,
        client: httpx2.AsyncClient,
        policy: AccessPolicy,  # noqa: ARG002
    ) -> None:
        session = await sign_in(await add_user(is_admin=True))

        response = await client.get("/api/auth/me", headers=bearer(session.token))

        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["user"]["is_admin"] is True
        assert response.json()["permissions"] == ["report:read"]
        assert datetime.fromisoformat(response.json()["expires_at"]).tzinfo

    async def test_user_who_awaits_approval(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user(is_verified=False, roles=["editor"]))

        response = await client.get("/api/auth/me", headers=bearer(session.token))

        assert response.json()["user"]["is_verified"] is False

    async def test_anonymous(self, client: httpx2.AsyncClient) -> None:
        response = await client.get("/api/auth/me")

        assert response.status_code == 401
        assert response.headers["cache-control"] == "no-store"


class TestProlong:
    async def test_renews_session_and_cookie(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user(is_verified=False))
        client.cookies.set(COOKIE, session.token)

        response = await client.post("/api/auth/session/prolong")

        assert response.status_code == 200
        renewed = datetime.fromisoformat(response.json()["expires_at"])
        assert renewed > session.expires_at
        assert "Max-Age=" in response.headers["set-cookie"]

    async def test_bearer_token_gets_no_cookie(
        self, client: httpx2.AsyncClient
    ) -> None:
        session = await sign_in(await add_user())

        response = await client.post(
            "/api/auth/session/prolong", headers=bearer(session.token)
        )

        assert response.status_code == 200
        assert "set-cookie" not in response.headers

    async def test_ended_session(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user())
        await get_session_service().revoke(session.token)

        response = await client.post(
            "/api/auth/session/prolong", headers=bearer(session.token)
        )

        assert response.status_code == 401


class TestLogout:
    async def test_ends_session_and_cookie(self, client: httpx2.AsyncClient) -> None:
        await add_user(is_verified=True)
        await client.post("/api/auth/login", json=_CREDENTIALS)
        token = client.cookies[COOKIE]

        response = await client.post("/api/auth/logout", headers={"Origin": HOST})

        assert response.status_code == 204
        assert COOKIE not in client.cookies
        things = await client.get("/things", headers=bearer(token))
        assert things.status_code == 401

    async def test_bearer_token(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user(is_verified=False))

        response = await client.post("/api/auth/logout", headers=bearer(session.token))

        assert response.status_code == 204
        me = await client.get("/api/auth/me", headers=bearer(session.token))
        assert me.status_code == 401

    async def test_stale_cookie_is_removed(self, client: httpx2.AsyncClient) -> None:

        response = await client.post(
            "/api/auth/logout", headers={"Cookie": f"{COOKIE}=stale"}
        )

        assert response.status_code == 204
        assert "Max-Age=0" in response.headers["set-cookie"]

    async def test_foreign_page_can_not_sign_the_user_out(
        self, client: httpx2.AsyncClient
    ) -> None:
        session = await sign_in(await add_user())
        client.cookies.set(COOKIE, session.token)

        response = await client.post("/api/auth/logout", headers=_FOREIGN)

        assert response.status_code == 403
        assert (await client.get("/things")).status_code == 200
