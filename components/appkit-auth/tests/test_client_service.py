"""Tests for the registered client apps and the client credentials grant."""

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.access import AccessPolicy
from appkit_auth.clients import (
    ClientCreate,
    ClientNotFoundError,
    ClientUpdate,
    GrantRefusedError,
    UnknownPermissionError,
)
from appkit_auth.configuration import JwtConfig
from appkit_auth.database.entities import AuthClientEntity
from appkit_auth.wiring import (
    get_auth_config,
    get_client_grant_service,
    get_client_service,
    get_jwt_service,
)

Database = async_sessionmaker[AsyncSession]


@pytest.fixture(autouse=True)
def jwt_config(monkeypatch: pytest.MonkeyPatch) -> None:
    config = JwtConfig.model_validate({"signing_key": "a" * 32, "audience": "api"})
    monkeypatch.setattr(get_auth_config(), "jwt", config)


@pytest.fixture(autouse=True)
def _database(auth_database: Database, policy: AccessPolicy) -> None:
    """Every test works on the test database, with the roles of the app."""


async def _create(*permissions: str) -> tuple[str, str]:
    created = await get_client_service().create(
        ClientCreate(name="Billing", permissions=list(permissions))
    )
    return created.client.client_id, created.secret


async def _refused(client_id: str, secret: str, scope: str = "") -> GrantRefusedError:
    with pytest.raises(GrantRefusedError) as refusal:
        await get_client_grant_service().grant(client_id, secret, scope)
    return refusal.value


class TestManagement:
    async def test_stores_only_a_hash(self, auth_database: Database) -> None:
        client_id, secret = await _create("report:read")

        async with auth_database() as session:
            row = await session.get_one(AuthClientEntity, 1)

        assert row.client_id == client_id
        assert secret not in row.secret_hash
        assert client_id.startswith("cl_")
        assert secret.startswith("cs_")

    async def test_lists_updates_and_deletes(self) -> None:
        client_id, _ = await _create()
        service = get_client_service()

        changed = await service.update(
            client_id, ClientUpdate(name="Orders", is_active=False)
        )

        assert (changed.name, changed.is_active) == ("Orders", False)
        assert await service.list_clients() == [changed]
        await service.delete(client_id)
        assert await service.list_clients() == []
        with pytest.raises(ClientNotFoundError):
            await service.get(client_id)
        with pytest.raises(ClientNotFoundError):
            await service.delete(client_id)
        with pytest.raises(ClientNotFoundError):
            await service.rotate_secret(client_id)

    async def test_refuses_undeclared_permissions(self) -> None:
        client_id, _ = await _create()

        with pytest.raises(UnknownPermissionError):
            await _create("report:delete")
        with pytest.raises(UnknownPermissionError):
            await get_client_service().update(
                client_id, ClientUpdate(permissions=["report:delete"])
            )


class TestGrant:
    async def test_names_the_client_and_its_permissions(self) -> None:
        client_id, secret = await _create("report:read")

        token = await get_client_grant_service().grant(client_id, secret)

        principal = get_jwt_service().verify_client(token.access_token)
        assert principal.client_id == client_id
        assert principal.permissions == {"report:read"}
        assert token.scope == "report:read"
        assert (await get_client_service().get(client_id)).last_used_at is not None
        assert get_jwt_service().verify(token.access_token) is None

    async def test_refuses_a_wrong_secret(self) -> None:
        client_id, secret = await _create()

        assert (await _refused(client_id, "cs_wrong")).code == "invalid_client"
        assert (await _refused("cl_unknown", secret)).code == "invalid_client"
        assert (await _refused("x\x00", secret)).code == "invalid_client"

    async def test_rotating_ends_the_old_secret(self) -> None:
        client_id, old = await _create()

        new = (await get_client_service().rotate_secret(client_id)).secret

        assert (await _refused(client_id, old)).code == "invalid_client"
        assert await get_client_grant_service().grant(client_id, new)

    async def test_refuses_a_disabled_client(self) -> None:
        client_id, secret = await _create()
        await get_client_service().update(client_id, ClientUpdate(is_active=False))

        assert (await _refused(client_id, secret)).code == "invalid_client"

    async def test_refuses_more_than_the_client_has(self) -> None:
        client_id, secret = await _create()

        refusal = await _refused(client_id, secret, "report:read")

        assert refusal.code == "invalid_scope"

    async def test_locks_after_repeated_failures(self) -> None:
        client_id, secret = await _create()
        limit = get_auth_config().login_rate_limit.max_attempts

        for _ in range(limit):
            await _refused(client_id, "cs_wrong")
        refusal = await _refused(client_id, secret)

        assert refusal.retry_after > timedelta(0).seconds
