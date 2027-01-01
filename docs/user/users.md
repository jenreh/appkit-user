# Manage users

![The dialog to edit a user, in front of the user table](../user_manager.png)

> [!NOTE]
> This page is about Reflex apps and `appkit-user`. In a FastAPI app, `users_router` has
> the [REST routes](fastapi.md#routers) for the same tasks. The
> [command line](cli.md#manage-users) works in both.

## Add the admin page

```python
import reflex as rx
from appkit_commons.roles import Role
from appkit_user.authentication.templates import authenticated_page
from appkit_user.user_management.components import users_table
from appkit_user.user_management.states import UserState

ROLES = [
    Role(name="editor", label="Editor", description="Can change reports", group="Reports"),
    Role(name="viewer", label="Viewer", description="Can read reports", group="Reports"),
]


@authenticated_page(
    route="/admin/users",
    title="Users",
    admin_only=True,
    on_load=[UserState.set_available_roles(ROLES), UserState.load_users],
)
def users() -> rx.Component:
    return users_table()
```

`users_table` has a search field, a switch for users who wait for approval, and
the dialogs to add and edit users. It loads the first 200 users.

The route has to match `user_admin_route` in the
[configuration](configuration.md#new-users), because the email about a new user
links to it.

## Roles

Your app decides which roles there are. `set_available_roles` passes them to the
dialogs, where they are grouped by `group`. Check a role with
[`requires_role`](access.md#parts-of-a-page) or with `user.roles` in your code.

### Several apps on one server

If your server hosts several apps, pass the apps instead of the roles. Each app names
the role that opens it:

```python
from appkit_user.user_management.apps import AppRoles

APPS = [
    AppRoles(name="Reports", access_role="viewer", roles=ROLES),
    AppRoles(
        name="Polls",
        access_role="polls_user",
        roles=[Role(name="polls_user", label="Polls")],
    ),
]

on_load = [UserState.set_available_apps(APPS), UserState.load_users]
```

The dialogs then have three columns: the data of the user, the apps, and the other
roles of the selected app. The checkbox of an app gives its `access_role`. Without this
role the other roles of the app stay as they are.

With only one app there is no list of apps, and the dialogs show its roles as above.
Every role needs its own name, also across apps.

### Permissions and administrators

Your roles can also have [permissions](roles.md), which REST routes check.

An administrator does not need a role. `is_admin` is a property of the user.

## Approve new users

Everyone with a GitHub account can start an OAuth login. A new OAuth user
therefore gets no access until an administrator approves it.

![A new user signs in and sees only the welcome page. The administrators get an email. After the approval the user has access](../diagrams/approval.svg)

1. The user signs in with OAuth for the first time and sees only the welcome page.
2. All active administrators get an email, if an
   [email provider](passwords.md#send-emails) is configured.
3. An administrator approves the user in the user table. The user gets the role
   `user`.

For this, your app needs the page from `create_welcome_page`. If you use your own
user directory, where everyone may enter, you can turn the approval off:

```yaml
app:
  authentication:
    require_admin_approval: false
```

## Add a user yourself

An administrator can add users with an email address and a first password, which
has to meet the [password rules](passwords.md#password-rules). Switch
on "Verifiziert", or the user can't sign in. The user has to set a new password
at the first login.

## When a user loses access

appkit-user ends all sessions of a user when an administrator

- locks the account,
- removes the administrator right or a role, or
- sets a new password.

## User profile

`user_profile_view()` from `appkit_user.user_management.components` shows the data
of the signed-in user and a form to change the password. Put it on a page of your
own with `authenticated_page`.

When [passkeys](passkeys.md) are configured, this view also lets the user add,
rename and delete multiple passkeys. Each user manages only their own credentials.
A user can also [sign in with passkeys only](passkeys.md#sign-in-with-passkeys-only).
Setting a password or forcing a reset for such a user restores the password login.

## Next steps

- [Decide what a role may do](roles.md)
- [Manage users in a terminal](cli.md#manage-users)
