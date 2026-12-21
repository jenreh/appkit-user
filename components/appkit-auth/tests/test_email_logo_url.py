"""The password reset email links the logo below the app's public prefix."""

from unittest.mock import AsyncMock, patch

import pytest

from appkit_auth.configuration import AuthConfiguration, MockEmailConfig
from appkit_auth.mail.providers import MockEmailProvider
from appkit_auth.testing import set_public_path_prefix

_SERVICE = "appkit_auth.mail.providers"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("url", "port", "expected"),
    [
        ("https://x", 443, "https://x/knai"),
        ("http://localhost", 8080, "http://localhost:8080/knai"),
        ("https://x/knai", 443, "https://x/knai"),
    ],
)
async def test_logo_url_uses_public_origin_and_prefix(
    monkeypatch: pytest.MonkeyPatch, url: str, port: int, expected: str
) -> None:
    set_public_path_prefix(monkeypatch, "/knai")
    config = AuthConfiguration(server_url=url, server_port=port)
    provider = MockEmailProvider(MockEmailConfig())
    with (
        patch(f"{_SERVICE}.get_auth_config") as registry,
        patch.object(provider, "_render_template", return_value="<html/>") as render,
        patch.object(provider, "send_email", AsyncMock(return_value=True)),
    ):
        registry.return_value = config
        assert await provider.send_password_reset_email("a@b.c", "link", "Name")

    assert render.call_args.kwargs["logo_url"] == expected
