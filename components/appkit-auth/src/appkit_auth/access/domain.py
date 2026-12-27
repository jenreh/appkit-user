"""Which role grants which permission. The app declares this in code."""

import logging
import re
from collections.abc import Iterable
from typing import Final

from pydantic import field_validator

from appkit_auth.users import User
from appkit_commons.roles import Role

logger = logging.getLogger(__name__)

_PERMISSION: Final = re.compile(r"[a-z0-9][a-z0-9_-]*:[a-z0-9][a-z0-9_-]*")


class RoleDefinition(Role):
    """A role and its permissions, which are named ``resource:action``."""

    permissions: frozenset[str] = frozenset()

    @field_validator("permissions")
    @classmethod
    def _check_names(cls, permissions: frozenset[str]) -> frozenset[str]:
        for name in permissions:
            if not _PERMISSION.fullmatch(name):
                raise ValueError(f"Permission {name!r} is not named resource:action")
        return permissions


class AccessPolicy:
    """All roles of the app. Register one instance in the service registry."""

    def __init__(self, roles: Iterable[RoleDefinition]) -> None:
        self._roles: dict[str, RoleDefinition] = {}
        for role in roles:
            if role.name in self._roles:
                raise ValueError(f"Role {role.name!r} is declared twice")
            self._roles[role.name] = role
        self._declared = self._granted_by(self._roles)

    @property
    def roles(self) -> tuple[RoleDefinition, ...]:
        """The roles as they were declared."""
        return tuple(self._roles.values())

    @property
    def role_names(self) -> frozenset[str]:
        return frozenset(self._roles)

    @property
    def permissions(self) -> frozenset[str]:
        """Every permission that a role declares."""
        return self._declared

    def permissions_of(self, user: User) -> frozenset[str]:
        """What the roles of the user grant. Administrators hold everything.

        A stored role that is not declared any more grants nothing.
        """
        return self._declared if user.is_admin else self._granted_by(user.roles)

    def allows(self, user: User, permission: str) -> bool:
        """Whether the user holds the permission.

        A permission that no role declares is refused for everyone, so a typo
        can't open a route.
        """
        if permission not in self._declared:
            logger.error("Permission %s is not declared by any role", permission)
            return False
        return permission in self.permissions_of(user)

    def _granted_by(self, role_names: Iterable[str]) -> frozenset[str]:
        return frozenset(
            permission
            for name in role_names
            if name in self._roles
            for permission in self._roles[name].permissions
        )
