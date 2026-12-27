"""The password of the demo users."""

import logging

import pytest

from appkit_auth.login import LoginOutcome
from appkit_auth.passwords import broken_rules
from appkit_auth.wiring import (
    get_client_service,
    get_login_service,
    get_user_service,
)
from notes_app.notes import list_notes
from notes_app.roles import READ_NOTES
from notes_app.seed import DEMO_PASSWORD, main, seed


def test_demo_password_meets_the_rules() -> None:
    assert not broken_rules(DEMO_PASSWORD)


async def test_second_run_keeps_the_data(database: None) -> None:
    users = await get_user_service().list_users()
    notes = await list_notes()

    await seed("Another-password-1")

    assert await get_user_service().list_users() == users
    assert await list_notes() == notes


async def test_registers_one_demo_app(database: None) -> None:
    await seed(DEMO_PASSWORD)

    [app] = await get_client_service().list_clients()

    assert (app.name, app.permissions) == ("Reporting", [READ_NOTES])


async def test_demo_users_sign_in_with_the_demo_password(database: None) -> None:
    """Users from an earlier run with another password get the demo password."""
    await main()

    result = await get_login_service().authenticate("erin@example.com", DEMO_PASSWORD)

    assert result.outcome == LoginOutcome.SUCCESS


async def test_log_names_no_password(
    database: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        await main()

    assert DEMO_PASSWORD not in caplog.text
