"""Tests for signing in with an identity provider over HTTP."""

from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from _api import COOKIE, add_user, error_code

from appkit_auth.configuration import AuthConfiguration, GithubOAuthConfig
from appkit_auth.oauth.provider import OAuthProviderClient
from appkit_auth.testing import set_public_path_prefix
from appkit_auth.wiring import get_auth_config, get_user_service

_LOGIN = "/api/auth/oauth/github/login"
_CALLBACK = "/api/auth/oauth/github/callback"
_FRONTEND = "https://app.x.de"


class _Network:
    """Answers instead of the provider."""

    def __init__(self) -> None:
        self.profile: dict[str, Any] = {
            "id": "1",
            "email": "ada@example.com",
            "email_verified": True,
            "email_linkable": True,
            "name": "Ada",
        }
        self.redirect_urls: list[str | None] = []
        self.error: Exception | None = None


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> _Network:
    network = _Network()

    def exchange(
        self: OAuthProviderClient, provider: str, *_: object, **__: object
    ) -> dict[str, Any]:
        if network.error:
            raise network.error
        network.redirect_urls.append(self.providers[provider].redirect_url)
        return {"access_token": "t"}

    monkeypatch.setattr(OAuthProviderClient, "exchange_code_for_token", exchange)
    monkeypatch.setattr(
        OAuthProviderClient, "get_user_info", lambda *_: network.profile
    )
    return network


@pytest.fixture(autouse=True)
def config(monkeypatch: pytest.MonkeyPatch) -> AuthConfiguration:
    config = get_auth_config()
    github = GithubOAuthConfig(client_id="id", client_secret="s")  # noqa: S106
    monkeypatch.setattr(config, "oauth_providers", [github])
    monkeypatch.setattr(config, "server_url", "https://api.x.de")
    monkeypatch.setattr(config, "server_port", 443)
    monkeypatch.setattr(config, "frontend_url", _FRONTEND)
    monkeypatch.setattr(config, "require_admin_approval", False)
    return config


async def _start(client: httpx2.AsyncClient, **query: str) -> dict[str, str]:
    """Go to the provider and return the query of its login page."""
    response = await client.get(_LOGIN, params=query)
    assert response.status_code == 302, response.text
    query_string = urlsplit(response.headers["location"]).query
    return {name: values[0] for name, values in parse_qs(query_string).items()}


async def _finish(client: httpx2.AsyncClient, **query: str) -> httpx2.Response:
    return await client.get(_CALLBACK, params={"code": "c"} | query)


async def test_providers(client: httpx2.AsyncClient) -> None:
    response = await client.get("/api/auth/oauth/providers")

    assert response.status_code == 200
    assert response.json() == ["github"]


async def test_signs_in_with_a_cookie(
    client: httpx2.AsyncClient, network: _Network
) -> None:
    request = await _start(client, next="/reports?year=2026")

    response = await _finish(client, state=request["state"])

    assert response.status_code == 302
    assert response.headers["location"] == f"{_FRONTEND}/reports?year=2026"
    assert response.headers["cache-control"] == "no-store"
    assert (await client.get("/things")).json() == {"email": "ada@example.com"}
    # The session is the only cookie that is left.
    assert list(client.cookies) == [COOKIE]
    # The provider compares the two addresses.
    assert network.redirect_urls == [request["redirect_uri"]]


async def test_state_cookie_is_out_of_reach_for_scripts(
    client: httpx2.AsyncClient,
) -> None:
    response = await client.get(_LOGIN)

    attributes = set(response.headers["set-cookie"].split("; ")[1:])
    # "strict" would drop the cookie on the way back from the provider.
    assert {"HttpOnly", "Secure", "SameSite=lax"} <= attributes
    assert any(attribute.startswith("Max-Age=") for attribute in attributes)


