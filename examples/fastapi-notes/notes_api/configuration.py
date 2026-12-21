"""Loads `configuration/config.yaml`. Import this module before you use a service."""

from appkit_auth.configuration import AuthConfiguration
from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.registry import service_registry


class AppConfig(ApplicationConfig):
    authentication: AuthConfiguration


service_registry().configure(AppConfig)
