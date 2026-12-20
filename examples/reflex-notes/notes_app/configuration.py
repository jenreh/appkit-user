"""Loads `configuration/config.yaml`. `rxconfig.py` imports it before the app."""

from appkit_commons.configuration.configuration import ApplicationConfig
from appkit_commons.registry import service_registry
from appkit_user.configuration import AuthenticationConfiguration


class AppConfig(ApplicationConfig):
    authentication: AuthenticationConfiguration


service_registry().configure(AppConfig)
