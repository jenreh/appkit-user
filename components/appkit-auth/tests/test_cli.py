"""Tests for the `appkit-auth` command line.

The commands run in a fresh interpreter inside an empty project folder, because
that is how an app calls them: nothing is configured or registered yet.
"""

import json
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from dotenv import dotenv_values
from sqlalchemy import create_engine

from appkit_auth import bootstrap as bootstrap_module
from appkit_auth import cli
from appkit_auth.database import schema
from appkit_auth.database.entities import UserEntity
from appkit_commons.registry import service_registry
from appkit_commons.testing import TEST_PASSWORD

CONFIG = """\
profile: default
app:
  version: 1.0.0
  name: test
  logging: logging.yaml
  database:
    type: sqlite
    url: sqlite+aiosqlite:///{database}
"""


def _environment(project: Path) -> dict[str, str]:
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.lower().startswith(("app-", "app_", "APP_"))
        and name not in ("PROFILES", "SECRET_PROVIDER")
    }
    return {
        **env,
        # Leave the keyring of the developer alone.
        "PYTHON_KEYRING_BACKEND": "keyring.backends.fail.Keyring",
        "XDG_STATE_HOME": str(project / "state"),
    }


def _run(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "appkit_auth.cli", *args],
        cwd=project,
        env=_environment(project),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.fixture
def empty_project(tmp_path: Path) -> Path:
    """A configured project folder whose database has no tables yet."""
    (tmp_path / "configuration").mkdir()
    (tmp_path / "configuration" / "config.yaml").write_text(
        CONFIG.format(database=(tmp_path / "app.db").as_posix())
    )
    return tmp_path


@pytest.fixture
def project(empty_project: Path) -> Path:
    engine = create_engine(f"sqlite:///{empty_project / 'app.db'}")
    UserEntity.metadata.create_all(engine)
    engine.dispose()
    return empty_project


def test_init_db_key_writes_the_env_file_of_the_current_folder(
    tmp_path: Path,
) -> None:
    result = _run(tmp_path, "init-db-key")

    assert result.returncode == 0, result.stderr
    Fernet(dotenv_values(tmp_path / ".env")["app-db-encryption-key"])


def test_init_db_key_accepts_another_env_file(tmp_path: Path) -> None:
    result = _run(tmp_path, "init-db-key", "--env-file", "other.env")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "other.env").exists()
    assert not (tmp_path / ".env").exists()


def test_bootstrap_admin_reads_the_project_configuration(project: Path) -> None:
    (project / ".env").write_text(
        f"app-admin-email=root@example.com\napp-admin-password={TEST_PASSWORD}\n"
    )

    result = _run(project, "bootstrap-admin")

    assert result.returncode == 0, result.stderr
    with sqlite3.connect(project / "app.db") as database:
        rows = database.execute("SELECT email, is_admin FROM auth_users").fetchall()
    assert rows == [("root@example.com", 1)]
    assert TEST_PASSWORD not in result.stdout + result.stderr


def test_bootstrap_admin_fails_on_a_weak_password(project: Path) -> None:
    (project / ".env").write_text(
        "app-admin-email=root@example.com\napp-admin-password=too-weak\n"
    )

    result = _run(project, "bootstrap-admin")

    assert result.returncode == 1
    assert "app-admin-password" in result.stderr
    assert "too-weak" not in result.stdout + result.stderr


def test_bootstrap_admin_needs_the_configuration_folder(tmp_path: Path) -> None:
    result = _run(tmp_path, "bootstrap-admin")

    assert result.returncode == 1
    assert "configuration/config.yaml" in result.stderr


def test_init_db_then_bootstrap_admin_sets_up_an_empty_database(
    empty_project: Path,
) -> None:
    (empty_project / ".env").write_text(
        f"app-admin-email=root@example.com\napp-admin-password={TEST_PASSWORD}\n"
    )

    for command in ("init-db", "init-db", "bootstrap-admin"):
        result = _run(empty_project, command)
        assert result.returncode == 0, result.stderr

    with sqlite3.connect(empty_project / "app.db") as database:
        rows = database.execute("SELECT email FROM auth_users").fetchall()
    assert rows == [("root@example.com",)]


def test_init_db_reports_tables_it_cannot_upgrade(project: Path) -> None:
    with sqlite3.connect(project / "app.db") as database:
        database.execute("ALTER TABLE auth_users DROP COLUMN is_verified")

    result = _run(project, "init-db")

    assert result.returncode == 1
    assert "auth_users.is_verified" in result.stderr
    assert "Traceback" not in result.stderr


def test_init_db_needs_the_configuration_folder(tmp_path: Path) -> None:
    result = _run(tmp_path, "init-db")

    assert result.returncode == 1
    assert "configuration/config.yaml" in result.stderr


