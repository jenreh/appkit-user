"""`appkit-auth`: sets an app up and manages its users and their roles.

Apps with and without Reflex use this command. Run it from the project folder,
next to `.env` and `configuration/`.
"""

import argparse
import asyncio
import logging
from collections.abc import Callable, Sequence
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

ENV_FILE = Path(".env")
CONFIG_FILE = Path("configuration") / "config.yaml"

type _Run = Callable[[argparse.Namespace], int]
type _Commands = argparse._SubParsersAction[argparse.ArgumentParser]  # noqa: SLF001


def _init_db_key(args: argparse.Namespace) -> int:
    from appkit_auth.cli.db_key import init_db_key  # noqa: PLC0415

    init_db_key(args.env_file)
    return 0


def _in_project() -> bool:
    """Read `.env` of the project. False outside a project folder."""
    if not CONFIG_FILE.is_file():
        logger.error("%s not found. Run this in the project folder.", CONFIG_FILE)
        return False
    # Before appkit-commons is imported: it reads SECRET_PROVIDER at import time.
    load_dotenv(ENV_FILE)
    return True


def _configure_app() -> bool:
    """Register the project's database settings. False if that is not possible."""
    if not _in_project():
        return False

    from appkit_commons.configuration.configuration import (  # noqa: PLC0415
        ApplicationConfig,
    )
    from appkit_commons.registry import service_registry  # noqa: PLC0415

    # The base class is enough: only the database section is needed, and the
    # app's own sections are ignored.
    service_registry().configure(ApplicationConfig, env_file=str(ENV_FILE))
    return True


def _configure_admin() -> bool:
    """Like `_configure_app`, but with the `authentication` section."""
    if not _in_project():
        return False
    # Only our own messages, because scripts and agents read them.
    logging.getLogger().setLevel(logging.WARNING)
    logging.getLogger("appkit_auth").setLevel(logging.INFO)

    from pydantic import ValidationError  # noqa: PLC0415

    from appkit_auth.cli.settings import CliApplicationConfig  # noqa: PLC0415
    from appkit_commons.registry import service_registry  # noqa: PLC0415

    try:
        service_registry().configure(CliApplicationConfig, env_file=str(ENV_FILE))
    except ValidationError as e:
        # Without the values, which may be secrets.
        for error in e.errors(include_input=False, include_url=False):
            place = ".".join(str(part) for part in error["loc"])
            logger.error("%s: %s: %s", CONFIG_FILE, place, error["msg"])
        return False
    return True


def _init_db(_args: argparse.Namespace) -> int:
    if not _configure_app():
        return 1

    # The entities need the registered configuration.
    from appkit_auth.database.schema import UserSchemaError, init_user_database  # noqa: PLC0415

    try:
        asyncio.run(init_user_database())
    except UserSchemaError as e:
        logger.error("%s", e)
        return 1
    return 0


def _bootstrap_admin(_args: argparse.Namespace) -> int:
    if not _configure_app():
        return 1

    # The entities need the registered configuration.
    from appkit_auth.bootstrap import BootstrapError, bootstrap_admin  # noqa: PLC0415

    try:
        asyncio.run(bootstrap_admin())
    except BootstrapError as e:
        logger.error("Cannot create the administrator: %s", e)
        return 1
    return 0


def _enable_password(args: argparse.Namespace) -> int:
    if not _configure_app():
        return 1

    # The entities need the registered configuration.
    from appkit_auth.wiring import get_user_service  # noqa: PLC0415

    async def enable() -> bool:
        users = get_user_service()
        user = await users.find_by_email(args.email)
        if user is None:
            return False
        await users.enable_password(user.user_id)
        return True

    if not asyncio.run(enable()):
        logger.error("There is no user with this email address")
        return 1
    return 0


def _admin(command: str) -> _Run:
    """Run a command of the module `admin`."""

    def run(args: argparse.Namespace) -> int:
        if not _configure_admin():
            return 1

        # The entities need the registered configuration.
        from appkit_auth.cli import admin  # noqa: PLC0415

        return admin.run(command, args)

    return run


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="appkit-auth",
        description="Set up an app that uses appkit-auth, and manage its users.",
    )
    commands = parser.add_subparsers(required=True, metavar="command")
    _add_setup_commands(commands)
    _add_session_commands(commands)
    _add_user_commands(commands)
    _add_role_commands(commands)
    _add_client_commands(commands)
    return parser


def _add_setup_commands(commands: _Commands) -> None:
    key = commands.add_parser(
        "init-db-key",
        help="write a new database encryption key to .env, keeping an existing one",
    )
    key.add_argument("--env-file", type=Path, default=ENV_FILE, help="default: ./.env")
    key.set_defaults(run=_init_db_key)

    tables = commands.add_parser(
        "init-db",
        help="create the database tables, or upgrade existing ones",
    )
    tables.set_defaults(run=_init_db)

    admin = commands.add_parser(
        "bootstrap-admin",
        help="create the first administrator from app-admin-email and app-admin-password",
    )
    admin.set_defaults(run=_bootstrap_admin)

    restore = commands.add_parser(
        "enable-password",
        help="let a user who lost all passkeys reset the password again",
    )
    restore.add_argument("email")
    restore.set_defaults(run=_enable_password)


