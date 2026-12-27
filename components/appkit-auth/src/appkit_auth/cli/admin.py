"""Commands for administrators: sign in, manage users, roles and client apps.

The result of a command is JSON on stdout. Messages go to the log on stderr.
"""

import asyncio
import getpass
import importlib
import json
import logging
import sys
from argparse import Namespace
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from appkit_auth.access import AccessPolicy
from appkit_auth.cli.session_store import delete_token, read_token, save_token
from appkit_auth.clients import (
    Client,
    ClientCreate,
    ClientError,
    ClientUpdate,
    NewSecret,
)
from appkit_auth.configuration import get_auth_config
from appkit_auth.login import LoginOutcome
from appkit_auth.sessions import SessionStatus
from appkit_auth.users import (
    EMAIL_REGEX,
    User,
    UserCreate,
    UserError,
    UserUpdate,
    is_pending_approval,
)
from appkit_auth.wiring import (
    get_access_policy,
    get_client_service,
    get_login_service,
    get_session_service,
    get_session_validator,
    get_user_service,
)
from appkit_commons.registry import service_registry

__all__ = ["CliError", "execute", "run"]

logger = logging.getLogger(__name__)

_REFUSALS: Final = {
    LoginOutcome.LOCKED: "Too many failed attempts. Try again later.",
    LoginOutcome.INVALID_CREDENTIALS: "Email address or password is wrong.",
    LoginOutcome.INACTIVE: "This account has been deactivated.",
    LoginOutcome.NOT_VERIFIED: "This account has not been approved yet.",
    LoginOutcome.PASSWORD_RESET_REQUIRED: (
        "Set a new password in the app first, then sign in here."
    ),
}


class CliError(Exception):
    """The command can't do what it was asked for."""


def run(command: str, args: Namespace) -> int:
    """Run a command, print its result and return the exit code."""
    try:
        result = asyncio.run(execute(command, args))
    except (CliError, UserError, ClientError, ValidationError) as e:
        logger.error("%s", e)
        return 1
    except SQLAlchemyError as e:
        logger.error("The database request failed: %s", e)
        return 1
    if result is not None:
        sys.stdout.write(f"{json.dumps(result, indent=2, ensure_ascii=False)}\n")
    return 0


async def execute(command: str, args: Namespace) -> Any:
    """Run a command and return what it prints.

    Everything but signing in and out needs the session of an administrator.

    Raises:
        CliError: If nobody is signed in, or the command is not possible.
        UserError: If the user can't be read or changed as asked.
    """
    if command in _OPEN_COMMANDS:
        return await _OPEN_COMMANDS[command](args)
    admin = await _signed_in_admin()
    if command == "whoami":
        return _shown(admin)
    return await _ADMIN_COMMANDS[command](args)


async def _signed_in_admin() -> User:
    """The administrator of the saved session, which gets its full lifetime again.

    The database decides on every command, so a lost right counts at once.
    """
    token = read_token()
    result = await get_session_validator().validate(token)
    if result.status is SessionStatus.ERROR:
        raise CliError("The session can't be checked, because the database failed.")
    user = result.user
    if not result.is_valid or user is None:
        raise CliError("Not signed in. An administrator has to run: appkit-auth login")
    _require_admin(user)
    await get_session_service().prolong(token)
    return user


def _require_admin(user: User) -> None:
    if not user.is_admin or is_pending_approval(user):
        raise CliError("Only administrators may do this.")


# ----------------------------------------------------------------------------
# Sign in and out
# ----------------------------------------------------------------------------


async def _login(args: Namespace) -> None:
    # A password from a pipe would have been in a file or a command before.
    if not sys.stdin.isatty():
        raise CliError("Run this in a terminal, because it asks for your password.")
    password = getpass.getpass("Password: ")
    result = await get_login_service().authenticate(args.email.strip(), password)
    if result.outcome is not LoginOutcome.SUCCESS or result.user is None:
        raise CliError(_REFUSALS[result.outcome])
    _require_admin(result.user)
    session = await get_session_service().create(result.user)
    save_token(session.token)
    logger.info("Signed in as %s", result.user.email)


async def _logout(_args: Namespace) -> None:
    await get_session_service().revoke(read_token())
    delete_token()
    logger.info("Signed out")


# ----------------------------------------------------------------------------
# Users
# ----------------------------------------------------------------------------


async def _list_users(args: Namespace) -> list[dict[str, Any]]:
    users = await get_user_service().list_users(args.limit, args.offset)
    return [_shown(user) for user in users]


async def _show_user(args: Namespace) -> dict[str, Any]:
    return _shown(await _find(args.user))


async def _create_user(args: Namespace) -> dict[str, Any]:
    _load_roles(args.role)
    new = UserCreate(
        email=_checked_address(args.email),
        name=args.name,
        is_admin=args.admin,
        # An administrator creates it, so nobody has to approve it.
        is_verified=True,
        roles=args.role,
    )
    return _shown(await get_user_service().create(new))


async def _update_user(args: Namespace) -> dict[str, Any]:
    changes = UserUpdate(
        name=args.name,
        email=None if args.email is None else _checked_address(args.email),
        is_admin=args.admin,
        is_active=args.active,
        needs_password_reset=args.needs_password_reset,
    )
    if changes == UserUpdate():
        raise CliError("Say what to change, e.g. --name. See --help.")
    user = await _find(args.user)
    return _shown(await get_user_service().update(user.user_id, changes))


