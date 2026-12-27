"""Tests for the commands that manage users and roles."""

import argparse
import getpass
import io
import json
import logging
import sys
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from _keyrings import MemoryKeyring, use_keyring
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth import cli, unit_of_work, wiring
from appkit_auth.access import AccessPolicy
from appkit_auth.cli import admin
from appkit_auth.cli.session_store import read_token, save_token
from appkit_auth.configuration import AuthConfiguration
from appkit_auth.database.entities import UserSessionEntity
from appkit_auth.users import User, UserCreate, UserNotFoundError, UserUpdate
from appkit_auth.wiring import get_session_service, get_user_service
from appkit_commons.registry import service_registry
from appkit_commons.testing import TEST_PASSWORD

type Database = async_sessionmaker[AsyncSession]
type Invoke = Callable[..., Awaitable[Any]]

_ADMIN = "root@example.com"

ROLES_MODULE = """\
from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_commons.registry import service_registry

service_registry().register(
    AccessPolicy(
        [RoleDefinition(name="editor", label="Editor", permissions={"report:read"})]
    )
)
"""


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The current folder is a project. Its session is in a keyring of the test."""
    folder = tmp_path / "project"
    folder.mkdir()
    monkeypatch.chdir(folder)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    with use_keyring(MemoryKeyring()):
        yield folder


@pytest.fixture
def invoke(
    auth_database: Database,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> Invoke:
    """Runs a command line in the event loop of the test."""
    parsed: list[tuple[str, argparse.Namespace]] = []
    monkeypatch.setattr(cli, "_configure_admin", lambda: True)
    monkeypatch.setattr(
        admin, "run", lambda command, args: parsed.append((command, args)) or 0
    )

    async def call(*argv: str) -> Any:
        args = cli._parser().parse_args(argv)
        args.run(args)
        return await admin.execute(*parsed.pop())

    return call


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A terminal. The last entry is what the user types as the password."""
    typed = [TEST_PASSWORD]
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: typed[-1])
    return typed


async def _add_user(email: str, **fields: Any) -> User:
    values = {"password": TEST_PASSWORD, "is_verified": True, **fields}
    return await get_user_service().create(UserCreate(email=email, **values))


@pytest.fixture
async def signed_in(auth_database: Database) -> User:  # noqa: ARG001
    user = await _add_user(_ADMIN, is_admin=True)
    save_token((await get_session_service().create(user)).token)
    return user