def _add_session_commands(commands: _Commands) -> None:
    login = commands.add_parser(
        "login", help="sign in as an administrator, to manage users and roles"
    )
    login.add_argument("email")
    login.set_defaults(run=_admin("login"))

    logout = commands.add_parser("logout", help="end the session")
    logout.set_defaults(run=_admin("logout"))

    whoami = commands.add_parser("whoami", help="show the signed-in administrator")
    whoami.set_defaults(run=_admin("whoami"))


def _add_user_commands(commands: _Commands) -> None:
    users = commands.add_parser("users", help="manage users. Needs a login")
    actions = users.add_subparsers(required=True, metavar="action")

    listed = actions.add_parser("list", help="list users by email address")
    listed.add_argument("--limit", type=_count, default=200, help="default: 200")
    listed.add_argument("--offset", type=_count, default=0, help="default: 0")
    listed.set_defaults(run=_admin("users list"))

    show = actions.add_parser("show", help="show one user")
    _add_user_argument(show)
    show.set_defaults(run=_admin("users show"))

    create = actions.add_parser(
        "create",
        help="create an approved user without a password. It signs in with OAuth, "
        "or sets a password with the password reset of the app",
    )
    create.add_argument("email")
    create.add_argument("--name", default="", help="default: from the address")
    create.add_argument(
        "--role", action="append", default=[], help="can be given more than once"
    )
    create.add_argument("--admin", action="store_true", help="make it an administrator")
    create.set_defaults(run=_admin("users create"))

    update = actions.add_parser(
        "update", help="change a user. Lost rights end the sessions of the user"
    )
    _add_user_argument(update)
    update.add_argument("--name")
    update.add_argument("--email")
    for flag in ("--admin", "--active", "--needs-password-reset"):
        update.add_argument(flag, action=argparse.BooleanOptionalAction)
    update.set_defaults(run=_admin("users update"))

    approve = actions.add_parser("approve", help="let in a user who awaits approval")
    _add_user_argument(approve)
    approve.set_defaults(run=_admin("users approve"))

    delete = actions.add_parser("delete", help="delete a user for good")
    _add_user_argument(delete)
    delete.add_argument("--yes", action="store_true", help="really delete it")
    delete.set_defaults(run=_admin("users delete"))


def _add_role_commands(commands: _Commands) -> None:
    roles = commands.add_parser(
        "roles", help="manage the roles of users. Needs a login"
    )
    actions = roles.add_subparsers(required=True, metavar="action")

    listed = actions.add_parser("list", help="list the roles that the app declares")
    listed.set_defaults(run=_admin("roles list"))

    for action, text in (
        ("grant", "give roles to a user"),
        ("revoke", "take roles from a user, which ends the sessions of the user"),
    ):
        change = actions.add_parser(action, help=text)
        _add_user_argument(change)
        change.add_argument("role", nargs="+")
        change.set_defaults(run=_admin(f"roles {action}"))


def _add_client_commands(commands: _Commands) -> None:
    clients = commands.add_parser(
        "clients", help="manage apps that sign in without a user. Needs a login"
    )
    actions = clients.add_subparsers(required=True, metavar="action")

    listed = actions.add_parser("list", help="list clients by name")
    listed.add_argument("--limit", type=_count, default=200, help="default: 200")
    listed.add_argument("--offset", type=_count, default=0, help="default: 0")
    listed.set_defaults(run=_admin("clients list"))

    show = actions.add_parser("show", help="show one client")
    show.add_argument("client_id")
    show.set_defaults(run=_admin("clients show"))

    create = actions.add_parser(
        "create", help="register an app. Its secret is shown only now"
    )
    create.add_argument("name")
    create.add_argument(
        "--permission", action="append", default=[], help="can be given more than once"
    )
    create.set_defaults(run=_admin("clients create"))

    update = actions.add_parser("update", help="change a client")
    update.add_argument("client_id")
    update.add_argument("--name")
    update.add_argument(
        "--permission",
        action="append",
        help="replaces all permissions. Can be given more than once",
    )
    update.add_argument("--active", action=argparse.BooleanOptionalAction)
    update.set_defaults(run=_admin("clients update"))

    rotate = actions.add_parser(
        "rotate-secret", help="replace the secret. The old one stops working"
    )
    rotate.add_argument("client_id")
    rotate.set_defaults(run=_admin("clients rotate-secret"))

    delete = actions.add_parser("delete", help="delete a client for good")
    delete.add_argument("client_id")
    delete.add_argument("--yes", action="store_true", help="really delete it")
    delete.set_defaults(run=_admin("clients delete"))


def _add_user_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("user", help="id or email address")


def _count(text: str) -> int:
    value = int(text)
    if value < 0:
        raise ValueError(text)
    return value


def main(argv: Sequence[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(args.run(args))
