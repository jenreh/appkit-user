from typing import Any

import reflex as rx

import appkit_mantine as mn
from appkit_auth.users.domain import User
from appkit_user.user_management.apps import AppEntry, RoleGroup
from appkit_user.user_management.components.modal import form_modal
from appkit_user.user_management.states.user_states import UserState


def role_checkbox(
    user: User | None, role: dict[str, str], is_edit_mode: bool = False
) -> rx.Component:
    """Checkbox for a role in the user form."""
    name = role.get("name")
    label = role.get("label", "")
    description = role.get("description", "")

    chk = mn.checkbox(
        label=label,
        name=f"role_{name}",
        default_checked=(
            user.roles.contains(name)
            if is_edit_mode and user.roles is not None
            else False
        ),
        size="sm",
    )

    return rx.cond(
        name,
        mn.box(
            rx.cond(
                description & (description != ""),
                mn.tooltip(
                    chk,
                    label=description,
                ),
                chk,
            ),
            w="100%",
        ),
        rx.fragment(),
    )


def _role_group(
    group_name: str | rx.Var,
    roles: list[dict[str, str]],
    user: User | None,
) -> rx.Component:
    """A group of roles with a headline."""
    return mn.stack(
        mn.divider(label=group_name, size="xs", w="100%", my="3px"),
        rx.foreach(
            roles,
            lambda role: role_checkbox(
                user=user, role=role, is_edit_mode=user is not None
            ),
        ),
        gap="xs",
        my="4px",
        w="100%",
    )


def _column(title: str, *content: rx.Component, **props: Any) -> rx.Component:
    """A column of the dialog that scrolls below its title."""
    return mn.box(
        mn.text(title, size="sm", fw="500", mt="3px"),
        mn.scroll_area.autosize(
            mn.stack(*content, gap="xs", my="6px", w="100%"),
            mah="60vh",
            w="100%",
            type="auto",
            offset_scrollbars=True,
            p="0",
        ),
        flex="1",
        miw="0",
        h="100%",
        overflow="hidden",
        **props,
    )


def _app_row(app: AppEntry, user: User | None) -> rx.Component:
    """An app: the checkbox gives access, and a click on the row shows its roles."""
    is_selected = UserState.selected_app == app.access_role
    return mn.group(
        mn.checkbox(
            name=f"role_{app.access_role}",
            default_checked=(
                user.roles.contains(app.access_role) if user is not None else False
            ),
            size="sm",
            custom_attrs={"aria-label": app.name},
        ),
        mn.unstyled_button(
            mn.text(app.name, size="sm", truncate="end"),
            flex="1",
            miw="0",
            py="8px",
            custom_attrs={"aria-pressed": is_selected},
        ),
        rx.icon("chevron-right", size=16, opacity=rx.cond(is_selected, "1", "0.35")),
        # Clicks on the checkbox and the button arrive here too.
        on_click=UserState.select_app(app.access_role),
        gap="sm",
        px="sm",
        wrap="nowrap",
        bg=rx.cond(is_selected, "var(--mantine-primary-color-light)", "transparent"),
        style={"cursor": "pointer", "borderRadius": "var(--mantine-radius-sm)"},
    )


def _app_roles(app: AppEntry, user: User | None) -> rx.Component:
    """The roles of an app, hidden unless the app is selected.

    They stay in the page, because the form submits only inputs that are there.
    """

    def render_group(group: RoleGroup) -> rx.Component:
        return _role_group(group.name, group.roles, user)

    return mn.box(
        rx.cond(
            app.groups.length() > 0,
            mn.stack(rx.foreach(app.groups, render_group), gap="xs"),
            mn.text("Diese App hat keine weiteren Rollen.", size="sm", c="dimmed"),
        ),
        display=rx.cond(UserState.selected_app == app.access_role, "block", "none"),
        w="100%",
    )


