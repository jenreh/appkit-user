"""The password of the demo users."""

from pathlib import Path

import pytest
from dotenv import dotenv_values

from appkit_auth.passwords.policy import broken_rules
from appkit_auth.wiring import get_user_service
from notes_app.notes import list_notes
from notes_app.seed import PASSWORD_ENTRY, demo_password, seed


def test_random_password_is_kept_in_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(PASSWORD_ENTRY, raising=False)

    password = demo_password()

    assert dotenv_values(".env") == {PASSWORD_ENTRY: password}
    assert not broken_rules(password)
    assert demo_password() != password  # random, until .env is loaded


def test_existing_password_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(PASSWORD_ENTRY, "Chosen-before-1")
    assert demo_password() == "Chosen-before-1"


async def test_second_run_changes_nothing(database: None) -> None:
    users = await get_user_service().list_users()
    notes = await list_notes()

    await seed("Another-password-1")

    assert await get_user_service().list_users() == users
    assert await list_notes() == notes
