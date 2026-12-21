"""The errors of this adapter, in one format."""

from collections.abc import Mapping
from typing import Any

from fastapi import HTTPException, Response
from pydantic import BaseModel

from appkit_auth.passwords import PasswordRule

__all__ = [
    "NO_STORE",
    "ErrorDetail",
    "ErrorResponse",
    "api_error",
    "documented",
    "no_store",
]

NO_STORE: Mapping[str, str] = {"Cache-Control": "no-store"}


class ErrorDetail(BaseModel):
    """What went wrong.

    ``code`` is fixed, so a client can decide by it. ``message`` is meant for
    developers and may change.
    """

    code: str
    message: str
    # With "password_reset_required": lets the user set a new password.
    reset_token: str | None = None
    # With "invalid_password": the requirements that are not met.
    rules: list[PasswordRule] | None = None


class ErrorResponse(BaseModel):
    """Body of every error, except for the 422 of a malformed request."""

    detail: ErrorDetail


def api_error(
    status_code: int,
    code: str,
    message: str,
    *,
    headers: Mapping[str, str] | None = None,
    **extra: Any,
) -> HTTPException:
    """An error in the format of ``ErrorResponse``."""
    detail = ErrorDetail(code=code, message=message, **extra)
    return HTTPException(
        status_code=status_code,
        detail=detail.model_dump(mode="json", exclude_none=True),
        headers={**NO_STORE, **(headers or {})},
    )


def documented(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """Describes the errors of a route in the OpenAPI schema."""
    return {code: {"model": ErrorResponse} for code in status_codes}


def no_store(response: Response) -> None:
    """Router dependency: answers about a user must not be cached."""
    response.headers.update(NO_STORE)