def _role_columns(user: User | None) -> rx.Component:
    """The apps and the roles of the selected one, or only roles without apps."""

    def render_row(app: AppEntry) -> rx.Component:
        return _app_row(app, user)

    def render_roles(app: AppEntry) -> rx.Component:
        return _app_roles(app, user)

    def render_group(group_name: str) -> rx.Component:
        return _role_group(group_name, UserState.grouped_roles[group_name], user)

    return rx.cond(
        UserState.available_apps.length() > 0,
        rx.fragment(
            _column("Apps", rx.foreach(UserState.available_apps, render_row)),
            _column(
                "Rollen",
                rx.foreach(UserState.available_apps, render_roles),
                # Otherwise the dialog changes its height with the selected app, and
                # the apps move away below the pointer.
                mih="calc(60vh + 2rem)",
            ),
        ),
        _column(
            "Berechtigungen", rx.foreach(UserState.sorted_group_names, render_group)
        ),
    )


def user_form_fields(user: User | None = None) -> rx.Component:
    """Reusable form fields for user add/update dialogs."""
    is_edit_mode = user is not None

    # Basic user fields
    basic_fields = [
        mn.form.input(
            type="hidden",
            name="user_id",
            default_value=user.user_id.to_string() if is_edit_mode else "",
            display="none",
        ),
        mn.text_input(
            name="name",
            label="Name",
            default_value=user.name if is_edit_mode else "",
            required=True,
            left_section=rx.icon("user", size=16),
        ),
        mn.text_input(
            name="email",
            label="Email",
            description="Die E-Mail-Adresse des Benutzers, wird für die Anmeldung verwendet.",  # noqa: E501
            default_value=user.email if is_edit_mode else "",
            required=True,
            left_section=rx.icon("mail", size=16),
            type="email",
            # pattern matches what was in form_field
            pattern=r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$",
        ),
        mn.password_input(
            name="password",
            label="Passwort" if is_edit_mode else "Initiales Passwort",
            description="Leer lassen, um das aktuelle Passwort beizubehalten",
            default_value="",
            required=False,
            left_section=rx.icon("lock", size=16),
        ),
    ]

    # Status switches (default active for new users)
    # They should be visible in both Add and Edit modes
    status_fields = [
        mn.stack(
            mn.divider(label="Status", size="xs", w="100%", my="xs"),
            mn.switch(
                label="Aktiv",
                name="is_active",
                default_checked=(
                    user.is_active
                    if is_edit_mode and user.is_active is not None
                    else True  # Default True for new users
                ),
                size="sm",
            ),
            mn.switch(
                label="Verifiziert",
                name="is_verified",
                default_checked=(
                    user.is_verified
                    if is_edit_mode and user.is_verified is not None
                    else True  # Default True for new users created by admin
                ),
                size="sm",
            ),
            mn.switch(
                label="Superuser",
                name="is_admin",
                default_checked=(
                    user.is_admin
                    if is_edit_mode and user.is_admin is not None
                    else False
                ),
                size="sm",
            ),
            mn.space(h="2rem"),
            align="stretch",
            gap="xs",
            my="4px",
            w="100%",
        ),
    ]

    # Combine all fields
    left_fields = basic_fields + status_fields

    return mn.flex(
        # Left column: inputs and status (non-scrolling)
        mn.box(
            mn.flex(
                *left_fields,
                direction="column",
                gap="md" if is_edit_mode else "sm",
                w="100%",
            ),
            flex="1",
            miw="0",
            overflow="hidden",
        ),
        _role_columns(user),
        direction={"base": "column", "sm": "row"},
        gap="md",
        w="100%",
        h="100%",
        align={"base": "stretch", "sm": "flex-start"},
    )


def loading() -> rx.Component:
    """Loading indicator for the users table."""
    return mn.table.tr(
        mn.table.td(
            mn.group(
                mn.loader(size="sm"),
                mn.text("Lade Benutzer...", size="sm"),
                align="center",
                justify="center",
                gap="xs",
            ),
            col_span=6,
            style={"textAlign": "center"},
        ),
    )


