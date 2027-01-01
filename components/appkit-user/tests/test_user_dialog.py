"""The columns of the dialog to add and edit a user."""

from appkit_user.user_management.components.user import user_form_fields


def test_roles_of_apps_that_are_not_selected_stay_in_the_form() -> None:
    """Only inputs in the page are submitted, and a missing role is taken away."""
    dialog = str(user_form_fields())

    assert "available_apps" in dialog
    assert '? "block" : "none"' in dialog


def test_an_app_has_a_checkbox_for_its_access_role() -> None:
    dialog = str(user_form_fields())

    assert "access_role" in dialog
    assert "select_app" in dialog
