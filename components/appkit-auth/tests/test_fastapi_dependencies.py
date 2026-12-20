"""Tests for the FastAPI dependencies that authenticate a request."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import FastAPI, HTTPException
from starlette.requests import Request
from starlette.testclient import TestClient

from appkit_auth.fastapi import RequiredSession, dependencies, require_session
from appkit_auth.sessions import SessionStatus, SessionValidationResult
from appkit_auth.users import User

_COOKIE = "reflex_session"

# Tokens can contain characters that the frontend cookie library
# percent-encodes, and Starlette does not decode cookies.
_RAW_TOKEN = "a;b%c#d!e"
_ENCODED_TOKEN = "a%3Bb%25c%23d!e"


class _StubValidator:
    """Stands in for the module-level ``SessionValidator`` singleton."""

    def __init__(self, result: SessionValidationResult) -> None:
        self.result = result
        self.calls: list[str] = []

    async def validate(
        self, session_id: str, user_id: int = 0
    ) -> SessionValidationResult:
        self.calls.append(session_id)
        return self.result


def _http_scope(
    path: str = "/api", method: str = "GET", cookie: str | None = None
) -> dict[str, Any]:
    headers: list[tuple[bytes, bytes]] = [(b"host", b"example.com")]
    if cookie is not None:
        headers.append((b"cookie", cookie.encode()))
    return {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "scheme": "http",
        "server": ("example.com", 80),
        "client": ("1.2.3.4", 1234),
    }


def _valid_result(
    user_id: int = 7, is_verified: bool = True
) -> SessionValidationResult:
    return SessionValidationResult(
        SessionStatus.VALID,
        user=User(
            user_id=user_id,
            name="Ada",
            email="ada@example.com",
            is_verified=is_verified,
        ),
    )


@pytest.fixture
def validator() -> Iterator[_StubValidator]:
    """Replace the singleton validator; defaults to "no such session"."""
    stub = _StubValidator(SessionValidationResult(SessionStatus.ABSENT))
    with patch.object(dependencies, "_VALIDATOR", stub):
        yield stub


# ---------------------------------------------------------------------------
# require_session
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_require_session_returns_the_user(validator: _StubValidator) -> None:
    validator.result = _valid_result(user_id=7)
    request = Request(_http_scope("/api/me", cookie=f"{_COOKIE}=tok"))

    user = await require_session(request)

    assert user.user_id == 7
    assert user.email == "ada@example.com"
    assert validator.calls == ["tok"]


@pytest.mark.asyncio
async def test_require_session_decodes_percent_encoded_cookie(
    validator: _StubValidator,
) -> None:
    validator.result = _valid_result()
    request = Request(_http_scope("/api/me", cookie=f"{_COOKIE}={_ENCODED_TOKEN}"))

    await require_session(request)

    assert validator.calls == [_RAW_TOKEN]


@pytest.mark.asyncio
async def test_require_session_without_cookie_raises_401(
    validator: _StubValidator,
) -> None:
    request = Request(_http_scope("/api/me"))

    with pytest.raises(HTTPException) as exc_info:
        await require_session(request)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Missing or invalid session."
    # Cookie auth, so no browser-triggering challenge header.
    assert exc_info.value.headers is None
    assert validator.calls == [""]


@pytest.mark.parametrize(
    "status", [SessionStatus.EXPIRED, SessionStatus.ERROR, SessionStatus.ABSENT]
)
@pytest.mark.asyncio
async def test_require_session_with_unusable_session_raises_401(
    status: SessionStatus, validator: _StubValidator
) -> None:
    validator.result = SessionValidationResult(status)
    request = Request(_http_scope("/api/me", cookie=f"{_COOKIE}=stale"))

    with pytest.raises(HTTPException) as exc_info:
        await require_session(request)

    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_require_session_rejects_valid_status_without_user(
    validator: _StubValidator,
) -> None:
    """A VALID result carrying no user must still be refused, not returned."""
    validator.result = SessionValidationResult(SessionStatus.VALID, user=None)
    request = Request(_http_scope("/api/me", cookie=f"{_COOKIE}=tok"))

    with pytest.raises(HTTPException) as exc_info:
        await require_session(request)

    assert exc_info.value.status_code == 401


def test_required_session_resolves_through_fastapi(
    validator: _StubValidator,
) -> None:
    """``RequiredSession`` must really wire the dependency into the route."""
    api = FastAPI()

    @api.get("/me")
    async def me(current: RequiredSession) -> dict[str, Any]:
        return {"user_id": current.user_id, "name": current.name}

    client = TestClient(api)
    client.cookies.set(_COOKIE, "tok")

    validator.result = _valid_result(user_id=7)
    ok = client.get("/me")
    assert ok.status_code == 200
    assert ok.json() == {"user_id": 7, "name": "Ada"}

    validator.result = SessionValidationResult(SessionStatus.ABSENT)
    client.cookies.clear()
    denied = client.get("/me")
    assert denied.status_code == 401
    assert denied.json()["detail"] == "Missing or invalid session."
    assert "www-authenticate" not in {k.lower() for k in denied.headers}


@pytest.mark.asyncio
async def test_require_session_pending_user_raises_403(
    validator: _StubValidator,
) -> None:
    validator.result = _valid_result(is_verified=False)
    request = Request(_http_scope("/api/me", cookie=f"{_COOKIE}=tok"))

    with pytest.raises(HTTPException) as exc_info:
        await require_session(request)

    assert exc_info.value.status_code == 403
