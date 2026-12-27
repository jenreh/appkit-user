"""The pages of the app. Importing this module registers them."""

import reflex as rx

import appkit_mantine as mn
from appkit_user.authentication.templates import authenticated_page
from appkit_user.user_management.components import (
    clients_table,
    user_profile_view,
    users_table,
)
from appkit_user.user_management.pages import (
    create_login_page,
    create_password_reset_confirm_page,
    create_password_reset_request_page,
    create_welcome_page,
)
from appkit_user.user_management.states import ClientState, UserState
from notes_app.layout import app_layout, public_layout
from notes_app.notes import MAX_LENGTH
from notes_app.roles import EDITOR, VIEWER
from notes_app.states import NoteRow, NotesState

# These pages come from appkit-user and are open to everyone.
create_login_page(public_layout)
create_password_reset_request_page(public_layout)
create_password_reset_confirm_page(public_layout)
# Users who signed up with OAuth wait here until an administrator approves them.
create_welcome_page(public_layout)


@authenticated_page(
    route="/", title="Notes", template=app_layout, on_load=NotesState.load
)
def notes_page() -> rx.Component:
    return mn.stack(
        mn.title("Notes", order=1),
        rx.cond(NotesState.can_write, _note_form()),
        rx.foreach(NotesState.rows, _note_card),
    )


def _note_form() -> rx.Component:
    return rx.form(
        mn.group(
            mn.text_input(
                name="text",
                custom_attrs={"aria-label": "New note"},
                placeholder="New note",
                max_length=MAX_LENGTH,
                required=True,
                flex=1,
            ),
            mn.button("Add", type="submit"),
        ),
        on_submit=NotesState.add,
        reset_on_submit=True,
    )


def _note_card(note: NoteRow) -> rx.Component:
    return mn.card(
        mn.group(
            mn.stack(
                mn.text(note.text),
                mn.text(note.author, size="sm", c="dimmed"),
                gap=0,
                flex=1,
            ),
            rx.cond(
                note.can_delete,
                mn.button(
                    "Delete",
                    variant="subtle",
                    color="red",
                    on_click=NotesState.delete(note.note_id),
                    custom_attrs={"aria-label": f"Delete the note {note.text}"},
                ),
            ),
        ),
        with_border=True,
    )


@authenticated_page(route="/profile", title="Profile", template=app_layout)
def profile_page() -> rx.Component:
    return user_profile_view()


@authenticated_page(
    route="/admin/users",
    title="Users",
    template=app_layout,
    admin_only=True,
    on_load=[UserState.set_available_roles([EDITOR, VIEWER]), UserState.load_users],
)
def users_page() -> rx.Component:
    return users_table()


@authenticated_page(
    route="/admin/clients",
    title="Apps",
    template=app_layout,
    admin_only=True,
    on_load=ClientState.load_clients,
)
def clients_page() -> rx.Component:
    return clients_table()