AUTHENTICATION = """\
  authentication:
    server_url: http://localhost
    server_port: 3000
    roles_module: demo_roles
    public_routes: [/login]
    oauth_providers:
      - provider: github
        client_id: demo
        client_secret: secret:not-on-this-computer
"""

ROLES = """\
from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_commons.registry import service_registry

service_registry().register(AccessPolicy([RoleDefinition(name="editor", label="E")]))
"""


def _login(project: Path, email: str, password: str) -> tuple[int, str]:
    """Sign in on a terminal. Returns the exit code and all output."""
    pty = pytest.importorskip("pty", reason="needs a POSIX terminal")
    keyboard, terminal = pty.openpty()
    process = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "appkit_auth.cli", "login", email],
        cwd=project,
        env=_environment(project),
        stdin=terminal,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        # Otherwise getpass would ask on the terminal of the test run.
        start_new_session=True,
    )
    stop = threading.Timer(30, process.kill)
    stop.start()
    try:
        output = b""
        # getpass forgets what is typed before it asks.
        while not output.endswith(b"Password: ") and (byte := process.stdout.read(1)):
            output += byte
        os.write(keyboard, f"{password}\n".encode())
        output += process.stdout.read()
        return process.wait(), output.decode()
    finally:
        stop.cancel()
        process.stdout.close()
        os.close(keyboard)
        os.close(terminal)


def test_an_administrator_signs_in_and_manages_users(project: Path) -> None:
    config = project / "configuration" / "config.yaml"
    config.write_text(config.read_text() + AUTHENTICATION)
    (project / "demo_roles.py").write_text(ROLES)
    (project / ".env").write_text(
        f"app-admin-email=root@example.com\napp-admin-password={TEST_PASSWORD}\n"
    )
    assert _run(project, "bootstrap-admin").returncode == 0

    refused = _run(project, "users", "list")
    assert refused.returncode == 1
    assert refused.stdout == ""
    assert "appkit-auth login" in refused.stderr

    with sqlite3.connect(project / "app.db") as database:
        database.execute("UPDATE auth_users SET needs_password_reset = 0")
    code, output = _login(project, "root@example.com", TEST_PASSWORD)
    assert code == 0, output
    assert TEST_PASSWORD not in output

    created = _run(project, "users", "create", "ada@example.com", "--role", "editor")
    assert created.returncode == 0, created.stderr
    assert json.loads(created.stdout)["roles"] == ["editor"]

    assert _run(project, "logout").returncode == 0
    assert _run(project, "users", "list").returncode == 1


def test_users_need_the_authentication_settings(project: Path) -> None:
    result = _run(project, "users", "list")

    assert result.returncode == 1
    assert "app.authentication" in result.stderr
    assert "Traceback" not in result.stderr


def test_login_needs_the_configuration_folder(tmp_path: Path) -> None:
    result = _run(tmp_path, "login", "root@example.com")

    assert result.returncode == 1
    assert "configuration/config.yaml" in result.stderr


def test_a_command_is_required(tmp_path: Path) -> None:
    result = _run(tmp_path)

    assert result.returncode == 2
    assert "command" in result.stderr


def _exit_code(*argv: str) -> object:
    with pytest.raises(SystemExit) as stop:
        cli.main(argv)
    return stop.value.code


def test_main_writes_the_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    assert _exit_code("init-db-key") == 0
    assert (tmp_path / ".env").exists()


@pytest.mark.parametrize(
    ("error", "code"),
    [(None, 0), (bootstrap_module.BootstrapError("unusable"), 1)],
)
def test_main_configures_the_app_before_the_bootstrap(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception | None,
    code: int,
) -> None:
    calls: list[str] = []

    async def bootstrap() -> bool:
        calls.append("bootstrap")
        if error:
            raise error
        return True

    monkeypatch.chdir(project)
    monkeypatch.setattr(
        service_registry(), "configure", lambda *_, **__: calls.append("configure")
    )
    monkeypatch.setattr(bootstrap_module, "bootstrap_admin", bootstrap)

    assert _exit_code("bootstrap-admin") == code
    assert calls == ["configure", "bootstrap"]


def test_main_reports_a_missing_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    assert _exit_code("bootstrap-admin") == 1


def test_main_configures_the_app_before_creating_the_tables(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def init() -> list[str]:
        calls.append("init")
        return []

    monkeypatch.chdir(project)
    monkeypatch.setattr(
        service_registry(), "configure", lambda *_, **__: calls.append("configure")
    )
    monkeypatch.setattr(schema, "init_user_database", init)

    assert _exit_code("init-db") == 0
    assert calls == ["configure", "init"]
