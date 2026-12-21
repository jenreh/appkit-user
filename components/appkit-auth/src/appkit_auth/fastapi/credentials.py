"""Finds out with what a request identifies itself."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Final

from fastapi import Depends, Security
from fastapi.openapi.models import APIKey, APIKeyIn
from fastapi.security import HTTPBearer
from fastapi.security.base import SecurityBase
from starlette.requests import Request

from appkit_auth.configuration import get_auth_config
from appkit_auth.fastapi.cookies import session_cookie_token
from appkit_auth.fastapi.csrf import check_origin

__all__ = ["Credential", "CredentialKind", "SentCredential"]


class CredentialKind(StrEnum):
    """Where the token comes from and what it is."""

    NONE = "none"
    COOKIE = "cookie"
    SESSION_TOKEN = "session_token"  # noqa: S105
    JWT = "jwt"


@dataclass(frozen=True, slots=True)
class Credential:
    """What the client has sent. Nothing about it is checked yet."""

    kind: CredentialKind
    token: str = field(default="", repr=False)

    @property
    def is_bearer(self) -> bool:
        return self.kind in {CredentialKind.SESSION_TOKEN, CredentialKind.JWT}


class _SessionCookie(SecurityBase):
    """Describes the cookie in the OpenAPI schema.

    ``APIKeyCookie`` wants the name at import time, when the configuration is
    not registered yet.
    """

    scheme_name = "SessionCookie"

    @property
    def model(self) -> APIKey:  # ty: ignore[incompatible-property-override]
        name = get_auth_config().effective_session_cookie_name
        return APIKey.model_validate({"in": APIKeyIn.cookie, "name": name})

    async def __call__(self) -> None:
        """Does nothing: ``read_credential`` reads the cookie."""


# Both only describe the routes in the OpenAPI schema.
COOKIE_SCHEME: Final = _SessionCookie()
BEARER_SCHEME: Final = HTTPBearer(
    scheme_name="BearerToken",
    description="A session token or a JWT access token.",
    auto_error=False,
)


def read_credential(
    request: Request,
    _cookie: Annotated[None, Security(COOKIE_SCHEME)] = None,
    _bearer: Annotated[object, Security(BEARER_SCHEME)] = None,
) -> Credential:
    """The credential of a request.

    An ``Authorization`` header rules the cookie out, even if it is unusable.
    So a request never gets the rights of a credential that its sender did not
    mean.

    Raises:
        HTTPException: 403 if a page of a foreign origin writes with the cookie.
    """
    header = request.headers.get("authorization")
    if header is not None:
        return _from_header(header)
    token = session_cookie_token(request)
    if not token:
        return Credential(CredentialKind.NONE)
    check_origin(request)
    return Credential(CredentialKind.COOKIE, token)


def _from_header(header: str) -> Credential:
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return Credential(CredentialKind.NONE)
    # The other bearer tokens are URL-safe base64 and have no dots.
    is_jwt = token.count(".") == 2  # noqa: PLR2004 - header.claims.signature
    kind = CredentialKind.JWT if is_jwt else CredentialKind.SESSION_TOKEN
    return Credential(kind, token)


type SentCredential = Annotated[Credential, Depends(read_credential)]
