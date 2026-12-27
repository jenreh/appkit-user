"""The app: the routes of appkit-auth, the notes and the JavaScript frontend."""

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

import notes_api.configuration  # noqa: F401  loads the settings
import notes_api.roles  # noqa: F401  registers the roles
from appkit_auth.fastapi import (
    auth_router,
    client_token_router,
    clients_router,
    passkey_router,
    users_router,
)
from appkit_auth.startup import user_database_lifespan
from notes_api import routes
from notes_api.notes import create_note_table

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    async with user_database_lifespan():  # creates or upgrades the auth_* tables
        await create_note_table()
        yield


app = FastAPI(title="Team notes", lifespan=lifespan)


@app.middleware("http")
async def use_localhost(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # Uvicorn prints 127.0.0.1, but browsers refuse the passkeys of `localhost` there.
    if request.url.hostname == "127.0.0.1":
        return RedirectResponse(str(request.url.replace(hostname="localhost")))
    return await call_next(request)


app.include_router(auth_router, prefix="/api")
app.include_router(passkey_router, prefix="/api")
app.include_router(users_router, prefix="/api")
# Apps that sign in without a user: administrators register them, then they get tokens.
app.include_router(clients_router, prefix="/api")
app.include_router(client_token_router, prefix="/api")
app.include_router(routes.router, prefix="/api")

# The last one, because it answers every path that no route has. The files are public,
# so they must not contain data.
app.mount("/", StaticFiles(directory=FRONTEND, html=True))
