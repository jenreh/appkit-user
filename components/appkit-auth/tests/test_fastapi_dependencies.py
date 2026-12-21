"""Tests for the FastAPI dependencies that authenticate a request."""

from unittest.mock import patch

import httpx2
import pytest
from _api import COOKIE, HOST, add_user, bearer, error_code, sign_in

from appkit_auth.access import AccessPolicy
from appkit_auth.fastapi import dependencies
from appkit_auth.sessions import SessionStatus, SessionValidationResult
from appkit_auth.users import UserUpdate
from appkit_auth.wiring import get_auth_config, get_user_service

_FOREIGN = "https://evil.example"


class _StubValidator:
    def __init__(self, result: SessionValidationResult) -> None:
        self.result = result

    async def validate(self, session_id: str) -> SessionValidationResult:  # noqa: ARG002
        return self.result


class TestRequiredSession:
    async def test_cookie(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user())
        client.cookies.set(COOKIE, session.token)

        response = await client.get("/things")

        assert response.status_code == 200
        assert response.json() == {"email": "ada@example.com"}

    async def test_bearer_token(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user())

        for scheme in ("Bearer", "bearer"):
            headers = {"Authorization": f"{scheme} {session.token}"}
            response = await client.get("/things", headers=headers)
            assert response.status_code == 200

    async def test_percent_encoded_cookie(self, client: httpx2.AsyncClient) -> None:
        """The cookie library of Reflex encodes the value."""
        session = await sign_in(await add_user())
        encoded = "".join(f"%{ord(char):02X}" for char in session.token)
        client.cookies.set(COOKIE, encoded)

        assert (await client.get("/things")).status_code == 200

    async def test_without_credentials(self, client: httpx2.AsyncClient) -> None:
        response = await client.get("/things")

        assert response.status_code == 401
        assert error_code(response) == "not_authenticated"
        assert response.headers["cache-control"] == "no-store"
        # No cookie and no token, so nothing to challenge.
        assert "www-authenticate" not in response.headers

    async def test_unknown_token(self, client: httpx2.AsyncClient) -> None:
        response = await client.get("/things", headers=bearer("unknown"))

        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"

    @pytest.mark.parametrize(
        "header", ["", "Bearer", "Bearer ", "Basic YTpi", "Token x", "Bearer a.b.c"]
    )
    async def test_unusable_header_does_not_fall_back_to_the_cookie(
        self, client: httpx2.AsyncClient, header: str
    ) -> None:
        session = await sign_in(await add_user())
        client.cookies.set(COOKIE, session.token)

        response = await client.get("/things", headers={"Authorization": header})

        assert response.status_code == 401

    async def test_header_wins_over_the_cookie(
        self, client: httpx2.AsyncClient
    ) -> None:
        cookie = await sign_in(await add_user("cookie@x.de"))
        token = await sign_in(await add_user("token@x.de"))
        client.cookies.set(COOKIE, cookie.token)

        response = await client.get("/things", headers=bearer(token.token))

        assert response.json() == {"email": "token@x.de"}

    async def test_user_who_awaits_approval(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user(is_verified=False))

        response = await client.get("/things", headers=bearer(session.token))

        assert response.status_code == 403
        assert error_code(response) == "approval_pending"

    @pytest.mark.parametrize(
        "result",
        [
            SessionValidationResult(SessionStatus.ERROR),
            SessionValidationResult(SessionStatus.EXPIRED),
            # A valid result without a user must not pass either.
            SessionValidationResult(SessionStatus.VALID, user=None),
        ],
    )
    async def test_unusable_result(
        self, client: httpx2.AsyncClient, result: SessionValidationResult
    ) -> None:
        with patch.object(dependencies, "_VALIDATOR", _StubValidator(result)):
            response = await client.get("/things", headers=bearer("token"))

        assert response.status_code == 401


class TestCurrentSession:
    async def test_accepts_users_who_await_approval(
        self, client: httpx2.AsyncClient
    ) -> None:
        session = await sign_in(await add_user(is_verified=False))

        response = await client.get("/session", headers=bearer(session.token))

        assert response.status_code == 200
        assert response.json()["email"] == "ada@example.com"
        assert response.json()["expires_at"]

    async def test_needs_a_session(self, client: httpx2.AsyncClient) -> None:
        assert (await client.get("/session")).status_code == 401


