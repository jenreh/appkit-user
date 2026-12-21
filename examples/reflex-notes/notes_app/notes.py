"""The notes of the app: the table, the rules and the functions that use them.

Nothing here knows about Reflex. The table refers to `auth_users`, which belongs to
appkit-auth.
"""

from typing import Any

from pydantic import BaseModel
from sqlalchemy import Engine, ForeignKey, String, event, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from appkit_auth.database import UserEntity
from appkit_auth.users import User
from appkit_commons.database.entities import Base, Entity
from appkit_commons.database.session import get_asyncdb_session

MAX_LENGTH = 500


class NoteEntity(Entity, Base):
    """One note. It is deleted together with its author."""

    __tablename__ = "notes"

    text: Mapped[str] = mapped_column(String(MAX_LENGTH))
    author_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE")
    )


class Note(BaseModel):
    """A note as the rest of the app sees it."""

    note_id: int
    text: str
    author_id: int
    author: str

    def may_be_deleted_by(self, user: User) -> bool:
        return _may_delete(user, self.author_id)


class NoteNotFoundError(Exception):
    """There is no note with this id."""


class NotYourNoteError(Exception):
    """The note belongs to another user."""


@event.listens_for(Engine, "connect")
def _enforce_foreign_keys(connection: Any, _record: Any) -> None:
    """SQLite ignores `ON DELETE CASCADE` without this setting."""
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")
    cursor.close()


async def create_note_table() -> None:
    """Create the table if it is missing. `auth_users` has to exist already.

    This is enough for an example. Use Alembic in an app whose tables change.
    """
    async with get_asyncdb_session() as session:
        connection = await session.connection()
        await connection.run_sync(
            Base.metadata.create_all, tables=[Base.metadata.tables["notes"]]
        )


async def list_notes() -> list[Note]:
    """All notes, the newest one first."""
    async with get_asyncdb_session() as session:
        rows = await session.execute(
            select(NoteEntity, UserEntity.name)
            .join(UserEntity, UserEntity.id == NoteEntity.author_id)
            .order_by(NoteEntity.id.desc())
        )
        return [_to_note(entity, author) for entity, author in rows]


async def add_note(author: User, text: str) -> Note:
    async with get_asyncdb_session() as session:
        entity = NoteEntity(text=text, author_id=author.user_id)
        session.add(entity)
        await session.flush()
        return _to_note(entity, author.name)


async def delete_note(user: User, note_id: int) -> None:
    """Delete a note.

    Raises:
        NoteNotFoundError: If there is no such note.
        NotYourNoteError: If the user is neither the author nor an administrator.
    """
    async with get_asyncdb_session() as session:
        entity = await _find(session, note_id)
        if not _may_delete(user, entity.author_id):
            raise NotYourNoteError
        await session.delete(entity)


def _may_delete(user: User, author_id: int) -> bool:
    """Only the author and administrators may delete a note."""
    return user.is_admin or user.user_id == author_id


async def _find(session: AsyncSession, note_id: int) -> NoteEntity:
    entity = await session.get(NoteEntity, note_id)
    if entity is None:
        raise NoteNotFoundError
    return entity


def _to_note(entity: NoteEntity, author: str | None) -> Note:
    return Note(
        note_id=entity.id,
        text=entity.text,
        author_id=entity.author_id,
        author=author or "",
    )
