"""Signs users in with an identity provider.

The browser visits these routes itself, so they answer with redirects.
"""

import logging
from typing import Annotated, Final
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, status
from starlette.requests import Request
from starlette.responses import RedirectResponse

from appkit_auth.configuration import get_auth_config
from appkit_auth.fastapi.cookies import clear_cookie, set_cookie, set_session_cookie
from appkit_auth.fastapi.errors import NO_STORE, api_error, documented, no_store
from appkit_auth.oauth import OAuthLoginError, OAuthLoginService
from appkit_auth.public_path import public_path, safe_redirect_path
from appkit_auth.wiring import get_oauth_login_service

__all__ = ["oauth_router"]

logger = logging.getLogger(__name__)

oauth_router = APIRouter(
    prefix="/auth/oauth", tags=["auth"], dependencies=[Depends(no_store)]
)

_CALLBACK: Final = "appkit_auth_oauth_callback"
_ACCESS_DENIED: Final = "access_denied"


def _service(request: Request) -> OAuthLoginService:
    """The service with the callback address of this router.

    Only the path comes from the request. The ``Host`` header is chosen by the
    client, so the rest comes from the configuration.
    """

    def callback_url(provider: str) -> str:
        path = request.url_for(_CALLBACK, provider=provider).path
        return f"{get_auth_config().own_origin}{public_path(path)}"

    return get_oauth_login_service(callback_url)


type _Service = Annotated[OAuthLoginService, Depends(_service)]


def _known_provider(provider: str, service: _Service) -> str:
    if provider not in service.enabled_providers():
        raise api_error(
            404, "unsupported_provider", "This identity provider is not supported."
        )
    return provider


type _Provider = Annotated[str, Depends(_known_provider)]


@oauth_router.get("/providers", operation_id="oauth_providers")
async def providers(service: _Service) -> list[str]:
    """The providers for which the login page can show a button."""
    return service.enabled_providers()


@oauth_router.get(
    "/{provider}/login",
    operation_id="oauth_login",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
    responses=documented(404),
)
async def login(
    provider: _Provider,
    service: _Service,
    next: str = "",  # noqa: A002 - name of the query parameter
) -> RedirectResponse:
    """Send the browser to the provider. ``next`` is a path of the frontend."""
    started = await service.begin(provider)
    response = _redirect(started.url)
    set_cookie(
        response,
        _state_cookie(),
        f"{started.state}.{quote(safe_redirect_path(next), safe='')}",
        get_auth_config().session_timeout * 60,
    )
    return response


@oauth_router.get(
    "/{provider}/callback",
    name=_CALLBACK,
    operation_id="oauth_callback",
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
    responses=documented(404),
)
async def callback(  # noqa: PLR0913 - the parameters of the provider
    provider: _Provider,
    service: _Service,
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    """The provider sends the browser back to here."""
    expected_state, _, target = request.cookies.get(_state_cookie(), "").partition(".")
    if error:
        # The text is up to the sender, so only a fixed code is shown.
        logger.warning("%s refused the login: %r", provider, error)
        return _failed(_ACCESS_DENIED if error == _ACCESS_DENIED else "provider_error")
    try:
        finished = await service.complete(provider, code, state, expected_state)
    except OAuthLoginError as refusal:
        logger.warning("OAuth login refused: %s", refusal.code)
        return _failed(refusal.code)
    except Exception:
        # A page with a server error would be a dead end for the user.
        logger.exception("OAuth login failed: provider=%s", provider)
        return _failed(OAuthLoginError.code)

    # The cookie is not signed, so the target is checked again.
    path = safe_redirect_path(unquote(target)) or "/"
    response = _redirect(f"{get_auth_config().effective_frontend_url}{path}")
    clear_cookie(response, _state_cookie())
    session = finished.session
    set_session_cookie(response, session.token, session.expires_at)
    return response


def _failed(code: str) -> RedirectResponse:
    frontend = get_auth_config().effective_frontend_url
    response = _redirect(f"{frontend}/login?error={code}")
    clear_cookie(response, _state_cookie())
    return response


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status.HTTP_302_FOUND, headers=dict(NO_STORE))


def _state_cookie() -> str:
    return f"{get_auth_config().effective_session_cookie_name}_oauth"
