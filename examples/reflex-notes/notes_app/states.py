"""The state of the notes page."""

from collections.abc import AsyncGenerator
from typing import Any

import reflex as rx

from appkit_auth.users import User
from appkit_auth.wiring import get_access_policy
from appkit_user.authentication.decorators import is_authenticated
from appkit_user.authentication.states import UserSession
from notes_app import notes
from notes_app.notes import MAX_LENGTH, Note
from notes_app.roles import READ_NOTES, WRITE_NOTES

_REFUSED = "Your role does not allow this."


class NoteRow(Note):
    """A note and whether the page shows its delete button."""

    can_delete: bool


class NotesState(rx.State):
    """Shows and changes the notes.

    `is_authenticated` checks the session in the database before a handler runs. Which
    role the user has, is up to the handler.
    """

    rows: list[NoteRow] = []
    # Only hides the form. `add` checks the permission again, because a client can send
    # every event.
    can_write: bool = False

    @rx.event
    @is_authenticated
    async def load(self) -> None:
        user = await self._user()
        self.can_write = _may(user, WRITE_NOTES)
        await self._show_notes(user)

    @rx.event
    @is_authenticated
    async def add(self, form: dict[str, Any]) -> AsyncGenerator[Any]:
        user = await self._user()
        if not _may(user, WRITE_NOTES):
            yield rx.toast.error(_REFUSED)
            return
        text = str(form.get("text", "")).strip()
        if not 0 < len(text) <= MAX_LENGTH:
            yield rx.toast.error(f"A note needs 1 to {MAX_LENGTH} characters.")
            return
        await notes.add_note(user, text)
        await self._show_notes(user)

    @rx.event
    @is_authenticated
    async def delete(self, note_id: int) -> AsyncGenerator[Any]:
        user = await self._user()
        if not _may(user, WRITE_NOTES):
            yield rx.toast.error(_REFUSED)
            return
        try:
            await notes.delete_note(user, note_id)
        except notes.NotYourNoteError:
            yield rx.toast.error("Only the author can delete this note.")
        except notes.NoteNotFoundError:
            yield rx.toast.info("This note is gone already.")
        await self._show_notes(user)

    async def _user(self) -> User:
        """The signed-in user, whom `is_authenticated` has just read again."""
        user = (await self.get_state(UserSession)).user
        if user is None:
            raise RuntimeError("Call this only in a handler with is_authenticated")
        return user

    async def _show_notes(self, user: User) -> None:
        if not _may(user, READ_NOTES):
            self.rows = []
            return
        self.rows = [
            NoteRow(**note.model_dump(), can_delete=_may_delete(user, note))
            for note in await notes.list_notes()
        ]


def _may(user: User, permission: str) -> bool:
    return get_access_policy().allows(user, permission)


def _may_delete(user: User, note: Note) -> bool:
    return _may(user, WRITE_NOTES) and note.may_be_deleted_by(user)
