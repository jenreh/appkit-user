"""Tests for the settings and how they are found."""

import pytest
from pydantic import ValidationError

from appkit_auth.configuration import AuthConfiguration, get_auth_config
from appkit_auth.testing import set_public_path_prefix
from appkit_commons.registry import ServiceRegistry


class _AppConfiguration(AuthConfiguration):
    extra: str = "x"


def test_finds_the_registered_configuration(
    clean_service_registry: ServiceRegistry,
) -> None:
    config = AuthConfiguration(server_url="http://x", server_port=0)
    clean_service_registry.register(config)

    assert get_auth_config() is config


def test_finds_a_registered_subclass(clean_service_registry: ServiceRegistry) -> None:
    config = _AppConfiguration(server_url="http://x", server_port=0)
    clean_service_registry.register(config)

    assert get_auth_config() is config


def test_names_the_missing_configuration(
    clean_service_registry: ServiceRegistry,
) -> None:
    with pytest.raises(LookupError, match="AuthConfiguration"):
        get_auth_config()


def _config(**settings: object) -> AuthConfiguration:
    defaults: dict[str, object] = {"server_url": "https://api.x.de", "server_port": 443}
    return AuthConfiguration.model_validate(defaults | settings)


@pytest.mark.parametrize(
    ("configured", "origin"),
    [
        ("https://app.x.de", "https://app.x.de"),
        ("https://App.X.de/", "https://app.x.de"),
        ("http://localhost:5173", "http://localhost:5173"),
        # Browsers leave the default port out.
        ("https://app.x.de:443", "https://app.x.de"),
        ("http://app.x.de:80", "http://app.x.de"),
    ],
)
def test_trusted_origin_is_written_like_a_browser_sends_it(
    configured: str, origin: str
) -> None:
    assert _config(trusted_origins=[configured]).trusted_origins == [origin]


@pytest.mark.parametrize(
    "value",
    [
        "*",
        "https://*.x.de",
        "https://x.de/app",
        "https://x.de?a=b",
        "https://user@x.de",
        "ftp://x.de",
        "x.de",
        "https://",
        "https://x.de:port",
        "null",
        "",
    ],
)
def test_anything_but_an_exact_origin_is_refused(value: str) -> None:
    with pytest.raises(ValidationError, match="exact origin"):
        _config(trusted_origins=[value])


def test_own_origin_has_no_path() -> None:
    config = _config(server_url="https://x.de/knai", server_port=8443)

    assert config.own_origin == "https://x.de:8443"


class TestFrontendUrl:
    def test_default_is_the_app_itself(self, monkeypatch: pytest.MonkeyPatch) -> None:
        set_public_path_prefix(monkeypatch, "/knai")

        assert _config().effective_frontend_url == "https://api.x.de/knai"

    def test_configured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        set_public_path_prefix(monkeypatch, "/knai")
        config = _config(frontend_url="https://app.x.de/ui/")

        assert config.effective_frontend_url == "https://app.x.de/ui"

    @pytest.mark.parametrize("value", ["app.x.de", "javascript:alert(1)", "//x.de"])
    def test_has_to_be_a_web_address(self, value: str) -> None:
        with pytest.raises(ValidationError, match="frontend_url"):
            _config(frontend_url=value)


class TestPasskeys:
    def test_disabled_by_default(self) -> None:
        config = AuthConfiguration(server_url="https://example.com", server_port=443)
        assert config.passkeys is None

    @pytest.mark.parametrize(
        "settings",
        [
            {"rp_id": "https://example.com"},
            {"rp_id": "example.com:443"},
            {"origins": ["https://evil.example"]},
            {"origins": ["http://example.com"]},
            {"origins": ["https://example.com/path"]},
        ],
    )
    def test_rejects_unusable_relying_party(self, settings: dict) -> None:
        with pytest.raises(ValueError):
            AuthConfiguration(
                server_url="https://example.com",
                server_port=443,
                passkeys={"rp_id": "example.com", "rp_name": "Test", **settings},
            )

    def test_loading_does_not_read_the_path_prefix(self, monkeypatch) -> None:
        # A Reflex app may load its settings from rxconfig.py. The prefix comes
        # from that file, so it cannot be read yet.
        def unavailable() -> str:
            raise AssertionError("the path prefix was read")

        monkeypatch.setattr("appkit_auth.public_path._source", unavailable)

        AuthConfiguration(
            server_url="https://example.com",
            server_port=443,
            passkeys={"rp_id": "example.com", "rp_name": "Test"},
        )

    def test_defaults_to_frontend_origin(self) -> None:
        config = AuthConfiguration(
            server_url="https://api.example.com",
            server_port=443,
            frontend_url="https://app.example.com/base",
            passkeys={"rp_id": "example.com", "rp_name": "Test"},
        )
        assert config.passkeys.allowed_origins(config.effective_frontend_url) == [
            "https://app.example.com"
        ]
