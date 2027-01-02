"""Public confirmation page for an email link opened on another device."""

import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.responses import HTMLResponse

from appkit_auth.fastapi.csrf import check_origin
from appkit_auth.fastapi.errors import no_store
from appkit_auth.login.approval import APPROVAL_PATH
from appkit_auth.wiring import get_email_login_approval

email_approval_router = APIRouter(
    prefix=APPROVAL_PATH, dependencies=[Depends(check_origin), Depends(no_store)]
)
_PAGE = Path(__file__).with_name("email_login_approval.html")


@email_approval_router.get("", include_in_schema=False)
async def approval_page() -> HTMLResponse:
    # Mail scanners may visit this page. Only the explicit POST changes an attempt.
    if get_email_login_approval() is None:
        raise HTTPException(404)
    nonce = secrets.token_urlsafe(24)
    return HTMLResponse(
        _PAGE.read_text(encoding="utf-8").replace("__SCRIPT_NONCE__", nonce),
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; "
                "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            ),
        },
    )


@email_approval_router.post("", include_in_schema=False)
async def confirm(request: Request) -> dict[str, bool]:
    service = get_email_login_approval()
    if service is None:
        raise HTTPException(404)
    async with request.form(max_fields=3, max_files=0, max_part_size=256) as form:
        token = form.get("token")
        code = form.get("code")
        method = form.get("method")
    if (
        not isinstance(token, str)
        or not 1 <= len(token) <= 64
        or not isinstance(code, str)
        or len(code) > 16
        or method not in ("passkey", "password")
    ):
        return {"approved": False}
    return {"approved": await service.approve(token, code, method)}
