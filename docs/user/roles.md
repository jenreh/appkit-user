# Roles and permissions

Your app declares its roles in code. A role can have permissions, which say what its
users may do. Both belong to appkit-auth, so they work in FastAPI and in Reflex apps.

![Ada has the role editor with the permissions report:write and report:read. Ben has the role viewer with only report:read. So Ada may read and change a report, and Ben may only read it](../diagrams/roles.svg)

## Declare the roles

```python
from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_commons.registry import service_registry

EDITOR = RoleDefinition(
    name="editor",
    label="Editor",
    group="Reports",
    permissions=frozenset({"report:read", "report:write"}),
)
VIEWER = RoleDefinition(
    name="viewer",
    label="Viewer",
    group="Reports",
    permissions=frozenset({"report:read"}),
)

service_registry().register(AccessPolicy([EDITOR, VIEWER]))
```

Put this into a module that your app imports at the start. A permission is named
`resource:action` in lower case letters. The app does not start if a name has another
form or if two roles have the same name.

## Check them in a route

```python
from typing import Annotated

from appkit_auth.fastapi import require_permission
from appkit_auth.users import User
from fastapi import APIRouter, Depends

router = APIRouter()

type ReportWriter = Annotated[User, Depends(require_permission("report:write"))]


@router.put("/api/reports/{report_id}", status_code=204)
async def save_report(report_id: int, user: ReportWriter) -> None: ...
```

Prefer `require_permission` to `require_role`. If you later add a role that may also
write reports, you only change the declaration and no route.

| Case | `require_permission` | `require_role` |
| --- | --- | --- |
| The user is an administrator | Allowed | Refused, unless the user has the role |
| No role declares this permission | Refused for everyone, and logged as an error | Does not apply |
| The user has a role that is no longer declared | The role has no permissions | Allowed if the name is the same |

> [!IMPORTANT]
> A permission is valid for all reports. If users may only change their own ones, check
> the owner in your route.

## Give roles to users

Only administrators can change the roles of a user, in the
[user administration](users.md), with `PATCH /users/{id}` of `users_router` or with the
[command line](cli.md#manage-roles).
`GET /roles` lists the declared roles with their permissions.

With an `AccessPolicy`, a user can only get roles that it declares, or the role `user`,
which a user without another role has. Roles that a user has already stay.

If a user loses a role, all sessions of the user end. A [JWT](fastapi.md#jwt) that was
issued before works until it expires, because it contains the roles.

The app finds out the permissions for every request. They are not stored in the database
or in a token, so a change in your code counts after the next start of the app.

## In Reflex apps

Pass the same roles to the user administration:

```python
UserState.set_available_roles([EDITOR, VIEWER])
```

The components and decorators of appkit-user check roles. Ask the policy if you need a
permission in an event handler:

```python
from typing import Any

import reflex as rx
from appkit_auth.wiring import get_access_policy
from appkit_user.authentication.decorators import is_authenticated
from appkit_user.authentication.states import UserSession


class ReportState(rx.State):
    @rx.event
    @is_authenticated
    async def save(self) -> Any:
        session = await self.get_state(UserSession)
        if not get_access_policy().allows(session.user, "report:write"):
            return rx.toast.error("You may not change reports")
        return rx.toast.success("Saved")
```

## Next steps

- [Give roles to users](users.md)
- [Protect pages and events in Reflex](access.md)