async def _approve_user(args: Namespace) -> dict[str, Any]:
    user = await _find(args.user)
    return _shown(await get_user_service().approve(user.user_id))


async def _delete_user(args: Namespace) -> None:
    user = await _find(args.user)
    if not args.yes:
        raise CliError(
            f"This deletes user {user.user_id} ({user.email}) for good. "
            "Repeat the command with --yes."
        )
    await get_user_service().delete(user.user_id)


async def _find(reference: str) -> User:
    """The user with this id or email address."""
    service = get_user_service()
    if reference.isdecimal():
        return await service.get(int(reference))
    user = await service.find_by_email(reference)
    if user is None:
        raise CliError(f"User {reference} was not found.")
    return user


def _checked_address(email: str) -> str:
    if not EMAIL_REGEX.match(email):
        raise CliError(f"{email} is not an email address.")
    return email


def _shown(user: User) -> dict[str, Any]:
    return user.model_dump(mode="json")


# ----------------------------------------------------------------------------
# Roles
# ----------------------------------------------------------------------------


async def _list_roles(_args: Namespace) -> list[dict[str, Any]]:
    if not _load_policy():
        raise CliError(
            "The roles are declared in the code of the app. Set "
            "authentication.roles_module to the module that registers them."
        )
    return [
        {
            "name": role.name,
            "label": role.label,
            "description": role.description or "",
            "group": role.group,
            "permissions": sorted(role.permissions),
        }
        for role in get_access_policy().roles
    ]


async def _grant_roles(args: Namespace) -> dict[str, Any]:
    _load_roles(args.role)
    user = await _find(args.user)
    return _shown(await get_user_service().grant_roles(user.user_id, args.role))


async def _revoke_roles(args: Namespace) -> dict[str, Any]:
    user = await _find(args.user)
    return _shown(await get_user_service().revoke_roles(user.user_id, args.role))


def _load_roles(wanted: list[str]) -> None:
    """Let the user service know the roles of the app before it gives some."""
    if wanted and not _load_policy():
        logger.warning(
            "Role names are not checked, because authentication.roles_module is not set"
        )


def _load_policy() -> bool:
    """Register the access policy of the app. False if the app names no module."""
    module = get_auth_config().roles_module
    if module is None:
        return False
    # A console script does not look for modules in the current folder.
    folder = str(Path.cwd())
    if folder not in sys.path:
        sys.path.insert(0, folder)
    try:
        importlib.import_module(module)
    except ImportError as e:
        raise CliError(f"The roles_module {module} can't be imported: {e}") from e
    if not service_registry().has(AccessPolicy):
        raise CliError(f"The roles_module {module} registers no AccessPolicy.")
    return True


# ----------------------------------------------------------------------------
# Client apps
# ----------------------------------------------------------------------------


async def _list_clients(args: Namespace) -> list[dict[str, Any]]:
    clients = await get_client_service().list_clients(args.limit, args.offset)
    return [_shown_client(client) for client in clients]


async def _show_client(args: Namespace) -> dict[str, Any]:
    return _shown_client(await get_client_service().get(args.client_id))


async def _create_client(args: Namespace) -> dict[str, Any]:
    _load_permissions(args.permission)
    new = ClientCreate(name=args.name, permissions=args.permission)
    return _shown_secret(await get_client_service().create(new))


async def _update_client(args: Namespace) -> dict[str, Any]:
    changes = ClientUpdate(
        name=args.name, permissions=args.permission, is_active=args.active
    )
    if changes == ClientUpdate():
        raise CliError("Say what to change, e.g. --name. See --help.")
    _load_permissions(args.permission)
    service = get_client_service()
    return _shown_client(await service.update(args.client_id, changes))


async def _rotate_secret(args: Namespace) -> dict[str, Any]:
    return _shown_secret(await get_client_service().rotate_secret(args.client_id))


async def _delete_client(args: Namespace) -> None:
    client = await get_client_service().get(args.client_id)
    if not args.yes:
        raise CliError(
            f"This deletes client {client.client_id} ({client.name}) for good. "
            "Repeat the command with --yes."
        )
    await get_client_service().delete(client.client_id)


def _load_permissions(wanted: list[str] | None) -> None:
    """Permissions are declared by the app, so its roles have to be known."""
    if wanted and not _load_policy():
        raise CliError(
            "The permissions are declared in the code of the app. Set "
            "authentication.roles_module to the module that registers them."
        )


def _shown_client(client: Client) -> dict[str, Any]:
    return client.model_dump(mode="json")


def _shown_secret(new: NewSecret) -> dict[str, Any]:
    return _shown_client(new.client) | {"client_secret": new.secret}


type _Command = Callable[[Namespace], Awaitable[Any]]

_OPEN_COMMANDS: Final[Mapping[str, _Command]] = {"login": _login, "logout": _logout}

_ADMIN_COMMANDS: Final[Mapping[str, _Command]] = {
    "users list": _list_users,
    "users show": _show_user,
    "users create": _create_user,
    "users update": _update_user,
    "users approve": _approve_user,
    "users delete": _delete_user,
    "roles list": _list_roles,
    "roles grant": _grant_roles,
    "roles revoke": _revoke_roles,
    "clients list": _list_clients,
    "clients show": _show_client,
    "clients create": _create_client,
    "clients update": _update_client,
    "clients rotate-secret": _rotate_secret,
    "clients delete": _delete_client,
}