@pytest.fixture
def roles_module(project: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Writes the module of the app that declares the roles."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "modules", dict(sys.modules))

    def write(source: str = ROLES_MODULE, name: str = "app_roles") -> None:
        (project / "app_roles.py").write_text(source)
        config = AuthConfiguration(
            server_url="http://localhost", server_port=1, roles_module=name
        )
        monkeypatch.setattr(admin, "get_auth_config", lambda: config)

    yield write
    if service_registry().has(AccessPolicy):
        service_registry().unregister(AccessPolicy)


class TestLogin:
    async def test_saves_a_session(self, invoke: Invoke, terminal: list[str]) -> None:
        user = await _add_user(_ADMIN, is_admin=True)

        assert await invoke("login", _ADMIN) is None

        assert await get_session_service().current_user(read_token()) == user
        assert (await invoke("whoami"))["email"] == _ADMIN

    async def test_refuses_users_who_are_no_administrators(
        self, invoke: Invoke, terminal: list[str]
    ) -> None:
        user = await _add_user("bob@example.com")

        with pytest.raises(admin.CliError, match="Only administrators"):
            await invoke("login", "bob@example.com")

        assert read_token() == ""
        assert await get_session_service().revoke_all(user.user_id) == 0

    async def test_refuses_a_wrong_password(
        self, invoke: Invoke, terminal: list[str]
    ) -> None:
        await _add_user(_ADMIN, is_admin=True)
        terminal.append("wrong")

        with pytest.raises(admin.CliError, match="wrong"):
            await invoke("login", _ADMIN)

        assert read_token() == ""

    async def test_locks_an_address_after_too_many_failures(
        self, invoke: Invoke, terminal: list[str]
    ) -> None:
        await _add_user(_ADMIN, is_admin=True)
        terminal.append("wrong")
        for _ in range(wiring.get_auth_config().login_rate_limit.max_attempts):
            with pytest.raises(admin.CliError):
                await invoke("login", _ADMIN)
        terminal.append(TEST_PASSWORD)

        with pytest.raises(admin.CliError, match="Too many"):
            await invoke("login", _ADMIN)

    @pytest.mark.parametrize(
        ("fields", "message"),
        [
            ({"is_active": False}, "deactivated"),
            ({"is_verified": False}, "not been approved"),
            ({"needs_password_reset": True}, "new password"),
        ],
    )
    async def test_refuses_accounts_that_may_not_sign_in(
        self, invoke: Invoke, terminal: list[str], fields: dict, message: str
    ) -> None:
        await _add_user(_ADMIN, is_admin=True, **fields)

        with pytest.raises(admin.CliError, match=message):
            await invoke("login", _ADMIN)

    async def test_needs_a_terminal(
        self, invoke: Invoke, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(f"{TEST_PASSWORD}\n"))

        with pytest.raises(admin.CliError, match="terminal"):
            await invoke("login", _ADMIN)

    async def test_logout_ends_the_session(
        self, invoke: Invoke, signed_in: User
    ) -> None:
        token = read_token()

        await invoke("logout")

        assert await get_session_service().current_user(token) is None
        assert read_token() == ""
        await invoke("logout")


class TestGuard:
    @pytest.mark.parametrize(
        "argv",
        [
            ("whoami",),
            ("users", "list"),
            ("users", "show", "1"),
            ("users", "create", "new@example.com"),
            ("users", "update", "1", "--admin"),
            ("users", "approve", "1"),
            ("users", "delete", "1", "--yes"),
            ("roles", "list"),
            ("roles", "grant", "1", "editor"),
            ("roles", "revoke", "1", "editor"),
        ],
        ids=" ".join,
    )
    async def test_every_command_needs_a_login(
        self, invoke: Invoke, argv: tuple[str, ...]
    ) -> None:
        user = await _add_user("bob@example.com")

        with pytest.raises(admin.CliError, match="Not signed in"):
            await invoke(*argv)

        assert await get_user_service().list_users() == [user]

    def test_only_login_and_logout_are_open(self) -> None:
        assert set(admin._OPEN_COMMANDS) == {"login", "logout"}

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            (UserUpdate(is_admin=False), "Not signed in"),
            (UserUpdate(is_active=False), "Not signed in"),
            (UserUpdate(is_verified=False), "Only administrators"),
        ],
    )
    async def test_lost_rights_count_at_once(
        self, invoke: Invoke, signed_in: User, change: UserUpdate, message: str
    ) -> None:
        await get_user_service().update(signed_in.user_id, change)

        with pytest.raises(admin.CliError, match=message):
            await invoke("users", "list")

    async def test_the_session_of_another_user_is_not_enough(
        self, invoke: Invoke
    ) -> None:
        user = await _add_user("bob@example.com")
        save_token((await get_session_service().create(user)).token)

        with pytest.raises(admin.CliError, match="Only administrators"):
            await invoke("users", "list")

    async def test_an_expired_session_is_refused_and_not_prolonged(
        self, invoke: Invoke, signed_in: User, auth_database: Database
    ) -> None:
        await _expire_in(auth_database, timedelta(minutes=-1))

        for _ in range(2):
            with pytest.raises(admin.CliError, match="Not signed in"):
                await invoke("users", "list")

    async def test_use_prolongs_the_session(
        self, invoke: Invoke, signed_in: User, auth_database: Database
    ) -> None:
        await _expire_in(auth_database, timedelta(minutes=1))

        await invoke("users", "list")

        async with auth_database() as db:
            expiry = (await db.execute(select(UserSessionEntity.expires_at))).scalar()
        assert expiry.replace(tzinfo=UTC) > datetime.now(UTC) + timedelta(minutes=20)

    async def test_a_failing_database_refuses_the_command(
        self, invoke: Invoke, signed_in: User, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail() -> None:
            raise OSError("down")

        monkeypatch.setattr(unit_of_work, "get_asyncdb_session", fail)

        with pytest.raises(admin.CliError, match="database failed"):
            await invoke("users", "list")

    async def test_each_project_has_its_own_session(
        self,
        invoke: Invoke,
        signed_in: User,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.chdir(tmp_path)

        with pytest.raises(admin.CliError, match="Not signed in"):
            await invoke("users", "list")


async def _expire_in(db: Database, delta: timedelta) -> None:
    expiry = (datetime.now(UTC) + delta).replace(tzinfo=None)
    async with db() as session, session.begin():
        await session.execute(update(UserSessionEntity).values(expires_at=expiry))


@pytest.mark.usefixtures("signed_in")
class TestUsers:
    async def test_list(self, invoke: Invoke) -> None:
        await _add_user("bob@example.com")

        users = await invoke("users", "list")
        assert [user["email"] for user in users] == ["bob@example.com", _ADMIN]
        assert "password" not in json.dumps(users).replace("needs_password_reset", "")

        page = await invoke("users", "list", "--limit", "1", "--offset", "1")
        assert [user["email"] for user in page] == [_ADMIN]

    async def test_show_by_id_and_address(self, invoke: Invoke) -> None:
        user = await _add_user("bob@example.com")

        expected = user.model_dump(mode="json")
        assert await invoke("users", "show", str(user.user_id)) == expected
        assert await invoke("users", "show", "bob@example.com") == expected

    async def test_show_unknown_user(self, invoke: Invoke) -> None:
        with pytest.raises(UserNotFoundError):
            await invoke("users", "show", "99")
        with pytest.raises(admin.CliError, match=r"no@example\.com was not found"):
            await invoke("users", "show", "no@example.com")

    async def test_create(self, invoke: Invoke) -> None:
        created = await invoke(
            *("users", "create", "ada@example.com", "--name", "Ada"),
            *("--role", "editor", "--role", "auditor"),
        )

        user = await get_user_service().find_by_email("ada@example.com")
        assert user is not None
        assert created == user.model_dump(mode="json")
        assert (user.name, user.roles) == ("Ada", ["editor", "auditor"])
        assert user.is_verified
        assert not user.is_admin

    async def test_create_refuses_a_malformed_address(self, invoke: Invoke) -> None:
        with pytest.raises(admin.CliError, match="not an email address"):
            await invoke("users", "create", "ada")

    async def test_update_changes_only_the_given_fields(self, invoke: Invoke) -> None:
        user = await _add_user("bob@example.com", name="Bob", roles=["editor"])

        changed = await invoke("users", "update", "bob@example.com", "--admin")
        assert changed == {**user.model_dump(mode="json"), "is_admin": True}

        changed = await invoke(
            *("users", "update", str(user.user_id), "--no-admin", "--no-active"),
            *("--email", "rob@example.com", "--name", "Rob", "--needs-password-reset"),
        )
        assert changed == {
            **user.model_dump(mode="json"),
            "email": "rob@example.com",
            "name": "Rob",
            "is_active": False,
            "needs_password_reset": True,
        }

    async def test_update_needs_a_change(self, invoke: Invoke) -> None:
        with pytest.raises(admin.CliError, match="what to change"):
            await invoke("users", "update", _ADMIN)

    async def test_approve(self, invoke: Invoke) -> None:
        await _add_user("bob@example.com", is_verified=False)

        assert (await invoke("users", "approve", "bob@example.com"))["is_verified"]

    async def test_delete_only_with_yes(self, invoke: Invoke) -> None:
        user = await _add_user("bob@example.com")

        with pytest.raises(admin.CliError, match=r"bob@example\.com.*--yes"):
            await invoke("users", "delete", str(user.user_id))
        assert await get_user_service().get(user.user_id) == user

        await invoke("users", "delete", str(user.user_id), "--yes")
        assert await get_user_service().find_by_email("bob@example.com") is None


@pytest.mark.usefixtures("signed_in")
class TestRoles:
    async def test_list(self, invoke: Invoke, roles_module: Any) -> None:
        roles_module()

        assert await invoke("roles", "list") == [
            {
                "name": "editor",
                "label": "Editor",
                "description": "",
                "group": "default",
                "permissions": ["report:read"],
            }
        ]

    async def test_list_needs_the_module(self, invoke: Invoke) -> None:
        with pytest.raises(admin.CliError, match="roles_module"):
            await invoke("roles", "list")

    async def test_grant_and_revoke(self, invoke: Invoke, roles_module: Any) -> None:
        roles_module()
        await _add_user("bob@example.com")

        granted = await invoke("roles", "grant", "bob@example.com", "editor")
        assert granted["roles"] == ["user", "editor"]

        revoked = await invoke("roles", "revoke", "bob@example.com", "editor")
        assert revoked["roles"] == ["user"]

    @pytest.mark.parametrize(
        "argv",
        [
            ("roles", "grant", _ADMIN, "edtor"),
            ("users", "create", "ada@example.com", "--role", "edtor"),
        ],
    )
    async def test_undeclared_roles_are_refused(
        self, invoke: Invoke, roles_module: Any, argv: tuple[str, ...]
    ) -> None:
        roles_module()

        with pytest.raises(admin.UserError, match="edtor"):
            await invoke(*argv)

    async def test_warns_if_the_names_are_not_checked(
        self, invoke: Invoke, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            await invoke("roles", "grant", _ADMIN, "anything")

        assert "not checked" in caplog.text

    @pytest.mark.parametrize(
        ("source", "name", "message"),
        [
            ("", "app_roles", "registers no AccessPolicy"),
            ("", "app_missing", "can't be imported"),
        ],
    )
    async def test_reports_an_unusable_module(
        self, invoke: Invoke, roles_module: Any, source: str, name: str, message: str
    ) -> None:
        roles_module(source, name)

        with pytest.raises(admin.CliError, match=message):
            await invoke("roles", "list")


class TestRun:
    @staticmethod
    def _answer(monkeypatch: pytest.MonkeyPatch, answer: object) -> None:
        async def execute(_command: str, _args: argparse.Namespace) -> object:
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(admin, "execute", execute)

    def test_prints_json(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._answer(monkeypatch, {"name": "Jörg"})

        assert admin.run("users show", argparse.Namespace()) == 0

        printed = capsys.readouterr().out
        assert json.loads(printed) == {"name": "Jörg"}
        assert "Jörg" in printed

    def test_prints_nothing_without_a_result(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._answer(monkeypatch, None)

        assert admin.run("logout", argparse.Namespace()) == 0
        assert capsys.readouterr().out == ""

    @pytest.mark.parametrize(
        "error",
        [
            admin.CliError("gone wrong"),
            UserNotFoundError(5),
            OperationalError("SELECT", {}, Exception("down")),
        ],
    )
    def test_reports_errors(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        error: Exception,
    ) -> None:
        self._answer(monkeypatch, error)

        assert admin.run("users show", argparse.Namespace()) == 1
        assert capsys.readouterr().out == ""


def test_counts_are_not_negative() -> None:
    with pytest.raises(SystemExit):
        cli._parser().parse_args(["users", "list", "--limit", "-1"])


class TestClients:
    async def test_manages_a_client(
        self, invoke: Invoke, signed_in: User, roles_module: Any
    ) -> None:
        roles_module()
        created = await invoke(
            "clients", "create", "Billing", "--permission", "report:read"
        )
        client_id = created["client_id"]

        assert created["client_secret"].startswith("cs_")
        assert [c["client_id"] for c in await invoke("clients", "list")] == [client_id]
        changed = await invoke("clients", "update", client_id, "--no-active")
        assert changed["is_active"] is False
        assert "client_secret" not in await invoke("clients", "show", client_id)
        rotated = await invoke("clients", "rotate-secret", client_id)
        assert rotated["client_secret"] != created["client_secret"]

        with pytest.raises(admin.CliError, match="--yes"):
            await invoke("clients", "delete", client_id)
        await invoke("clients", "delete", client_id, "--yes")
        assert await invoke("clients", "list") == []

    async def test_needs_the_roles_of_the_app_for_permissions(
        self, invoke: Invoke, signed_in: User
    ) -> None:
        with pytest.raises(admin.CliError, match="roles_module"):
            await invoke("clients", "create", "x", "--permission", "report:read")

    async def test_wants_to_know_what_to_change(
        self, invoke: Invoke, signed_in: User
    ) -> None:
        with pytest.raises(admin.CliError, match="what to change"):
            await invoke("clients", "update", "cl_x")

    async def test_needs_a_login(self, invoke: Invoke) -> None:
        with pytest.raises(admin.CliError, match="Not signed in"):
            await invoke("clients", "list")
