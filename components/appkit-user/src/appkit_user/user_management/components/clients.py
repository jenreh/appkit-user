"""The table of the client apps, with its dialogs."""

import reflex as rx

import appkit_mantine as mn
from appkit_auth.clients import Client
from appkit_user.user_management.components.modal import form_modal
from appkit_user.user_management.states.client_states import ClientState

__all__ = ["clients_table"]


def _permission_checkbox(
    client: Client | None, permission: rx.Var[str]
) -> rx.Component:
    return mn.checkbox(
        label=permission,
        name=f"permission_{permission}",
        default_checked=(
            client.permissions.contains(permission) if client is not None else False
        ),
        size="sm",
    )


def _permission_group(client: Client | None, group: rx.Var[str]) -> rx.Component:
    return mn.stack(
        mn.divider(label=group.capitalize(), size="xs", w="100%", my="3px"),
        rx.foreach(
            ClientState.grouped_permissions[group],
            lambda permission: _permission_checkbox(client, permission),
        ),
        gap="xs",
        my="4px",
        w="100%",
    )


def _client_form_fields(client: Client | None = None) -> rx.Component:
    """Name and status on the left, permissions on the right, as for users."""
    name_and_status = mn.flex(
        mn.text_input(
            name="name",
            label="Name",
            default_value=client.name if client is not None else "",
            required=True,
            max_length=100,
            left_section=rx.icon("app-window", size=16),
        ),
        mn.stack(
            mn.divider(label="Status", size="xs", w="100%", my="xs"),
            mn.switch(
                label="Aktiv",
                name="is_active",
                default_checked=client.is_active if client is not None else True,
                size="sm",
            ),
            mn.space(h="2rem"),
            align="stretch",
            gap="xs",
            my="4px",
            w="100%",
        ),
        direction="column",
        gap="md" if client is not None else "sm",
        w="100%",
    )
    permissions = mn.scroll_area.autosize(
        mn.stack(
            rx.foreach(
                ClientState.permission_groups,
                lambda group: _permission_group(client, group),
            ),
            gap="xs",
            my="6px",
            w="100%",
        ),
        mah="60vh",
        w="100%",
        type="always",
        offset_scrollbars=True,
        p="0",
    )
    return mn.flex(
        mn.box(name_and_status, flex="1", miw="0", overflow="hidden"),
        mn.box(
            mn.text("Berechtigungen", size="sm", fw="500", mt="3px"),
            permissions,
            flex="1",
            miw="0",
            h="100%",
            overflow="hidden",
        ),
        direction="row",
        gap="md",
        w="100%",
        h="100%",
        align="flex-start",
    )


def _add_client_modal() -> rx.Component:
    return form_modal(
        title="Anwendung hinzufügen",
        opened=ClientState.add_modal_open,
        on_close=ClientState.close_add_modal,
        on_submit=ClientState.create_client,
        submit_label="Anwendung speichern",
        content=_client_form_fields(),
        loading=ClientState.is_loading,
    )


def _edit_client_modal() -> rx.Component:
    return form_modal(
        title="Anwendung bearbeiten",
        opened=ClientState.edit_modal_open,
        on_close=ClientState.close_edit_modal,
        on_submit=ClientState.update_client,
        submit_label="Anwendung aktualisieren",
        content=_client_form_fields(ClientState.selected),
        loading=ClientState.is_loading,
    )


def _secret_field(label: str, value: rx.Var[str]) -> rx.Component:
    return mn.group(
        mn.text_input(label=label, value=value, read_only=True, flex="1"),
        mn.action_icon(
            rx.icon("copy", size=16),
            on_click=rx.set_clipboard(value),
            variant="subtle",
            aria_label=f"{label} kopieren",
        ),
        align="flex-end",
        wrap="nowrap",
    )


def _secret_modal() -> rx.Component:
    return mn.modal.root(
        mn.modal.overlay(background_opacity=0.5, blur=4),
        mn.modal.content(
            mn.modal.header(
                mn.modal.title("Zugangsdaten"),
                mn.modal.close_button(),
            ),
            mn.modal.body(
                mn.stack(
                    mn.text(
                        "Kopieren Sie das Secret jetzt. "
                        "Es wird nicht noch einmal angezeigt.",
                        size="sm",
                    ),
                    _secret_field("Client-ID", ClientState.shown_client_id),
                    _secret_field("Client-Secret", ClientState.shown_secret),
                )
            ),
        ),
        opened=ClientState.shown_secret != "",
        on_close=ClientState.close_secret_modal,
        # A click next to the dialog must not throw the secret away.
        close_on_click_outside=False,
        size="lg",
        centered=True,
    )


def _rotate_button(client: Client) -> rx.Component:
    return mn.alert_dialog.root(
        mn.alert_dialog.trigger(
            mn.action_icon(
                rx.icon("key-round", size=16),
                variant="subtle",
                aria_label="Neues Secret",
            )
        ),
        mn.alert_dialog.content(
            mn.alert_dialog.title("Neues Secret erzeugen"),
            mn.alert_dialog.description(
                mn.text(
                    "Das bisherige Secret funktioniert danach sofort nicht mehr.",
                    size="sm",
                )
            ),
            mn.alert_dialog.footer(
                action_label="Erzeugen",
                on_action=ClientState.rotate_secret(client.client_id),
            ),
        ),
        centered=True,
    )


def _row(client: Client) -> rx.Component:
    return mn.table.tr(
        mn.table.td(mn.text(client.name, size="sm", fw="500")),
        mn.table.td(mn.code(client.client_id)),
        mn.table.td(
            mn.group(
                rx.foreach(
                    client.permissions,
                    lambda permission: mn.badge(permission, variant="light"),
                ),
                gap="xs",
            )
        ),
        mn.table.td(
            rx.cond(
                client.is_active,
                rx.icon("check", color="green", size=18),
                rx.icon("x", color="red", size=18),
            )
        ),
        mn.table.td(
            mn.group(
                mn.action_icon(
                    rx.icon("square-pen", size=16),
                    on_click=ClientState.open_edit_modal(client.client_id),
                    variant="subtle",
                    aria_label="Anwendung bearbeiten",
                ),
                _rotate_button(client),
                mn.delete_dialog(
                    title="Löschen bestätigen",
                    content=client.name,
                    on_click=ClientState.delete_client(client.client_id),
                    icon_button=True,
                    color="red",
                    variant="subtle",
                ),
                gap="xs",
                wrap="nowrap",
            )
        ),
    )


def clients_table() -> rx.Component:
    """Apps that sign in without a user. Show it on a page for administrators.

    Load it with ``ClientState.load_clients``.
    """
    head = ("Name", "Client-ID", "Berechtigungen", "Aktiv", "")
    return mn.stack(
        _add_client_modal(),
        _edit_client_modal(),
        _secret_modal(),
        mn.group(
            mn.button(
                "Anwendung hinzufügen",
                left_section=rx.icon("plus", size=16),
                on_click=ClientState.open_add_modal,
            ),
        ),
        mn.table(
            mn.table.thead(mn.table.tr(*(mn.table.th(title) for title in head))),
            mn.table.tbody(rx.foreach(ClientState.clients, _row)),
            highlight_on_hover=True,
            w="100%",
        ),
        w="100%",
    )