class TestCallbackAddress:
    async def test_does_not_come_from_the_host_header(
        self, client: httpx2.AsyncClient
    ) -> None:
        response = await client.get(_LOGIN, headers={"Host": "evil.example"})

        query = parse_qs(urlsplit(response.headers["location"]).query)
        assert query["redirect_uri"] == [f"https://api.x.de{_CALLBACK}"]

    async def test_below_a_public_prefix(
        self, client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A proxy removes the prefix, so the app does not see it."""
        set_public_path_prefix(monkeypatch, "/knai")

        request = await _start(client)

        assert request["redirect_uri"] == f"https://api.x.de/knai{_CALLBACK}"

    async def test_configured_address_wins(
        self, client: httpx2.AsyncClient, config: AuthConfiguration
    ) -> None:
        config.oauth_providers[0].redirect_url = "https://x.de/cb"

        assert (await _start(client))["redirect_uri"] == "https://x.de/cb"


@pytest.mark.parametrize(
    "target", ["https://evil.example", "//evil.example", "/\\evil.example", ""]
)
@pytest.mark.usefixtures("network")
async def test_target_stays_on_the_frontend(
    client: httpx2.AsyncClient, target: str
) -> None:
    request = await _start(client, next=target)

    response = await _finish(client, state=request["state"])

    assert response.headers["location"] == f"{_FRONTEND}/"


@pytest.mark.parametrize("path", [_LOGIN, _CALLBACK])
async def test_unknown_provider(client: httpx2.AsyncClient, path: str) -> None:
    response = await client.get(path.replace("github", "unknown"))

    assert response.status_code == 404
    assert error_code(response) == "unsupported_provider"


class TestFailure:
    """The browser shows the answer, so it has to lead back to the frontend."""

    async def _assert_refused(
        self, client: httpx2.AsyncClient, response: httpx2.Response, code: str
    ) -> None:
        assert response.status_code == 302
        assert response.headers["location"] == f"{_FRONTEND}/login?error={code}"
        assert COOKIE not in client.cookies
        assert (await client.get("/things")).status_code == 401

    @pytest.mark.usefixtures("network")
    async def test_answer_for_another_browser(self, client: httpx2.AsyncClient) -> None:
        """An attacker could otherwise sign the user in to a foreign account."""
        request = await _start(client)
        client.cookies.clear()

        response = await _finish(client, state=request["state"])

        await self._assert_refused(client, response, "invalid_state")

    @pytest.mark.usefixtures("network")
    async def test_answer_can_be_used_once(self, client: httpx2.AsyncClient) -> None:
        request = await _start(client)
        cookies = dict(client.cookies)
        await _finish(client, state=request["state"])
        client.cookies.clear()
        client.cookies.update(cookies)

        response = await _finish(client, state=request["state"])

        await self._assert_refused(client, response, "invalid_state")

    async def test_address_without_confirmation(
        self, client: httpx2.AsyncClient, network: _Network
    ) -> None:
        network.profile["email_verified"] = False
        request = await _start(client)

        response = await _finish(client, state=request["state"])

        await self._assert_refused(client, response, "email_not_confirmed")
        assert await get_user_service().list_users() == []

    async def test_deactivated_user(
        self, client: httpx2.AsyncClient, network: _Network
    ) -> None:
        await add_user(is_active=False)
        assert network.profile["email"] == "ada@example.com"
        request = await _start(client)

        response = await _finish(client, state=request["state"])

        await self._assert_refused(client, response, "account_inactive")

    @pytest.mark.parametrize(
        ("error", "code"),
        [
            ("access_denied", "access_denied"),
            ("<script>", "provider_error"),
            ("server_error", "provider_error"),
        ],
    )
    async def test_provider_reports_an_error(
        self, client: httpx2.AsyncClient, error: str, code: str
    ) -> None:
        request = await _start(client)

        response = await client.get(
            _CALLBACK,
            params={
                "error": error,
                "error_description": "secret text",
                "state": request["state"],
            },
        )

        await self._assert_refused(client, response, code)

    async def test_provider_is_out_of_reach(
        self, client: httpx2.AsyncClient, network: _Network
    ) -> None:
        network.error = ConnectionError("no route to host")
        request = await _start(client)

        response = await _finish(client, state=request["state"])

        await self._assert_refused(client, response, "login_failed")

    async def test_answer_without_parameters(self, client: httpx2.AsyncClient) -> None:
        await _start(client)

        response = await client.get(_CALLBACK)

        await self._assert_refused(client, response, "invalid_state")