def _dialog_size() -> rx.Var:
    """Three columns need more room than two."""
    return rx.cond(UserState.available_apps.length() > 0, "60rem", "lg")


def add_user_modal() -> rx.Component:
    """Modal for adding a new user."""
    return form_modal(
        title="Benutzer hinzufügen",
        opened=UserState.add_modal_open,
        on_close=UserState.close_add_modal,
        on_submit=UserState.create_user,
        submit_label="Benutzer speichern",
        content=user_form_fields(),
        loading=UserState.is_loading,
        size=_dialog_size(),
    )


def edit_user_modal() -> rx.Component:
    """Modal for editing an existing user."""
    return form_modal(
        title="Benutzer bearbeiten",
        opened=UserState.edit_modal_open,
        on_close=UserState.close_edit_modal,
        on_submit=UserState.update_user,
        submit_label="Benutzer aktualisieren",
        content=user_form_fields(user=UserState.selected_user),
        loading=UserState.is_loading,
        size=_dialog_size(),
    )


def add_user_button(
    label: str = "Benutzer hinzufügen",
    icon: str = "plus",
    icon_size: int = 16,
    **kwargs: Any,
) -> rx.Component:
    return mn.button(
        label,
        left_section=rx.icon(icon, size=icon_size),
        on_click=UserState.open_add_modal,
        **kwargs,
    )


def search_user_input() -> rx.Component:
    return mn.text_input(
        placeholder="Benutzer suchen...",
        left_section=rx.icon("search", size=16),
        left_section_pointer_events="none",
        value=UserState.search_filter,
        on_change=UserState.set_search_filter,
        size="sm",
        w="18rem",
    )


def pending_only_switch() -> rx.Component:
    """Toggle that limits the table to users awaiting approval."""
    return mn.switch(
        label=rx.cond(
            UserState.pending_count > 0,
            "Nur ausstehende (" + UserState.pending_count.to_string() + ")",
            "Nur ausstehende",
        ),
        checked=UserState.show_pending_only,
        on_change=UserState.set_show_pending_only,
        size="sm",
    )


def pending_badge(user: User) -> rx.Component:
    """Badge marking a user that awaits admin approval."""
    return rx.cond(
        ~user.is_verified,
        mn.badge("Ausstehend", color="orange", variant="light", size="sm"),
    )


def approve_user_button(
    user: User,
    icon: str = "user-check",
    icon_size: int = 16,
    **kwargs: Any,
) -> rx.Component:
    """One-click approval, shown only for users awaiting approval."""
    return rx.cond(
        ~user.is_verified,
        mn.tooltip(
            mn.action_icon(
                rx.icon(icon, size=icon_size),
                on_click=lambda: UserState.approve_user(user.user_id),
                color="green",
                aria_label="Benutzer freigeben",
                **kwargs,
            ),
            label="Benutzer freigeben",
        ),
    )


def update_user_button(
    user: User,
    icon: str = "square-pen",
    icon_size: int = 16,
    **kwargs: Any,
) -> rx.Component:
    return mn.action_icon(
        rx.icon(icon, size=icon_size),
        on_click=lambda: UserState.select_user_and_open_edit(user.user_id),
        **kwargs,
    )


def delete_user_button(user: User, **kwargs: Any) -> rx.Component:
    """Use the generic delete dialog component."""
    return mn.delete_dialog(
        title="Löschen bestätigen",
        content=rx.cond(user.email, user.email, "Unbekannter Benutzer"),
        on_click=lambda: UserState.delete_user(user.user_id),
        icon_button=True,
        color="red",
        **kwargs,
    )


