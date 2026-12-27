"""Apps that sign in as themselves (OAuth 2.0 client credentials grant).

``client_token_router`` gives a registered app its token and needs the ``jwt``
settings. ``clients_router`` lets administrators manage the apps.
"""

import binascii
from base64 import b64decode
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Any
from urllib.parse import unquote_plus

from fastapi import APIRouter, Depends, Form, Path, Query, status
from pydantic import BaseModel
from starlette.requests import Request
from starlette.responses import JSONResponse

from appkit_auth.clients import (
    ClientCreate,
    ClientGrantService,
    ClientNotFoundError,
    ClientUpdate,
    GrantRefusedError,
    UnknownPermissionError,
)
from appkit_auth.fastapi.cookies import seconds_until
from appkit_auth.fastapi.dependencies import require_admin
from appkit_auth.fastapi.errors import (
    NO_STORE,
    api_error,
    documented,
    no_store,
)
from appkit_auth.fastapi.login_routes import client_address
from appkit_auth.fastapi.schemas import (
    ClientCreateRequest,
    ClientResponse,
    ClientSecretResponse,
    ClientTokenResponse,
    ClientUpdateRequest,
)
from appkit_auth.wiring import (
    get_access_policy,
    get_client_grant_service,
    get_client_service,
)

__all__ = ["client_token_router", "clients_router"]


class OAuthErrorResponse(BaseModel):
    """An error of the token endpoint, as in RFC 6749, section 5.2."""

    error: str


def _grant_service() -> ClientGrantService:
    service = get_client_grant_service()
    if service is None:
        raise RuntimeError("client_token_router needs authentication.jwt")
    return service


@asynccontextmanager
async def _check_settings(_app: Any) -> AsyncIterator[None]:
    """Stops the start of an app whose settings or keys are unusable."""
    _grant_service()
    yield


client_token_router = APIRouter(
    prefix="/auth/client", tags=["auth"], lifespan=_check_settings
)


@dataclass(frozen=True, slots=True)
class _ClientLogin:
    client_id: str
    secret: str = field(repr=False)


@client_token_router.post(
    "/token",
    operation_id="client_token",
    response_model=ClientTokenResponse,
    responses={code: {"model": OAuthErrorResponse} for code in (400, 401, 429)},
)
async def client_token(  # noqa: PLR0913 - the parameters of the protocol
    request: Request,
    service: Annotated[ClientGrantService, Depends(_grant_service)],
    grant_type: Annotated[str, Form()] = "",
    scope: Annotated[str, Form()] = "",
    client_id: Annotated[str, Form()] = "",
    client_secret: Annotated[str, Form()] = "",
) -> JSONResponse:
    """Get an access token for a client app.

    The app sends its id and secret with HTTP Basic, or in the form.
    """
    login = _client_login(
        request.headers.get("authorization"), client_id, client_secret
    )
    if not grant_type or login is None:
        return _oauth_error("invalid_request")
    if grant_type != "client_credentials":
        return _oauth_error("unsupported_grant_type")
    try:
        granted = await service.grant(
            login.client_id, login.secret, scope, client_address(request)
        )
    except GrantRefusedError as refusal:
        return _oauth_error(refusal.code, refusal.retry_after)
    body = ClientTokenResponse(
        access_token=granted.access_token,
        expires_in=seconds_until(granted.expires_at),
        scope=granted.scope,
    )
    return JSONResponse(body.model_dump(), headers=dict(NO_STORE))


def _client_login(
    header: str | None, client_id: str, secret: str
) -> _ClientLogin | None:
    """The id and secret of the request. None if it sends them twice.

    An unusable header gives an empty login, which no client has.
    """
    if header is None:
        return _ClientLogin(client_id, secret)
    if secret:
        return None
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return _ClientLogin("", "")
    try:
        decoded = b64decode(encoded.strip(), validate=True).decode()
    except binascii.Error, UnicodeDecodeError:
        return _ClientLogin("", "")
    name, _, password = decoded.partition(":")
    # RFC 6749 wants both parts form-encoded.
    login = _ClientLogin(unquote_plus(name), unquote_plus(password))
    return None if client_id and client_id != login.client_id else login


def _oauth_error(code: str, retry_after: int = 0) -> JSONResponse:
    headers = dict(NO_STORE)
    status_code = status.HTTP_400_BAD_REQUEST
    if retry_after:
        status_code = status.HTTP_429_TOO_MANY_REQUESTS
        headers["Retry-After"] = str(retry_after)
    elif code == "invalid_client":
        status_code = status.HTTP_401_UNAUTHORIZED
        headers["WWW-Authenticate"] = 'Basic realm="clients"'
    return JSONResponse({"error": code}, status_code, headers)


clients_router = APIRouter(
    tags=["clients"],
    dependencies=[Depends(require_admin), Depends(no_store)],
    responses=documented(401, 403),
)

type _ClientId = Annotated[str, Path(pattern=r"^cl_[A-Za-z0-9_-]{1,61}$")]


@clients_router.get("/clients", operation_id="clients_list")
async def list_clients(
    limit: Annotated[int, Query(ge=1, le=200)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ClientResponse]:
    """Client apps ordered by name."""
    clients = await get_client_service().list_clients(limit, offset)
    return [ClientResponse.of(client) for client in clients]


@clients_router.post(
    "/clients",
    operation_id="clients_create",
    status_code=status.HTTP_201_CREATED,
    responses=documented(422),
)
async def create_client(body: ClientCreateRequest) -> ClientSecretResponse:
    """Register an app. The answer has its secret, which can't be read again."""
    async with _translated_errors():
        new = await get_client_service().create(ClientCreate(**body.model_dump()))
    return ClientSecretResponse.with_secret(new)


@clients_router.get(
    "/clients/{client_id}", operation_id="clients_get", responses=documented(404)
)
async def get_client(client_id: _ClientId) -> ClientResponse:
    async with _translated_errors():
        return ClientResponse.of(await get_client_service().get(client_id))


@clients_router.patch(
    "/clients/{client_id}",
    operation_id="clients_update",
    responses=documented(404, 422),
)
async def update_client(
    client_id: _ClientId, body: ClientUpdateRequest
) -> ClientResponse:
    """Change a client. Tokens that it already has stay as they are."""
    async with _translated_errors():
        changes = ClientUpdate(**body.model_dump())
        client = await get_client_service().update(client_id, changes)
    return ClientResponse.of(client)


@clients_router.post(
    "/clients/{client_id}/secret",
    operation_id="clients_rotate_secret",
    responses=documented(404),
)
async def rotate_secret(client_id: _ClientId) -> ClientSecretResponse:
    """Replace the secret. The old one stops working at once."""
    async with _translated_errors():
        new = await get_client_service().rotate_secret(client_id)
    return ClientSecretResponse.with_secret(new)


@clients_router.delete(
    "/clients/{client_id}",
    operation_id="clients_delete",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=documented(404),
)
async def delete_client(client_id: _ClientId) -> None:
    async with _translated_errors():
        await get_client_service().delete(client_id)


@clients_router.get("/permissions", operation_id="permissions_list")
async def list_permissions() -> list[str]:
    """The permissions that a client can get."""
    return sorted(get_access_policy().permissions)


@asynccontextmanager
async def _translated_errors() -> AsyncIterator[None]:
    try:
        yield
    except ClientNotFoundError as error:
        raise api_error(404, "client_not_found", str(error)) from error
    except UnknownPermissionError as error:
        raise api_error(422, "unknown_permission", str(error)) from error
