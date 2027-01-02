"""FastAPI adapter: dependencies and routers on top of the services."""

from appkit_auth.fastapi.cookies import session_cookie_token
from appkit_auth.fastapi.client_routes import client_token_router, clients_router
from appkit_auth.fastapi.cors import add_cors
from appkit_auth.fastapi.dependencies import (
    CurrentSession,
    RequiredAdmin,
    RequiredSession,
    SessionInfo,
    current_session,
    require_admin,
    require_caller,
    require_client,
    require_permission,
    require_role,
    require_session,
)
from appkit_auth.fastapi.errors import ErrorDetail, ErrorResponse
from appkit_auth.fastapi.jwt_routes import jwt_router
from appkit_auth.fastapi.login_routes import auth_router, token_router
from appkit_auth.fastapi.oauth_routes import oauth_router
from appkit_auth.fastapi.password_routes import password_router
from appkit_auth.fastapi.user_routes import users_router
from appkit_auth.fastapi.email_approval_routes import email_approval_router
from appkit_auth.fastapi.passkey_routes import passkey_router

__all__ = [
    "CurrentSession",
    "ErrorDetail",
    "ErrorResponse",
    "RequiredAdmin",
    "RequiredSession",
    "SessionInfo",
    "add_cors",
    "auth_router",
    "client_token_router",
    "clients_router",
    "current_session",
    "email_approval_router",
    "jwt_router",
    "oauth_router",
    "passkey_router",
    "password_router",
    "require_admin",
    "require_caller",
    "require_client",
    "require_permission",
    "require_role",
    "require_session",
    "session_cookie_token",
    "token_router",
    "users_router",
]
