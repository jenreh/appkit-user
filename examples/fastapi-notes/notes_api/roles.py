"""What each role may do. appkit-auth reads it from the service registry."""

from typing import Final

from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_commons.registry import service_registry

READ_NOTES: Final = "note:read"
WRITE_NOTES: Final = "note:write"

EDITOR: Final = RoleDefinition(
    name="editor",
    label="Editor",
    description="Can read and write notes",
    group="Notes",
    permissions=frozenset({READ_NOTES, WRITE_NOTES}),
)
VIEWER: Final = RoleDefinition(
    name="viewer",
    label="Viewer",
    description="Can read notes",
    group="Notes",
    permissions=frozenset({READ_NOTES}),
)

service_registry().register(AccessPolicy([EDITOR, VIEWER]))
