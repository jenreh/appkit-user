"""The REST routes of the notes. Each one names the permission that it needs."""

from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, StringConstraints

from appkit_auth.fastapi import require_caller, require_permission
from appkit_auth.tokens import ClientPrincipal
from appkit_auth.users import User
from notes_api import notes
from notes_api.notes import MAX_LENGTH, Note
from notes_api.roles import READ_NOTES, WRITE_NOTES

router = APIRouter(prefix="/notes", tags=["notes"])

# The parameter of a route is the signed-in user. Without a valid session the client gets
# 401, and without the permission 403. The route does not run then.
type NoteReader = Annotated[User, Depends(require_permission(READ_NOTES))]
type NoteWriter = Annotated[User, Depends(require_permission(WRITE_NOTES))]


# A signed-in user or a client app, so that another service can call the route too.
type ReadingCaller = Annotated[
    User | ClientPrincipal, Depends(require_caller(READ_NOTES))
]


class NoteCount(BaseModel):
    count: int


class NoteRequest(BaseModel):
    text: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LENGTH),
    ]


class NoteResponse(BaseModel):
    note_id: int
    text: str
    author: str
    # Tells the frontend whether to show the delete button. The route checks it again.
    can_delete: bool

    @classmethod
    def of(cls, note: Note, user: User) -> Self:
        return cls(
            note_id=note.note_id,
            text=note.text,
            author=note.author,
            can_delete=note.may_be_deleted_by(user),
        )


@router.get("")
async def list_notes(user: NoteReader) -> list[NoteResponse]:
    return [NoteResponse.of(note, user) for note in await notes.list_notes()]


@router.get("/count")
async def count_notes(_caller: ReadingCaller) -> NoteCount:
    return NoteCount(count=len(await notes.list_notes()))


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_note(body: NoteRequest, user: NoteWriter) -> NoteResponse:
    return NoteResponse.of(await notes.add_note(user, body.text), user)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(note_id: int, user: NoteWriter) -> None:
    # The permission is valid for all notes. Whose note it is, is a second question.
    try:
        await notes.delete_note(user, note_id)
    except notes.NoteNotFoundError as error:
        raise _error(404, "note_not_found", "There is no such note.") from error
    except notes.NotYourNoteError as error:
        raise _error(403, "not_your_note", "This note is not yours.") from error


def _error(status_code: int, code: str, message: str) -> HTTPException:
    """An error in the same form as the ones of appkit-auth."""
    return HTTPException(status_code, detail={"code": code, "message": message})