def users_table_row(
    user: User, additional_components: list | None = None
) -> rx.Component:
    """Show a customer in a table row.

    Args:
        user: The user object to display
        roles: List of available roles
        additional_components: Optional list of component functions that will be
                              called with (user=user, roles=roles) and rendered
                              to the left of the edit button
    """
    if additional_components is None:
        additional_components = []

    # Generate additional components with the same parameters as edit/delete buttons
    rendered_additional_components = [
        component_func(user=user) for component_func in additional_components
    ]

    return mn.table.tr(
        mn.table.td(
            mn.group(
                mn.text(user.name, size="sm", fw="500", style={"whiteSpace": "nowrap"}),
                pending_badge(user),
                gap="xs",
                wrap="nowrap",
            ),
        ),
        mn.table.td(
            mn.text(user.email, size="sm", c="dimmed", style={"whiteSpace": "nowrap"}),
        ),
        mn.table.td(
            mn.center(
                rx.cond(
                    user.is_active,
                    rx.icon("check", color="green", size=18),
                    rx.icon("x", color="red", size=18),
                )
            ),
            width="72px",
        ),
        mn.table.td(
            mn.center(
                rx.cond(
                    user.is_verified,
                    rx.icon("check", color="green", size=18),
                    rx.icon("x", color="red", size=18),
                )
            ),
            width="72px",
        ),
        mn.table.td(
            mn.center(
                rx.cond(
                    user.is_admin,
                    rx.icon("check", color="green", size=18),
                    rx.icon("x", color="red", size=18),
                )
            ),
            width="72px",
        ),
        mn.table.td(
            mn.group(
                *rendered_additional_components,
                approve_user_button(user=user, variant="subtle"),
                update_user_button(user=user, variant="subtle"),
                delete_user_button(
                    user=user,
                    variant="subtle",
                ),
                gap="xs",
                wrap="nowrap",
                align="center",
            ),
            width="1%",
            style={"whiteSpace": "nowrap"},
        ),
    )


def user_table_view(additional_components: list | None = None) -> rx.Component:
    def render_user_row(user: User) -> rx.Component:
        """Render a single user row - avoids capturing in lambda."""
        return users_table_row(
            user=user,
            additional_components=additional_components,
        )

    return mn.table(
        mn.table.thead(
            mn.table.tr(
                mn.table.th(mn.text("Name", size="sm", fw="700")),
                mn.table.th(mn.text("Email", size="sm", fw="700")),
                mn.table.th(
                    mn.text("Aktiv", size="sm", fw="700"),
                    style={"textAlign": "center"},
                ),
                mn.table.th(
                    mn.text("Verifiziert", size="sm", fw="700"),
                    style={"textAlign": "center"},
                ),
                mn.table.th(
                    mn.text("Admin", size="sm", fw="700"),
                    style={"textAlign": "center"},
                ),
                mn.table.th(mn.text("", size="sm")),
                style=mn.sticky_header_style,
            ),
        ),
        mn.table.tbody(
            rx.cond(
                UserState.is_loading,
                loading(),
                rx.foreach(
                    UserState.filtered_users,
                    render_user_row,
                ),
            )
        ),
        sticky_header=True,
        sticky_header_offset="0px",
        striped=False,
        highlight_on_hover=True,
        highlight_on_hover_color=rx.color_mode_cond(
            light="gray.0",
            dark="dark.8",
        ),
        w="100%",
    )


def users_table(additional_components: list | None = None) -> rx.Component:
    """Create a users table with optional additional components.

    Args:
        roles: List of available roles for user management
        additional_components: Optional list of component functions that will be
                              rendered to the left of the edit button for each user.
                              Each function will be called with (user=user, roles=roles)
    """
    if additional_components is None:
        additional_components = []

    return mn.stack(
        add_user_modal(),
        edit_user_modal(),
        mn.flex(
            add_user_button(),
            search_user_input(),
            pending_only_switch(),
            w="100%",
            mb="md",
            gap="12px",
            align="center",
        ),
        user_table_view(additional_components=additional_components),
        w="100%",
    )
