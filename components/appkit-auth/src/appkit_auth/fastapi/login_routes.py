"""Signs users in and out."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from starlette.requests import Request

from appkit_auth.configuration import get_auth_config
from appkit_auth.fastapi.cookies import (
    clear_session_cookie,
    seconds_until,
    set_session_cookie,
)
from appkit_auth.fastapi.credentials import CredentialKind, SentCredential
from appkit_auth.fastapi.csrf import check_origin
from appkit_auth.fastapi.dependencies import CurrentSession, not_authenticated
from appkit_auth.fastapi.errors import api_error, documented, no_store
from appkit_auth.fastapi.schemas import (
    LoginRequest,
    ProlongedResponse,
    SessionResponse,
    TokenResponse,
)
from appkit_auth.login import LoginOutcome, LoginResult
from appkit_auth.sessions import IssuedSession
from appkit_auth.wiring import (
    get_access_policy,
    get_jwt_service,
    get_login_service,
    get_session_service,
)

__all__ = ["auth_router", "token_router"]

auth_router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(no_store)])
token_router = APIRouter(
    prefix="/auth", tags=["auth"], dependencies=[Depends(no_store)]
)

_REFUSALS = {
    LoginOutcome.LOCKED: (429, "Too many failed attempts. Try again later."),
    LoginOutcome.INVALID_CREDENTIALS: (401, "Email address or password is wrong."),
    LoginOutcome.INACTIVE: (403, "This account has been deactivated."),
    LoginOutcome.NOT_VERIFIED: (403, "This account has not been approved yet."),
    LoginOutcome.PASSWORD_RESET_REQUIRED: (403, "Set a new password first."),
}


@auth_router.post(
    "/login",
    operation_id="auth_login",
    responses=documented(401, 403, 429),
    # A foreign page could otherwise sign the browser in to its own account.
    dependencies=[Depends(check_origin)],
)
async def login(
    body: LoginRequest, request: Request, response: Response
) -> SessionResponse:
    """Sign in with a password. The session is in a cookie, not in the answer."""
    session = await _sign_in(request, body.email, body.password)
    set_session_cookie(response, session.token, session.expires_at)
    return SessionResponse.of(session.user, session.expires_at, get_access_policy())


@auth_router.post(
    "/logout",
    operation_id="auth_logout",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=documented(403),
)
async def logout(credential: SentCredential, response: Response) -> None:
    """End the session. An ended or unknown session is not an error."""
    if credential.kind is CredentialKind.JWT:
        if service := get_jwt_service():
            await service.end_session(credential.token)
        return
    await get_session_service().revoke(credential.token)
    if credential.kind is CredentialKind.COOKIE:
        clear_session_cookie(response)


@auth_router.get("/me", operation_id="auth_me", responses=documented(401))
async def me(current: CurrentSession) -> SessionResponse:
    """The signed-in user, who may still await approval (``is_verified``)."""
    return SessionResponse.of(current.user, current.expires_at, get_access_policy())


@auth_router.post(
    "/session/prolong", operation_id="auth_prolong", responses=documented(400, 401, 403)
)
async def prolong(
    credential: SentCredential, request: Request, response: Response
) -> ProlongedResponse:
    """Give the session its full lifetime again."""
    if credential.kind is CredentialKind.JWT:
        raise api_error(
            status.HTTP_400_BAD_REQUEST,
            "use_refresh",
            "An access token can't be prolonged. Use the refresh token.",
        )
    expires_at = await get_session_service().prolong(credential.token)
    if expires_at is None:
        raise not_authenticated(request, credential, "nothing to prolong")
    if credential.kind is CredentialKind.COOKIE:
        set_session_cookie(response, credential.token, expires_at)
    return ProlongedResponse(expires_at=expires_at)


@token_router.post(
    "/token", operation_id="auth_token", responses=documented(401, 403, 429)
)
async def token(
    form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request
) -> TokenResponse:
    """Sign a client in that is no browser. It sends the token with each request."""
    session = await _sign_in(request, form.username, form.password)
    return TokenResponse(
        access_token=session.token, expires_in=seconds_until(session.expires_at)
    )


async def _sign_in(request: Request, email: str, password: str) -> IssuedSession:
    if get_auth_config().email_login_approval.enabled:
        raise api_error(
            403, "approval_required", "Confirm the sign-in from its email first."
        )
    result = await get_login_service().login(email, password, client_address(request))
    if result.session is None:
        raise login_refused(result)
    return result.session


def client_address(request: Request) -> str:
    """Who is locked after too many failures.

    Behind a proxy, the server has to take the address from the forwarded
    headers. Otherwise all users share the address of the proxy.
    """
    return request.client.host if request.client else ""


def login_refused(result: LoginResult) -> HTTPException:
    """The answer to a login that was not successful."""
    status_code, message = _REFUSALS[result.outcome]
    return api_error(
        status_code,
        result.outcome.value,
        message,
        headers=(
            {"Retry-After": str(result.retry_after)} if result.retry_after else None
        ),
        reset_token=result.reset_token or None,
    )
