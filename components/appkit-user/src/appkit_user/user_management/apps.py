"""The apps of a server that hosts several ones, for the user administration."""

from pydantic import BaseModel

from appkit_commons.roles import Role

__all__ = ["AppEntry", "AppRoles", "RoleGroup"]


class AppRoles(BaseModel):
    """An app and its roles. Who has `access_role`, one of `roles`, may use the app."""

    name: str
    access_role: str
    roles: list[Role]


class RoleGroup(BaseModel):
    """Roles below one headline."""

    name: str
    roles: list[dict[str, str]]


class AppEntry(BaseModel):
    """An app as the dialogs show it: its access role, and the other roles in groups."""

    name: str
    access_role: str
    groups: list[RoleGroup]
