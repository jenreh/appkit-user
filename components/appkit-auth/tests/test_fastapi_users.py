"""Tests for managing users over HTTP."""

import httpx2
import pytest
from _api import add_user, bearer, error_code, sign_in

from appkit_auth.access import AccessPolicy
from appkit_auth.wiring import get_login_service, get_user_service
from appkit_commons.testing import TEST_PASSWORD


@pytest.fixture
async def admin(client: httpx2.AsyncClient) -> httpx2.AsyncClient:
    """The client of an administrator."""
    session = await sign_in(await add_user("admin@x.de", is_admin=True))
    client.headers.update(bearer(session.token))
    return client


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/users"),
        ("POST", "/api/users"),
        ("GET", "/api/users/1"),
        ("PATCH", "/api/users/1"),
        ("DELETE", "/api/users/1"),
        ("POST", "/api/users/1/approve"),
        ("GET", "/api/roles"),
    ],
)
async def test_only_administrators(
    client: httpx2.AsyncClient, method: str, path: str
) -> None:
    session = await sign_in(await add_user(roles=["admin", "user"]))

    anonymous = await client.request(method, path, json={"email": "new@x.de"})
    user = await client.request(
        method, path, json={"email": "new@x.de"}, headers=bearer(session.token)
    )

    assert anonymous.status_code == 401
    assert user.status_code == 403
    assert len(await get_user_service().list_users()) == 1


async def test_create(admin: httpx2.AsyncClient) -> None:
    response = await admin.post(
        "/api/users",
        json={
            "email": "new@x.de",
            "name": "New",
            "password": TEST_PASSWORD,
            "is_verified": True,
        },
    )

    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["roles"] == ["user"]
    assert "password" not in response.json()
    login = await get_login_service().authenticate("new@x.de", TEST_PASSWORD)
    assert login.user is not None
    assert login.user.user_id == response.json()["user_id"]


@pytest.mark.parametrize(
    "change",
    [{"email": "no-address"}, {"email": None}, {"user_id": 7}, {"admin": True}],
)
async def test_create_refuses_malformed_requests(
    admin: httpx2.AsyncClient, change: dict
) -> None:
    response = await admin.post("/api/users", json={"email": "new@x.de"} | change)

    assert response.status_code == 422
    assert len(await get_user_service().list_users()) == 1


async def test_address_in_use(admin: httpx2.AsyncClient) -> None:
    user = await add_user()

    created = await admin.post("/api/users", json={"email": "ada@example.com"})
    updated = await admin.patch(
        f"/api/users/{user.user_id}", json={"email": "admin@x.de"}
    )

    for response in (created, updated):
        assert response.status_code == 409
        assert error_code(response) == "email_used"


async def test_weak_password(admin: httpx2.AsyncClient) -> None:
    user = await add_user()

    created = await admin.post(
        "/api/users", json={"email": "new@x.de", "password": "short"}
    )
    updated = await admin.patch(
        f"/api/users/{user.user_id}", json={"password": "short"}
    )

    for response in (created, updated):
        assert response.status_code == 422
        assert error_code(response) == "invalid_password"
        assert "length" in response.json()["detail"]["rules"]
    assert await get_user_service().find_by_email("new@x.de") is None


async def test_undeclared_role(
    admin: httpx2.AsyncClient,
    policy: AccessPolicy,  # noqa: ARG001
) -> None:
    response = await admin.post(
        "/api/users", json={"email": "new@x.de", "roles": ["edtor"]}
    )

    assert response.status_code == 422
    assert error_code(response) == "unknown_role"
    assert "edtor" in response.json()["detail"]["message"]


async def test_list_in_pages(admin: httpx2.AsyncClient) -> None:
    for name in ("c", "b"):
        await add_user(f"{name}@x.de")

    everybody = await admin.get("/api/users")
    page = await admin.get("/api/users", params={"limit": 1, "offset": 1})

    assert [user["email"] for user in everybody.json()] == [
        "admin@x.de",
        "b@x.de",
        "c@x.de",
    ]
    assert [user["email"] for user in page.json()] == ["b@x.de"]


@pytest.mark.parametrize("query", [{"limit": 0}, {"limit": 1000}, {"offset": -1}])
async def test_list_refuses_odd_pages(admin: httpx2.AsyncClient, query: dict) -> None:
    assert (await admin.get("/api/users", params=query)).status_code == 422


async def test_update_changes_only_the_given_fields(admin: httpx2.AsyncClient) -> None:
    user = await add_user(name="Ada", avatar_url="https://x.de/a.png")
    path = f"/api/users/{user.user_id}"

    response = await admin.patch(path, json={"name": "Ada L."})

    assert response.status_code == 200
    expected = user.model_copy(update={"name": "Ada L."})
    assert (await admin.get(path)).json() == response.json() == expected.model_dump()


async def test_lost_rights_end_the_sessions(admin: httpx2.AsyncClient) -> None:
    user = await add_user(roles=["editor"])
    session = await sign_in(user)

    await admin.patch(f"/api/users/{user.user_id}", json={"roles": []})

    response = await admin.get("/things", headers=bearer(session.token))
    assert response.status_code == 401


async def test_delete(admin: httpx2.AsyncClient) -> None:
    user = await add_user()

    response = await admin.delete(f"/api/users/{user.user_id}")

    assert response.status_code == 204
    assert (await admin.get(f"/api/users/{user.user_id}")).status_code == 404


async def test_approve(admin: httpx2.AsyncClient) -> None:
    user = await add_user(is_verified=False)
    session = await sign_in(user)

    response = await admin.post(f"/api/users/{user.user_id}/approve")

    assert response.status_code == 200
    assert response.json()["is_verified"] is True
    things = await admin.get("/things", headers=bearer(session.token))
    assert things.status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/users/999"),
        ("PATCH", "/api/users/999"),
        ("DELETE", "/api/users/999"),
        ("POST", "/api/users/999/approve"),
    ],
)
async def test_unknown_user(admin: httpx2.AsyncClient, method: str, path: str) -> None:
    response = await admin.request(method, path, json={})

    assert response.status_code == 404
    assert error_code(response) == "user_not_found"


async def test_role_catalog(
    admin: httpx2.AsyncClient,
    policy: AccessPolicy,  # noqa: ARG001
) -> None:
    response = await admin.get("/api/roles")

    assert response.status_code == 200
    assert response.json()[0] == {
        "name": "editor",
        "label": "Editor",
        "description": "",
        "group": "default",
        "permissions": ["report:read"],
    }
    assert [role["name"] for role in response.json()] == ["editor", "guest"]
