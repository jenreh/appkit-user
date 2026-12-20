"""Tests for `appkit-auth init-db-key`."""

import logging
import stat
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from dotenv import dotenv_values

from appkit_auth.cli.db_key import init_db_key

KEY_NAME = "app-db-encryption-key"


def _assert_valid_key(env_file: Path) -> str:
    key = dotenv_values(env_file)[KEY_NAME]
    assert key is not None
    Fernet(key)
    return key


@pytest.fixture
def env_file(tmp_path: Path) -> Path:
    return tmp_path / ".env"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_creates_a_missing_env_file_readable_by_the_owner_only(
    env_file: Path,
) -> None:
    assert init_db_key(env_file) is True

    _assert_valid_key(env_file)
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600


@pytest.mark.parametrize("value", ["<your fernet encryption key here>", "", "''"])
def test_replaces_a_placeholder_and_keeps_other_lines(
    env_file: Path, value: str
) -> None:
    env_file.write_text(f"# secrets\n{KEY_NAME}={value}\napp-db-user=app\n")

    assert init_db_key(env_file) is True

    lines = env_file.read_text().splitlines()
    assert lines[0] == "# secrets"
    assert lines[2] == "app-db-user=app"
    _assert_valid_key(env_file)


def test_appends_the_key_on_its_own_line(env_file: Path) -> None:
    env_file.write_text(f"# {KEY_NAME}=commented\napp-db-user=app")

    assert init_db_key(env_file) is True

    assert dotenv_values(env_file)["app-db-user"] == "app"
    _assert_valid_key(env_file)


@pytest.mark.parametrize(
    "name", [KEY_NAME, "APP_DB_ENCRYPTION_KEY", "app_db_encryption_key"]
)
def test_never_overwrites_an_existing_key(env_file: Path, name: str) -> None:
    content = f"{name}={Fernet.generate_key().decode()}\n"
    env_file.write_text(content)

    assert init_db_key(env_file) is False

    assert env_file.read_text() == content


def test_does_not_log_the_key(env_file: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    init_db_key(env_file)

    assert _assert_valid_key(env_file) not in caplog.text
