"""The guards and what each demo user may do."""

from typing import Any

import pytest
import reflex as rx

from appkit_auth.users import User
from appkit_auth.wiring import get_user_service
from appkit_user.authentication.decorators import GUARD_ATTRIBUTE
from notes_app import notes
from notes_app.states import NotesState


async def _user(name: str) -> User:
    users = await get_user_service().list_users()
    return next(user for user in users if user.email == f"{name}@example.com")


@pytest.fixture
def state(monkeypatch: pytest.MonkeyPatch, database: None) -> Any:
    """Call it with the name of a demo user."""

    async def sign_in(name: str) -> NotesState:
        user = await _user(name)

        async def current(_self: NotesState) -> User:
            return user

        monkeypatch.setattr(NotesState, "_user", current)
        return NotesState(_reflex_internal_init=True)

    return sign_in


async def _run(handler: rx.EventHandler, state: NotesState, *args: Any) -> list[Any]:
    """Run the body of a handler, without the guard in front of it."""
    return [event async for event in handler.fn.__wrapped__(state, *args)]


@pytest.mark.parametrize("name", ["load", "add", "delete"])
def test_every_handler_checks_the_session(name: str) -> None:
    handler = NotesState.event_handlers[name]
    assert getattr(handler.fn, GUARD_ATTRIBUTE) == "is_authenticated"


async def test_viewer_reads_but_does_not_write(state: Any) -> None:
    page = await state("vic")

    await NotesState.event_handlers["load"].fn.__wrapped__(page)
    refused = await _run(NotesState.event_handlers["add"], page, {"text": "Hello"})

    assert page.can_write is False
    assert len(page.rows) == 3
    assert not any(row.can_delete for row in page.rows)
    assert len(refused) == 1


async def test_editor_deletes_only_own_notes(state: Any) -> None:
    page = await state("erin")
    await _run(NotesState.event_handlers["add"], page, {"text": " Hello "})
    own = page.rows[0]
    foreign = next(row for row in page.rows if row.author == "Ada Admin")

    await _run(NotesState.event_handlers["delete"], page, own.note_id)
    refused = await _run(NotesState.event_handlers["delete"], page, foreign.note_id)

    assert own.text == "Hello"
    assert own.can_delete
    assert not foreign.can_delete
    assert len(refused) == 1
    assert own.note_id not in [row.note_id for row in page.rows]
    assert foreign.note_id in [row.note_id for row in page.rows]


async def test_notes_of_a_deleted_user_are_gone(database: None) -> None:
    """Otherwise the next user with the same id would own them."""
    await get_user_service().delete((await _user("erin")).user_id)
    assert {note.author for note in await notes.list_notes()} == {"Ada Admin"}
