"""Signs in clients that want a JWT. Needs the ``jwt`` settings."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm
from starlette.requests import Request

from appkit_auth.fastapi.cookies import seconds_until
from appkit_auth.fastapi.errors import api_error, documented, no_store
from appkit_auth.fastapi.login_routes import client_address, login_refused
from appkit_auth.fastapi.schemas import JwtResponse, RefreshRequest
from appkit_auth.login import LoginOutcome
from appkit_auth.tokens import JwtService, TokenPair
from appkit_auth.wiring import get_jwt_service, get_login_service

__all__ = ["jwt_router"]


def _service() -> JwtService:
    service = get_jwt_service()
    if service is None:
        raise RuntimeError("jwt_router needs the settings in authentication.jwt")
    return service


type _Service = Annotated[JwtService, Depends(_service)]


@asynccontextmanager
async def _check_settings(_app: Any) -> AsyncIterator[None]:
    """Stops the start of an app whose settings or keys are unusable."""
    _service()
    yield


jwt_router = APIRouter(
    prefix="/auth/jwt",
    tags=["auth"],
    dependencies=[Depends(no_store)],
    lifespan=_check_settings,
)


@jwt_router.post(
    "/token", operation_id="jwt_token", responses=documented(401, 403, 429)
)
async def token(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
    service: _Service,
) -> JwtResponse:
    """Sign in with a password."""
    result = await get_login_service().authenticate(
        form.username, form.password, client_address(request)
    )
    if result.outcome is not LoginOutcome.SUCCESS or result.user is None:
        raise login_refused(result)
    return _response(await service.issue(result.user))


@jwt_router.post("/refresh", operation_id="jwt_refresh", responses=documented(401))
async def refresh(body: RefreshRequest, service: _Service) -> JwtResponse:
    """Get new tokens. The old refresh token stops working."""
    tokens = await service.refresh(body.refresh_token)
    if tokens is None:
        raise api_error(
            status.HTTP_401_UNAUTHORIZED,
            "invalid_refresh_token",
            "The refresh token is unknown, used or expired.",
        )
    return _response(tokens)


@jwt_router.post(
    "/revoke", operation_id="jwt_revoke", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke(body: RefreshRequest, service: _Service) -> None:
    """End the session. An unknown token is not an error."""
    await service.revoke(body.refresh_token)


def _response(tokens: TokenPair) -> JwtResponse:
    return JwtResponse(
        access_token=tokens.access_token,
        expires_in=seconds_until(tokens.access_expires_at),
        refresh_token=tokens.refresh_token,
        refresh_expires_in=seconds_until(tokens.refresh_expires_at),
    )
