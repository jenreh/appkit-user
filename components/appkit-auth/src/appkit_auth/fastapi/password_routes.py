"""Resets and changes passwords."""

from fastapi import APIRouter, Depends, HTTPException, Response, status

from appkit_auth.fastapi.cookies import clear_session_cookie
from appkit_auth.fastapi.credentials import CredentialKind, SentCredential
from appkit_auth.fastapi.dependencies import RequiredSession
from appkit_auth.fastapi.errors import api_error, documented, no_store
from appkit_auth.fastapi.schemas import (
    PasswordChangeRequest,
    ResetConfirmRequest,
    ResetRequest,
)
from appkit_auth.passwords import (
    ChangePasswordOutcome,
    ConfirmResetOutcome,
    RequestResetOutcome,
)
from appkit_auth.passwords.policy import broken_rules
from appkit_auth.wiring import get_password_reset_service

__all__ = ["password_router"]

password_router = APIRouter(
    prefix="/auth/password", tags=["auth"], dependencies=[Depends(no_store)]
)


@password_router.post(
    "/reset-request",
    operation_id="password_reset_request",
    status_code=status.HTTP_202_ACCEPTED,
    response_class=Response,
)
async def reset_request(body: ResetRequest) -> None:
    """Send a link to a registered address. The answer is always the same."""
    outcome = await get_password_reset_service().request_reset(body.email)
    if outcome is RequestResetOutcome.INVALID_EMAIL:
        raise api_error(422, "invalid_email", "This is not an email address.")


@password_router.post(
    "/reset-confirm",
    operation_id="password_reset_confirm",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=documented(400),
)
async def reset_confirm(body: ResetConfirmRequest) -> None:
    """Set a new password with the token from the link or from the login."""
    outcome = await get_password_reset_service().confirm_reset(
        body.token, body.new_password
    )
    match outcome:
        case ConfirmResetOutcome.SUCCESS:
            return
        case ConfirmResetOutcome.INVALID_PASSWORD:
            raise _weak_password(body.new_password)
        case ConfirmResetOutcome.PASSWORD_REUSED:
            raise _reused_password()
        case _:
            raise api_error(400, "invalid_token", "The token is used up or expired.")


@password_router.post(
    "/change",
    operation_id="password_change",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=documented(400, 401, 403),
)
async def change(
    body: PasswordChangeRequest,
    user: RequiredSession,
    credential: SentCredential,
    response: Response,
) -> None:
    """Change the own password. It ends all sessions, also this one."""
    outcome = await get_password_reset_service().change_password(
        user.user_id, body.current_password, body.new_password
    )
    match outcome:
        case ChangePasswordOutcome.SUCCESS:
            if credential.kind is CredentialKind.COOKIE:
                clear_session_cookie(response)
        case ChangePasswordOutcome.INVALID_PASSWORD:
            raise _weak_password(body.new_password)
        case ChangePasswordOutcome.PASSWORD_REUSED:
            raise _reused_password()
        case _:
            raise api_error(
                400, "incorrect_current_password", "The current password is wrong."
            )


def _weak_password(password: str) -> HTTPException:
    return api_error(
        422,
        "invalid_password",
        "The password does not meet the requirements.",
        rules=broken_rules(password),
    )


def _reused_password() -> HTTPException:
    return api_error(422, "password_reused", "This password was used before.")
