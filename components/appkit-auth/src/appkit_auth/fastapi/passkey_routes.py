"""Optional passkey endpoints for browser applications."""

import json
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, field_validator

from appkit_auth.configuration import get_auth_config
from appkit_auth.fastapi.cookies import set_cookie, set_session_cookie
from appkit_auth.fastapi.credentials import SentCredential
from appkit_auth.fastapi.csrf import check_origin
from appkit_auth.fastapi.errors import api_error, documented, no_store
from appkit_auth.fastapi.login_routes import client_address, login_refused
from appkit_auth.fastapi.schemas import SessionResponse
from appkit_auth.passkeys import PasskeyError, PasskeyInfo, PasskeyOptions
from appkit_auth.wiring import get_access_policy, get_passkey_service

__all__ = ["passkey_router"]

passkey_router = APIRouter(
    prefix="/auth/passkeys",
    tags=["passkeys"],
    dependencies=[Depends(no_store), Depends(check_origin)],
    responses=documented(401, 403, 404, 409, 422, 429),
)


class PasskeyVerification(BaseModel):
    request_id: str = Field(min_length=1, max_length=64)
    credential: dict[str, Any]

    @field_validator("credential")
    @classmethod
    def _bounded(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value)) > 65536:
            raise ValueError("Credential is too large")
        return value


class PasskeyRegistration(PasskeyVerification):
    name: str = Field(min_length=1, max_length=100)


class NewPassword(BaseModel):
    new_password: str = Field(max_length=1024)


class PasskeyRename(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except PasskeyError as error:
        code = {
            "disabled": 404,
            "not_authenticated": 401,
            "permission_denied": 403,
            "not_found": 404,
            "already_registered": 409,
            "invalid_name": 422,
            "invalid_password": 422,
            "password_reused": 422,
            "reauthentication_required": 403,
            "last_passkey": 409,
            "untested": 409,
            "backup_required": 409,
            "locked": 429,
        }.get(error.code, 401)
        raise api_error(
            code,
            error.code,
            "The passkey operation could not be completed.",
            headers={"Retry-After": str(error.retry_after)}
            if error.retry_after
            else None,
        ) from error


def _cookie_name() -> str:
    return f"{get_auth_config().effective_session_cookie_name}_passkey"


def _browser(request: Request) -> str:
    return request.cookies.get(_cookie_name(), "")


def _begin_browser(request: Request, response: Response) -> str:
    browser = _browser(request) or secrets.token_urlsafe(32)
    config = get_auth_config().passkeys
    set_cookie(
        response,
        _cookie_name(),
        browser,
        config.challenge_lifetime_seconds if config else 300,
    )
    return browser


@passkey_router.post("/login/options", operation_id="passkey_login_options")
async def login_options(request: Request, response: Response) -> PasskeyOptions:
    with _errors():
        service = get_passkey_service()
        return await service.begin_login(
            _begin_browser(request, response), client_address(request)
        )


@passkey_router.post("/login/verify", operation_id="passkey_login_verify")
async def login_verify(
    body: PasskeyVerification, request: Request, response: Response
) -> SessionResponse:
    with _errors():
        result = await get_passkey_service().complete_login(
            body.request_id, _browser(request), body.credential, client_address(request)
        )
        if result.session is None:
            raise login_refused(result)
        set_session_cookie(response, result.session.token, result.session.expires_at)
        return SessionResponse.of(
            result.session.user, result.session.expires_at, get_access_policy()
        )


@passkey_router.get("", operation_id="passkey_list")
async def list_passkeys(credential: SentCredential) -> list[PasskeyInfo]:
    """List the current opaque session's passkeys. JWTs are not accepted."""
    with _errors():
        return await get_passkey_service().list_passkeys(credential.token)


@passkey_router.get("/accepted", operation_id="passkey_accepted")
async def accepted_passkeys(credential: SentCredential) -> dict[str, Any]:
    """The argument of ``PublicKeyCredential.signalAllAcceptedCredentials``."""
    with _errors():
        return await get_passkey_service().accepted_credentials(credential.token)


@passkey_router.post("/register/options", operation_id="passkey_register_options")
async def register_options(
    credential: SentCredential, request: Request, response: Response
) -> PasskeyOptions:
    with _errors():
        service = get_passkey_service()
        return await service.begin_registration(
            credential.token, _begin_browser(request, response)
        )


@passkey_router.post(
    "/register/verify", operation_id="passkey_register_verify", status_code=201
)
async def register_verify(
    body: PasskeyRegistration, credential: SentCredential, request: Request
) -> PasskeyInfo:
    with _errors():
        return await get_passkey_service().complete_registration(
            credential.token,
            _browser(request),
            body.request_id,
            body.credential,
            body.name,
        )


@passkey_router.patch("/{passkey_id}", operation_id="passkey_rename", status_code=204)
async def rename_passkey(
    passkey_id: int, body: PasskeyRename, credential: SentCredential
) -> None:
    with _errors():
        await get_passkey_service().rename(credential.token, passkey_id, body.name)


@passkey_router.delete("/{passkey_id}", operation_id="passkey_delete", status_code=204)
async def delete_passkey(passkey_id: int, credential: SentCredential) -> None:
    with _errors():
        await get_passkey_service().delete(credential.token, passkey_id)


@passkey_router.delete("", operation_id="passkey_delete_all", status_code=204)
async def delete_all_passkeys(credential: SentCredential) -> None:
    """Needs a sign-in within the last minutes, like every change below."""
    with _errors():
        await get_passkey_service().delete_all(credential.token)


@passkey_router.post(
    "/review/keep", operation_id="passkey_review_keep", status_code=204
)
async def keep_passkeys(credential: SentCredential) -> None:
    with _errors():
        await get_passkey_service().keep_passkeys(credential.token)


@passkey_router.post(
    "/password/disable", operation_id="passkey_password_disable", status_code=204
)
async def disable_password(credential: SentCredential) -> None:
    with _errors():
        await get_passkey_service().disable_password(credential.token)


@passkey_router.post(
    "/password/enable", operation_id="passkey_password_enable", status_code=204
)
async def enable_password(body: NewPassword, credential: SentCredential) -> None:
    with _errors():
        await get_passkey_service().enable_password(credential.token, body.new_password)
