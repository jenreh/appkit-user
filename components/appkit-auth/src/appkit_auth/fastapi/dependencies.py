"""FastAPI dependencies that authenticate a request and check its rights."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Final

from fastapi import Depends, HTTPException, status
from starlette.requests import Request

from appkit_auth.fastapi.credentials import (
    Credential,
    CredentialKind,
    SentCredential,
)
from appkit_auth.fastapi.errors import api_error
from appkit_auth.sessions import SessionStatus, SessionValidationResult
from appkit_auth.tokens import ClientPrincipal
from appkit_auth.users import User, is_pending_approval
from appkit_auth.wiring import (
    get_access_policy,
    get_jwt_service,
    get_session_validator,
)

__all__ = [
    "CurrentSession",
    "RequiredAdmin",
    "RequiredSession",
    "SessionInfo",
    "current_session",
    "require_admin",
    "require_caller",
    "require_client",
    "require_permission",
    "require_role",
    "require_session",
]

logger = logging.getLogger(__name__)

_VALIDATOR: Final = get_session_validator()


@dataclass(frozen=True, slots=True)
class SessionInfo:
    """A valid session and its user."""

    user: User
    expires_at: datetime | None


async def current_session(credential: SentCredential, request: Request) -> SessionInfo:
    """The session of a request. Its user may still await admin approval.

    Raises:
        HTTPException: 401 if there is no valid session, 403 if a page of a
            foreign origin writes with the cookie.
    """
    result = await _check_in_database(credential)
    if not result.is_valid or result.user is None:
        raise not_authenticated(request, credential, result.status)
    return SessionInfo(result.user, result.expires_at)


type CurrentSession = Annotated[SessionInfo, Depends(current_session)]


async def require_session(credential: SentCredential, request: Request) -> User:
    """The user of a request, whom an administrator has approved.

    A JWT is checked without the database. So it works until it expires, even
    if the user has signed out or lost rights in the meantime.

    Raises:
        HTTPException: 401 if there is no valid session, 403 if the user still
            awaits approval or a foreign page writes with the cookie.
    """
    if credential.kind is not CredentialKind.JWT:
        return _approved((await current_session(credential, request)).user, request)
    service = get_jwt_service()
    user = service.verify(credential.token) if service else None
    if user is None:
        raise not_authenticated(request, credential, "invalid access token")
    return _approved(user, request)


type RequiredSession = Annotated[User, Depends(require_session)]


async def require_checked_session(current: CurrentSession, request: Request) -> User:
    """Like ``require_session``, but it asks the database for a JWT too."""
    return _approved(current.user, request)


type CheckedSession = Annotated[User, Depends(require_checked_session)]


async def require_admin(user: CheckedSession, request: Request) -> User:
    """The user of a request, who is an administrator. Otherwise 403.

    It always asks the database, so lost rights count at once.
    """
    if not user.is_admin:
        raise _permission_denied(request, user, "administrator")
    return user


type RequiredAdmin = Annotated[User, Depends(require_admin)]


def require_role(name: str) -> Callable[..., Awaitable[User]]:
    """A dependency for users with this role.

    Administrators need the role too, as with ``requires_role`` in the UI::

        user: Annotated[User, Depends(require_role("editor"))]
    """

    async def check(user: RequiredSession, request: Request) -> User:
        if name not in user.roles:
            raise _permission_denied(request, user, name)
        return user

    return check


def require_permission(name: str) -> Callable[..., Awaitable[User]]:
    """A dependency for users whose roles grant this permission.

    The roles come from the registered ``AccessPolicy``. Administrators have
    every permission that it declares::

        user: Annotated[User, Depends(require_permission("report:read"))]
    """

    async def check(user: RequiredSession, request: Request) -> User:
        if not get_access_policy().allows(user, name):
            raise _permission_denied(request, user, name)
        return user

    return check


def require_client(permission: str) -> Callable[..., Awaitable[ClientPrincipal]]:
    """A dependency for client apps with this permission. Users get 401.

    The app sends an access token of the client credentials grant, which is
    checked without the database. So it works until it expires, even if the
    client has been disabled in the meantime::

        client: Annotated[ClientPrincipal, Depends(require_client("report:read"))]
    """

    async def check(credential: SentCredential, request: Request) -> ClientPrincipal:
        client = _client_of(credential)
        if client is None:
            raise not_authenticated(request, credential, "no client token")
        return _permitted(client, permission, request)

    return check


def require_caller(
    permission: str,
) -> Callable[..., Awaitable[User | ClientPrincipal]]:
    """A dependency for users and client apps that have this permission.

    A user needs it as with ``require_permission``, a client app as with
    ``require_client``::

        caller: Annotated[
            User | ClientPrincipal, Depends(require_caller("report:read"))
        ]
    """
    check_user = require_permission(permission)

    async def check(
        credential: SentCredential, request: Request
    ) -> User | ClientPrincipal:
        client = _client_of(credential)
        if client is not None:
            return _permitted(client, permission, request)
        return await check_user(await require_session(credential, request), request)

    return check


def _client_of(credential: Credential) -> ClientPrincipal | None:
    if credential.kind is not CredentialKind.JWT:
        return None
    service = get_jwt_service()
    return service.verify_client(credential.token) if service else None


def _permitted(
    client: ClientPrincipal, permission: str, request: Request
) -> ClientPrincipal:
    if permission in client.permissions:
        return client
    logger.warning(
        "Request denied: path=%s client_id=%s lacks %s",
        request.url.path,
        client.client_id,
        permission,
    )
    raise api_error(
        status.HTTP_403_FORBIDDEN, "permission_denied", "You may not do this."
    )


async def _check_in_database(credential: Credential) -> SessionValidationResult:
    match credential.kind:
        case CredentialKind.NONE:
            return SessionValidationResult(SessionStatus.ABSENT)
        case CredentialKind.JWT:
            service = get_jwt_service()
            if service is None:
                return SessionValidationResult(SessionStatus.ABSENT)
            return await service.check(credential.token)
        case _:
            return await _VALIDATOR.validate(credential.token)


def _approved(user: User, request: Request) -> User:
    if not is_pending_approval(user):
        return user
    logger.warning(
        "Request of pending user_id=%s denied: path=%s", user.user_id, request.url.path
    )
    raise api_error(
        status.HTTP_403_FORBIDDEN,
        "approval_pending",
        "An administrator has to approve this account first.",
    )


def not_authenticated(
    request: Request, credential: Credential, reason: str
) -> HTTPException:
    """The answer to a request without a valid session."""
    logger.warning("Request denied: path=%s reason=%s", request.url.path, reason)
    return api_error(
        status.HTTP_401_UNAUTHORIZED,
        "not_authenticated",
        "Missing or invalid session.",
        headers={"WWW-Authenticate": "Bearer"} if credential.is_bearer else None,
    )


def _permission_denied(request: Request, user: User, needed: str) -> HTTPException:
    logger.warning(
        "Request denied: path=%s user_id=%s lacks %s",
        request.url.path,
        user.user_id,
        needed,
    )
    return api_error(
        status.HTTP_403_FORBIDDEN, "permission_denied", "You may not do this."
    )
