"""Tests for the settings and how they are found."""

import pytest

from appkit_auth.configuration import AuthConfiguration, get_auth_config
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
