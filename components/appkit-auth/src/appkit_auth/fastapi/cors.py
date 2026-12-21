"""Lets the frontend on another origin call the API."""

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from appkit_auth.configuration import get_auth_config

__all__ = ["add_cors"]


def add_cors(app: FastAPI) -> None:
    """Allow requests with cookies from exactly the ``trusted_origins``.

    The protection against foreign writes uses the same list. Register the
    configuration before you call this.
    """
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_auth_config().trusted_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["*"],
        expose_headers=["Retry-After"],
    )