class TestRequestsFromOtherOrigins:
    """The browser adds the cookie to requests that a foreign page sends."""

    @pytest.fixture(autouse=True)
    async def signed_in(self, client: httpx2.AsyncClient) -> str:
        session = await sign_in(await add_user())
        client.cookies.set(COOKIE, session.token)
        return session.token

    @pytest.mark.parametrize(
        "origin",
        [
            _FOREIGN,
            "null",
            "",
            "http://testserver",
            "https://testserver:8443",
            "https://testserver.evil.example",
            "https://sub.testserver",
            "https://testserver/path",
        ],
    )
    async def test_write_is_refused(
        self, client: httpx2.AsyncClient, origin: str
    ) -> None:
        response = await client.post("/things", headers={"Origin": origin})

        assert response.status_code == 403
        assert error_code(response) == "origin_refused"

    async def test_read_passes(self, client: httpx2.AsyncClient) -> None:
        response = await client.get("/things", headers={"Origin": _FOREIGN})

        assert response.status_code == 200

    @pytest.mark.parametrize(
        "origin", [HOST, "http://localhost:3031", "https://app.x.de"]
    )
    async def test_write_from_a_known_origin(
        self,
        client: httpx2.AsyncClient,
        origin: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Own address, configured address, trusted origin."""
        monkeypatch.setattr(get_auth_config(), "trusted_origins", ["https://app.x.de"])

        response = await client.post("/things", headers={"Origin": origin})

        assert response.status_code == 200

    async def test_write_without_origin(self, client: httpx2.AsyncClient) -> None:
        """Browsers always send it, so this is no browser."""
        assert (await client.post("/things")).status_code == 200

    async def test_bearer_token_passes(
        self, client: httpx2.AsyncClient, signed_in: str
    ) -> None:
        """A foreign page does not know the token."""
        client.cookies.clear()
        headers = bearer(signed_in) | {"Origin": _FOREIGN}

        assert (await client.post("/things", headers=headers)).status_code == 200


class TestRoles:
    async def test_admin(self, client: httpx2.AsyncClient) -> None:
        admin = await sign_in(await add_user("admin@x.de", is_admin=True))
        user = await sign_in(await add_user("user@x.de", roles=["admin"]))

        granted = await client.get("/admin", headers=bearer(admin.token))
        refused = await client.get("/admin", headers=bearer(user.token))

        assert granted.json() == {"email": "admin@x.de"}
        assert refused.status_code == 403
        assert error_code(refused) == "permission_denied"

    async def test_admin_who_awaits_approval(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user(is_admin=True, is_verified=False))

        response = await client.get("/admin", headers=bearer(session.token))

        assert error_code(response) == "approval_pending"

    async def test_lost_admin_rights_count_at_once(
        self, client: httpx2.AsyncClient
    ) -> None:
        user = await add_user(is_admin=True)
        session = await sign_in(user)

        await get_user_service().update(user.user_id, UserUpdate(is_admin=False))

        response = await client.get("/admin", headers=bearer(session.token))
        assert response.status_code == 401

    @pytest.mark.parametrize(
        ("fields", "status"),
        [
            ({"roles": ["editor"]}, 200),
            ({"roles": ["user"]}, 403),
            # Compared by name only, like requires_role in the UI.
            ({"is_admin": True}, 403),
        ],
    )
    async def test_role(
        self, client: httpx2.AsyncClient, fields: dict, status: int
    ) -> None:
        session = await sign_in(await add_user(**fields))

        response = await client.get("/editors", headers=bearer(session.token))

        assert response.status_code == status

    @pytest.mark.parametrize(
        ("fields", "status"),
        [
            ({"roles": ["editor"]}, 200),
            ({"roles": ["guest"]}, 403),
            ({"is_admin": True}, 200),
            ({"roles": ["editor"], "is_verified": False}, 403),
        ],
    )
    async def test_permission(
        self,
        client: httpx2.AsyncClient,
        policy: AccessPolicy,  # noqa: ARG002
        fields: dict,
        status: int,
    ) -> None:
        session = await sign_in(await add_user(**fields))

        response = await client.get("/reports", headers=bearer(session.token))

        assert response.status_code == status

    async def test_nobody_has_an_undeclared_permission(
        self,
        client: httpx2.AsyncClient,
        policy: AccessPolicy,  # noqa: ARG002
    ) -> None:
        session = await sign_in(await add_user(is_admin=True, roles=["editor"]))

        response = await client.get("/typo", headers=bearer(session.token))

        assert response.status_code == 403
