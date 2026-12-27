"""Tests for the administration of client apps in the UI."""

from collections.abc import Iterator

import pytest
from _events import run_handler, toast_text
from _states import Tab, add_user, open_tab, sign_in

from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_auth.wiring import get_client_service
from appkit_commons.registry import service_registry
from appkit_user.user_management.components.clients import clients_table
from appkit_user.user_management.states import ClientState


@pytest.fixture(autouse=True)
def policy(auth_database: object) -> Iterator[None]:
    service_registry().register(
        AccessPolicy(
            [
                RoleDefinition(
                    name="editor",
                    label="Editor",
                    permissions=frozenset({"report:read"}),
                )
            ]
        )
    )
    yield
    service_registry().unregister(AccessPolicy)


async def _admin_tab(*, is_admin: bool = True) -> tuple[Tab, ClientState]:
    tab = await open_tab("/admin/clients")
    await sign_in(tab, await add_user(is_admin=is_admin))
    return tab, await tab.state(ClientState)


async def _create(state: ClientState) -> None:
    form = {"name": "Billing", "permission_report:read": "on", "is_active": "on"}
    await run_handler(ClientState.create_client.fn(state, form))


async def test_creates_and_shows_the_secret_once() -> None:
    _, state = await _admin_tab()
    await ClientState.load_clients.fn(state)

    await _create(state)

    [client] = state.clients
    assert client.permissions == ["report:read"]
    assert state.grouped_permissions == {"report": ["report:read"]}
    assert state.shown_client_id == client.client_id
    assert state.shown_secret.startswith("cs_")
    ClientState.close_secret_modal.fn(state)
    assert state.shown_secret == ""


async def test_edits_rotates_and_deletes() -> None:
    _, state = await _admin_tab()
    await _create(state)
    client_id = state.clients[0].client_id
    first = state.shown_secret

    await run_handler(ClientState.open_edit_modal.fn(state, client_id))
    await run_handler(ClientState.update_client.fn(state, {"name": "Orders"}))
    await run_handler(ClientState.rotate_secret.fn(state, client_id))

    [client] = state.clients
    assert (client.name, client.permissions, client.is_active) == ("Orders", [], False)
    assert state.shown_secret not in ("", first)
    await run_handler(ClientState.delete_client.fn(state, client_id))
    assert state.clients == []


async def test_reports_errors() -> None:
    _, state = await _admin_tab()

    empty = await run_handler(ClientState.create_client.fn(state, {"name": " "}))
    unknown = await run_handler(ClientState.rotate_secret.fn(state, "cl_unknown"))

    assert "Namen" in toast_text(empty[-1])
    assert "nicht gefunden" in toast_text(unknown[-1])


async def test_only_administrators_may_change_clients() -> None:
    _, state = await _admin_tab(is_admin=False)

    await _create(state)

    assert await get_client_service().list_clients() == []


def test_the_table_renders() -> None:
    assert clients_table() is not None
