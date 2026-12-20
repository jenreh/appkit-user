"""Tests for resetting and changing passwords over HTTP."""

import httpx2
import pytest
from _api import COOKIE, add_user, bearer, error_code, sign_in
from _fakes import FakeMailer

from appkit_auth import wiring
from appkit_auth.background import wait_for_background_work
from appkit_auth.wiring import get_login_service
from appkit_commons.testing import TEST_PASSWORD

_NEW = "Another-Passw0rd!"


@pytest.fixture
def mailer(monkeypatch: pytest.MonkeyPatch) -> FakeMailer:
    fake = FakeMailer()
    monkeypatch.setattr(wiring, "get_email_service", lambda: fake)
    return fake


async def _request_token(client: httpx2.AsyncClient, mailer: FakeMailer) -> str:
    await client.post(
        "/api/auth/password/reset-request", json={"email": "ada@example.com"}
    )
    await wait_for_background_work()
    return mailer.sent[-1]["reset_link"].rpartition("token=")[2]


class TestResetRequest:
    async def test_answer_does_not_tell_who_is_registered(
        self, client: httpx2.AsyncClient, mailer: FakeMailer
    ) -> None:
        await add_user()

        answers = [
            await client.post("/api/auth/password/reset-request", json={"email": email})
            for email in ("ada@example.com", "nobody@example.com")
        ]
        await wait_for_background_work()

        assert [answer.status_code for answer in answers] == [202, 202]
        assert answers[0].content == answers[1].content
        assert [email["to_email"] for email in mailer.sent] == ["ada@example.com"]

    async def test_malformed_address(self, client: httpx2.AsyncClient) -> None:
        response = await client.post(
            "/api/auth/password/reset-request", json={"email": "no-address"}
        )

        assert response.status_code == 422
        assert error_code(response) == "invalid_email"


class TestResetConfirm:
    async def test_sets_the_password_once(
        self, client: httpx2.AsyncClient, mailer: FakeMailer
    ) -> None:
        session = await sign_in(await add_user())
        token = await _request_token(client, mailer)
        body = {"token": token, "new_password": _NEW}

        first = await client.post("/api/auth/password/reset-confirm", json=body)
        second = await client.post("/api/auth/password/reset-confirm", json=body)

        assert first.status_code == 204
        assert second.status_code == 400
        assert error_code(second) == "invalid_token"
        login = await get_login_service().authenticate("ada@example.com", _NEW)
        assert login.user is not None
        old = await client.get("/things", headers=bearer(session.token))
        assert old.status_code == 401

    async def test_weak_password_names_the_broken_rules(
        self, client: httpx2.AsyncClient, mailer: FakeMailer
    ) -> None:
        await add_user()
        token = await _request_token(client, mailer)

        response = await client.post(
            "/api/auth/password/reset-confirm",
            json={"token": token, "new_password": "weak"},
        )

        assert response.status_code == 422
        assert error_code(response) == "invalid_password"
        assert response.json()["detail"]["rules"] == [
            "length",
            "uppercase",
            "digit",
            "special",
        ]

    async def test_reused_password(
        self, client: httpx2.AsyncClient, mailer: FakeMailer
    ) -> None:
        await add_user()
        for expected in (204, 422):
            token = await _request_token(client, mailer)
            response = await client.post(
                "/api/auth/password/reset-confirm",
                json={"token": token, "new_password": _NEW},
            )
            assert response.status_code == expected

        assert error_code(response) == "password_reused"

    async def test_unknown_token(self, client: httpx2.AsyncClient) -> None:
        response = await client.post(
            "/api/auth/password/reset-confirm",
            json={"token": "unknown", "new_password": _NEW},
        )

        assert error_code(response) == "invalid_token"


class TestChange:
    _BODY = {"current_password": TEST_PASSWORD, "new_password": _NEW}  # noqa: RUF012

    async def test_ends_all_sessions(self, client: httpx2.AsyncClient) -> None:
        user = await add_user()
        other = await sign_in(user)
        client.cookies.set(COOKIE, (await sign_in(user)).token)

        response = await client.post("/api/auth/password/change", json=self._BODY)

        assert response.status_code == 204
        assert "Max-Age=0" in response.headers["set-cookie"]
        refused = await client.get("/things", headers=bearer(other.token))
        assert refused.status_code == 401

    @pytest.mark.parametrize(
        ("change", "status", "code"),
        [
            ({"current_password": "wrong"}, 400, "incorrect_current_password"),
            ({"new_password": "weak"}, 422, "invalid_password"),
        ],
    )
    async def test_refused(
        self, client: httpx2.AsyncClient, change: dict, status: int, code: str
    ) -> None:
        session = await sign_in(await add_user())

        response = await client.post(
            "/api/auth/password/change",
            json=self._BODY | change,
            headers=bearer(session.token),
        )

        assert response.status_code == status
        assert error_code(response) == code
        me = await client.get("/things", headers=bearer(session.token))
        assert me.status_code == 200

    async def test_needs_an_approved_user(self, client: httpx2.AsyncClient) -> None:
        session = await sign_in(await add_user(is_verified=False))

        anonymous = await client.post("/api/auth/password/change", json=self._BODY)
        pending = await client.post(
            "/api/auth/password/change", json=self._BODY, headers=bearer(session.token)
        )

        assert anonymous.status_code == 401
        assert pending.status_code == 403
