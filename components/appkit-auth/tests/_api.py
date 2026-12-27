"""A small API that uses everything from ``appkit_auth.fastapi``."""

from typing import Annotated, Any

import httpx2
from fastapi import Depends, FastAPI

from appkit_auth.fastapi import (
    CurrentSession,
    RequiredAdmin,
    RequiredSession,
    add_cors,
    auth_router,
    client_token_router,
    clients_router,
    jwt_router,
    oauth_router,
    password_router,
    require_caller,
    require_client,
    require_permission,
    require_role,
    token_router,
    users_router,
)
from appkit_auth.sessions import IssuedSession
from appkit_auth.tokens import ClientPrincipal
from appkit_auth.users import User, UserCreate
from appkit_auth.wiring import get_session_service, get_user_service
from appkit_commons.testing import TEST_PASSWORD

COOKIE = "reflex_session"
# The address under which the browser of the tests sees the API.
HOST = "https://testserver"


def build_app() -> FastAPI:
    """All routers below ``/api``, and one guarded route for each dependency."""
    app = FastAPI()
    add_cors(app)
    for router in (
        auth_router,
        token_router,
        jwt_router,
        password_router,
        oauth_router,
        users_router,
        clients_router,
        client_token_router,
    ):
        app.include_router(router, prefix="/api")

    @app.get("/things")
    @app.post("/things")
    async def things(user: RequiredSession) -> dict[str, Any]:
        return {"email": user.email}

    @app.get("/session")
    async def session(current: CurrentSession) -> dict[str, Any]:
        return {"email": current.user.email, "expires_at": current.expires_at}

    @app.get("/admin")
    async def admin(user: RequiredAdmin) -> dict[str, Any]:
        return {"email": user.email}

    @app.get("/editors")
    async def editors(
        user: Annotated[User, Depends(require_role("editor"))],
    ) -> dict[str, Any]:
        return {"email": user.email}

    @app.get("/reports")
    async def reports(
        user: Annotated[User, Depends(require_permission("report:read"))],
    ) -> dict[str, Any]:
        return {"email": user.email}

    @app.get("/typo")
    async def typo(
        user: Annotated[User, Depends(require_permission("report:raed"))],
    ) -> dict[str, Any]:
        return {"email": user.email}

    @app.get("/apps")
    async def apps(
        client: Annotated[ClientPrincipal, Depends(require_client("report:read"))],
    ) -> dict[str, Any]:
        return {"client_id": client.client_id}

    @app.get("/either")
    @app.post("/either")
    async def either(
        caller: Annotated[
            User | ClientPrincipal, Depends(require_caller("report:read"))
        ],
    ) -> dict[str, Any]:
        match caller:
            case User():
                return {"email": caller.email}
            case _:
                return {"client_id": caller.client_id}

    return app


def open_client(app: FastAPI) -> httpx2.AsyncClient:
    """A browser or another client, with its own cookies."""
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app, client=("10.0.0.1", 1234)),
        base_url=HOST,
    )


async def add_user(email: str = "ada@example.com", **fields: Any) -> User:
    """A verified user whose password is ``TEST_PASSWORD``."""
    defaults = {"email": email, "is_verified": True, "password": TEST_PASSWORD}
    return await get_user_service().create(UserCreate(**(defaults | fields)))


async def sign_in(user: User) -> IssuedSession:
    """A session as any login creates it."""
    return await get_session_service().create(user)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def error_code(response: httpx2.Response) -> str:
    return response.json()["detail"]["code"]
