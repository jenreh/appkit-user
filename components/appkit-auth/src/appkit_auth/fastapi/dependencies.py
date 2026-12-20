"""FastAPI dependencies that authenticate a request."""

import logging
from typing import Annotated, Final

from fastapi import Depends, HTTPException, status
from starlette.requests import Request

from appkit_auth.fastapi.cookies import session_cookie_token
from appkit_auth.sessions.services import SessionValidator
from appkit_auth.users.domain import User, is_pending_approval

logger = logging.getLogger(__name__)

_VALIDATOR: Final = SessionValidator()


async def require_session(request: Request) -> User:
    """Resolve the session cookie of a REST request to its user.

    Args:
        request: The incoming request carrying the session cookie.

    Returns:
        The authenticated user.

    Raises:
        HTTPException: 401 when the session is missing, expired or
            unverifiable. Cookie auth, so no ``WWW-Authenticate`` challenge.
            403 when the user still awaits admin approval.
    """
    result = await _VALIDATOR.validate(session_cookie_token(request))
    if result.is_valid and result.user is not None:
        if is_pending_approval(result.user):
            logger.warning(
                "REST request of pending user_id=%s denied: path=%s",
                result.user.user_id,
                request.url.path,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access not granted.",
            )
        return result.user

    logger.warning(
        "REST request denied: path=%s status=%s", request.url.path, result.status
    )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid session.",
    )


type RequiredSession = Annotated[User, Depends(require_session)]
