"""Tests for the place where the command line keeps its session."""

import logging
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import override

import pytest
from _keyrings import MemoryKeyring, use_keyring
from keyring.backend import KeyringBackend
from keyring.backends import fail, null
from keyring.errors import KeyringLocked

from appkit_auth.cli.session_store import (
    delete_token,
    read_token,
    save_token,
    session_file,
)


class LockedKeyring(MemoryKeyring):
    @override
    def get_password(self, service: str, username: str) -> str | None:
        raise KeyringLocked("locked")

    @override
    def set_password(self, service: str, username: str, password: str) -> None:
        raise KeyringLocked("locked")

    @override
    def delete_password(self, service: str, username: str) -> None:
        raise KeyringLocked("locked")


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return folder


@pytest.fixture
def memory() -> Iterator[MemoryKeyring]:
    with use_keyring(MemoryKeyring()) as backend:
        yield backend


def test_the_keyring_holds_the_token(memory: MemoryKeyring, project: Path) -> None:
    save_token("first")
    save_token("second")

    assert memory.entries == {("appkit-auth", str(project.resolve())): "second"}
    assert read_token() == "second"
    assert not session_file().exists()

    delete_token()
    assert memory.entries == {}
    assert read_token() == ""
    delete_token()


def test_each_project_has_its_own_token(
    memory: MemoryKeyring, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_token("token")

    monkeypatch.chdir(tmp_path)

    assert read_token() == ""


@pytest.mark.parametrize("backend", [fail.Keyring, null.Keyring, LockedKeyring])
def test_a_private_file_replaces_an_unusable_keyring(
    backend: type[KeyringBackend], caplog: pytest.LogCaptureFixture
) -> None:
    with use_keyring(backend()), caplog.at_level(logging.WARNING):
        save_token("token")

        assert read_token() == "token"
        assert stat.S_IMODE(session_file().stat().st_mode) == 0o600
        assert str(session_file()) in caplog.text
        assert "token" not in caplog.text.replace(str(session_file()), "")

        delete_token()
        assert not session_file().exists()
        assert read_token() == ""


def test_only_the_latest_login_counts(memory: MemoryKeyring) -> None:
    save_token("old")
    with use_keyring(fail.Keyring()):
        save_token("file")
    assert read_token() == "file"

    save_token("new")

    assert read_token() == "new"
    assert not session_file().exists()


def test_says_that_a_keyring_is_locked(caplog: pytest.LogCaptureFixture) -> None:
    with use_keyring(LockedKeyring()):
        assert read_token() == ""

    assert "can't be read: locked" in caplog.text
