"""Tests for what a single-page app needs: CORS and the OpenAPI schema."""

from typing import Any

import httpx2
import pytest
from _api import COOKIE, add_user, build_app, open_client, sign_in

from appkit_auth.configuration import AuthConfiguration
from appkit_auth.wiring import get_auth_config

_SPA = "https://app.x.de"


@pytest.fixture
async def spa(
    client: httpx2.AsyncClient,  # noqa: ARG001 - prepares the database
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    """A browser that shows the frontend on another subdomain."""
    monkeypatch.setattr(get_auth_config(), "trusted_origins", [_SPA])
    async with open_client(build_app()) as browser:
        browser.headers["Origin"] = _SPA
        yield browser


class TestCors:
    async def test_trusted_origin_may_use_the_cookie(
        self, spa: httpx2.AsyncClient
    ) -> None:
        session = await sign_in(await add_user())
        spa.cookies.set(COOKIE, session.token)

        response = await spa.post("/things")

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == _SPA
        assert response.headers["access-control-allow-credentials"] == "true"

    async def test_errors_can_be_read_too(self, spa: httpx2.AsyncClient) -> None:
        response = await spa.get("/api/auth/me")

        assert response.status_code == 401
        assert response.headers["access-control-allow-origin"] == _SPA
        assert response.headers["access-control-expose-headers"] == "Retry-After"

    @pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
    async def test_preflight(self, spa: httpx2.AsyncClient, method: str) -> None:
        response = await spa.options(
            "/api/users/1",
            headers={
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": "content-type,authorization",
            },
        )

        assert response.status_code == 200
        assert method in response.headers["access-control-allow-methods"]

    async def test_other_origins(self, spa: httpx2.AsyncClient) -> None:
        for origin in ("https://evil.example", "https://app.x.de.evil.example"):
            response = await spa.get("/api/auth/me", headers={"Origin": origin})
            assert "access-control-allow-origin" not in response.headers


class TestOpenApi:
    @pytest.fixture
    def schema(self, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
        config: AuthConfiguration = get_auth_config()
        monkeypatch.setattr(config, "session_cookie_name", "my_session")
        return build_app().openapi()

    def test_describes_both_credentials(self, schema: dict[str, Any]) -> None:
        schemes = schema["components"]["securitySchemes"]

        assert schemes["SessionCookie"] == {
            "type": "apiKey",
            "in": "cookie",
            "name": "my_session",
        }
        assert schemes["BearerToken"]["scheme"] == "bearer"
        # One of them is enough.
        me = schema["paths"]["/api/auth/me"]["get"]
        assert me["security"] == [{"SessionCookie": []}, {"BearerToken": []}]

    def test_public_routes_need_no_credentials(self, schema: dict[str, Any]) -> None:
        for path in ("/api/auth/login", "/api/auth/password/reset-request"):
            assert "security" not in schema["paths"][path]["post"]

    def test_names_every_operation_and_answer(self, schema: dict[str, Any]) -> None:
        """A client generator makes the function names from the ids."""
        operations = {
            operation["operationId"]: operation
            for path, methods in schema["paths"].items()
            if path.startswith("/api/")
            for operation in methods.values()
        }

        assert set(operations) == {
            "auth_login",
            "auth_logout",
            "auth_me",
            "auth_prolong",
            "auth_token",
            "client_token",
            "clients_create",
            "clients_delete",
            "clients_get",
            "clients_list",
            "clients_rotate_secret",
            "clients_update",
            "permissions_list",
            "jwt_refresh",
            "jwt_revoke",
            "jwt_token",
            "oauth_callback",
            "oauth_login",
            "oauth_providers",
            "password_change",
            "password_reset_confirm",
            "password_reset_request",
            "roles_list",
            "users_approve",
            "users_create",
            "users_delete",
            "users_get",
            "users_list",
            "users_update",
        }
        for name, operation in operations.items():
            errors = [status for status in operation["responses"] if status > "399"]
            for status in set(errors) - {"422"}:
                content = operation["responses"][status]["content"]
                reference = content["application/json"]["schema"]["$ref"]
                # The token endpoint of client apps answers as RFC 6749 says.
                model = (
                    "OAuthErrorResponse"
                    if name == "client_token"
                    else ("ErrorResponse")
                )
                assert reference.endswith(f"/{model}"), (name, status)

    def test_names_the_errors_of_a_guarded_route(self, schema: dict[str, Any]) -> None:
        responses = schema["paths"]["/api/users"]["get"]["responses"]

        assert {"200", "401", "403"} <= set(responses)
