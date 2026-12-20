"""The password of the demo users."""

from pathlib import Path

import pytest
from dotenv import dotenv_values

from appkit_auth.passwords.policy import broken_rules
from notes_api.seed import PASSWORD_ENTRY, demo_password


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
