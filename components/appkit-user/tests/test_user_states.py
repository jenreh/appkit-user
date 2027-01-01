# ruff: noqa: ARG002, SLF001, S105, S106
"""Tests for UserState.

Covers user CRUD, search filtering, role extraction,
modal management, pagination, and auth-decorated flows.
"""

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from _events import run_handler, toast_text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_auth.database.entities import UserEntity
from appkit_auth.sessions.domain import SessionStatus, SessionValidationResult
from appkit_auth.users import User, UserCreate, UserService
from appkit_auth.wiring import get_user_service
from appkit_commons.registry import service_registry
from appkit_commons.roles import Role
from appkit_commons.testing import TEST_PASSWORD
from appkit_user.user_management.apps import AppEntry, AppRoles
from appkit_user.user_management.states.user_states import UserState

_PATCH = "appkit_user.user_management.states.user_states"
_FAILED_TEXT = "Die Aktion ist fehlgeschlagen. Bitte versuchen Sie es erneut."
_DECORATORS = "appkit_user.authentication.decorators"

_CV = UserState.__dict__


def _unwrap(name: str):
    entry = UserState.__dict__[name]
    return entry.fn if hasattr(entry, "fn") else entry


def _user(user_id: int = 1, name: str = "Alice", email: str = "alice@x.com") -> User:
    return User(user_id=user_id, name=name, email=email, is_active=True)


class _StubUserState:
    """Plain stub for UserState."""

    def __init__(self, *, authenticated: bool = True, is_admin: bool = True) -> None:
        self.users: list[User] = []
        self.selected_user: User | None = None
        self.is_loading: bool = False
        self.available_roles: list[dict[str, str]] = []
        self.grouped_roles: dict[str, list[dict[str, str]]] = {}
        self.sorted_group_names: list[str] = []
        self.available_apps: list[AppEntry] = []
        self.selected_app: str = ""
        self.add_modal_open: bool = False
        self.edit_modal_open: bool = False
        self.search_filter: str = ""
        self.show_pending_only: bool = False
        self._authenticated = authenticated
        self._is_admin = is_admin

    async def get_state(self, cls: type) -> MagicMock:
        """LoginState as the decorators read it; the token names the caller."""
        mock = MagicMock()
        if not self._authenticated:
            mock.session_cookie = ""
        else:
            mock.session_cookie = "admin" if self._is_admin else "user"
        mock.auth_token = ""
        mock.user_id = 1
        mock.login_route = "/login"
        mock.router.url.path = "/admin/users"
        mock.terminate_session = AsyncMock()
        return mock

    set_search_filter = _unwrap("set_search_filter")
    open_add_modal = _unwrap("open_add_modal")
    close_add_modal = _unwrap("close_add_modal")
    open_edit_modal = _unwrap("open_edit_modal")
    close_edit_modal = _unwrap("close_edit_modal")
    select_user_and_open_edit = _unwrap("select_user_and_open_edit")
    set_available_roles = _unwrap("set_available_roles")
    set_available_apps = _unwrap("set_available_apps")
    select_app = _unwrap("select_app")
    _select_first_app = _unwrap("_select_first_app")
    _get_selected_roles = _unwrap("_get_selected_roles")
    _load_users = _unwrap("_load_users")
    load_users = _unwrap("load_users")
    create_user = _unwrap("create_user")
    update_user = _unwrap("update_user")
    delete_user = _unwrap("delete_user")
    approve_user = _unwrap("approve_user")
    set_show_pending_only = _unwrap("set_show_pending_only")
    select_user = _unwrap("select_user")
    user_has_role = _unwrap("user_has_role")


def _make_state(*, authenticated: bool = True, is_admin: bool = True) -> _StubUserState:
    return _StubUserState(authenticated=authenticated, is_admin=is_admin)


@pytest.fixture
def service(
    auth_database: async_sessionmaker[AsyncSession],  # noqa: ARG001
) -> UserService:
    return get_user_service()


async def _add(service: UserService, email: str) -> User:
    return await service.create(UserCreate(email=email))


def _caller(user: User | None, status: SessionStatus) -> SessionValidationResult:
    return SessionValidationResult(status, user=user)


# What the database says about the session behind each stub token.
_SESSIONS = {
    "admin": _caller(
        User(user_id=1, name="Admin", is_admin=True, is_verified=True),
        SessionStatus.VALID,
    ),
    "user": _caller(
        User(user_id=1, name="User", is_admin=False, is_verified=True),
        SessionStatus.VALID,
    ),
    "": _caller(None, SessionStatus.ABSENT),
}


@pytest.fixture(autouse=True)
def caller_session() -> Iterator[AsyncMock]:
    """Patch the session check of ``@requires_admin``."""
    with patch(f"{_DECORATORS}._VALIDATOR") as validator:
        validator.validate = AsyncMock(
            side_effect=lambda token, _user_id: _SESSIONS[token]
        )
        yield validator.validate


class TestFilteredUsers:
    def test_no_filter(self) -> None:
        state = _make_state()
        state.users = [_user(), _user(2, "Bob", "bob@x.com")]
        assert len(_CV["filtered_users"].fget(state)) == 2

    def test_filter_by_name(self) -> None:
        state = _make_state()
        state.users = [_user(), _user(2, "Bob", "bob@x.com")]
        state.search_filter = "alice"
        result = _CV["filtered_users"].fget(state)
        assert len(result) == 1
        assert result[0].name == "Alice"

    def test_filter_by_email(self) -> None:
        state = _make_state()
        state.users = [_user(), _user(2, "Bob", "bob@x.com")]
        state.search_filter = "bob@"
        assert len(_CV["filtered_users"].fget(state)) == 1

    def test_no_match(self) -> None:
        state = _make_state()
        state.users = [_user()]
        state.search_filter = "zzz"
        assert len(_CV["filtered_users"].fget(state)) == 0


class TestModals:
    def test_add_modal(self) -> None:
        state = _make_state()
        state.open_add_modal()
        assert state.add_modal_open is True
        state.close_add_modal()
        assert state.add_modal_open is False

    def test_edit_modal_clears_selection(self) -> None:
        state = _make_state()
        state.selected_user = _user()
        state.open_edit_modal()
        assert state.edit_modal_open is True
        state.close_edit_modal()
        assert state.edit_modal_open is False
        assert state.selected_user is None


class TestSetSearchFilter:
    def test_updates(self) -> None:
        state = _make_state()
        state.set_search_filter("test")
        assert state.search_filter == "test"


class TestSetAvailableRoles:
    def test_role_objects(self) -> None:
        state = _make_state()
        roles = [
            Role(name="admin", label="Admin", group="sys"),
            Role(name="user", label="User", group="app"),
        ]
        state.set_available_roles(roles)
        assert len(state.available_roles) == 2
        assert "sys" in state.sorted_group_names
        assert len(state.grouped_roles) == 2

    def test_dict_roles(self) -> None:
        state = _make_state()
        state.set_available_roles([{"name": "admin", "label": "Admin", "group": "g1"}])
        assert len(state.available_roles) == 1


def _app(name: str, *extra_roles: Role) -> AppRoles:
    access = Role(name=f"{name}_user", label="User", group=name)
    return AppRoles(
        name=name.title(), access_role=access.name, roles=[access, *extra_roles]
    )


class TestSetAvailableApps:
    def test_access_role_is_apart_from_the_other_roles(self) -> None:
        state = _make_state()
        editor = Role(name="notes_editor", label="Editor", group="Content")
        admin = Role(name="notes_admin", label="Admin", group="Administration")

        state.set_available_apps([_app("notes", editor, admin), _app("polls")])

        notes, polls = state.available_apps
        assert (notes.name, notes.access_role) == ("Notes", "notes_user")
        assert [
            (group.name, [role["name"] for role in group.roles])
            for group in notes.groups
        ] == [("Content", ["notes_editor"]), ("Administration", ["notes_admin"])]
        assert polls.groups == []

    def test_apps_as_the_browser_sends_them(self) -> None:
        state = _make_state()
        apps = [_app("notes").model_dump(), _app("polls").model_dump()]

        state.set_available_apps(apps)

        assert [app.name for app in state.available_apps] == ["Notes", "Polls"]

    def test_one_app_is_shown_as_plain_roles(self) -> None:
        state = _make_state()
        editor = Role(name="notes_editor", label="Editor", group="notes")

        state.set_available_apps([_app("notes", editor)])

        assert state.available_apps == []
        assert [role["name"] for role in state.grouped_roles["notes"]] == [
            "notes_user",
            "notes_editor",
        ]

    def test_plain_roles_replace_the_apps(self) -> None:
        state = _make_state()
        state.set_available_apps([_app("notes"), _app("polls")])

        state.set_available_roles([Role(name="editor", label="Editor")])

        assert state.available_apps == []

    def test_dialog_opens_with_the_first_app(self) -> None:
        state = _make_state()
        state.set_available_apps([_app("notes"), _app("polls")])

        for open_dialog in (state.open_add_modal, state.open_edit_modal):
            state.select_app("polls_user")
            assert state.selected_app == "polls_user"
            open_dialog()
            assert state.selected_app == "notes_user"


class TestGetSelectedRoles:
    def test_extracts(self) -> None:
        state = _make_state()
        result = state._get_selected_roles(
            {"role_admin": "on", "role_user": "on", "name": "X", "role_off": "off"}
        )
        assert sorted(result) == ["admin", "user"]

    def test_no_roles(self) -> None:
        state = _make_state()
        assert state._get_selected_roles({"name": "X"}) == []


class TestLoadUsers:
    async def test_loads_all_users(self, service: UserService) -> None:
        await _add(service, "alice@x.com")
        await _add(service, "bob@x.com")
        state = _make_state()

        await run_handler(state.load_users())

        assert [u.email for u in state.users] == ["alice@x.com", "bob@x.com"]
        assert state.is_loading is False


class TestCreateUser:
    async def test_creates_the_user_and_closes_the_dialog(
        self, service: UserService
    ) -> None:
        state = _make_state()
        state.add_modal_open = True

        events = await run_handler(
            state.create_user(
                {
                    "name": "Bob",
                    "email": "bob@x.com",
                    "password": TEST_PASSWORD,
                    "is_active": "on",
                    "is_verified": "on",
                    "role_editor": "on",
                }
            )
        )

        (user,) = await service.list_users()
        assert (user.name, user.email, user.roles) == ("Bob", "bob@x.com", ["editor"])
        assert user.is_active
        assert user.is_verified
        assert not user.is_admin
        assert user.needs_password_reset
        assert state.users == [user]
        assert state.add_modal_open is False
        assert toast_text(events[-1]) == "Benutzer bob@x.com angelegt."

    async def test_empty_password_stores_no_usable_password(
        self,
        service: UserService,
        auth_database: async_sessionmaker[AsyncSession],
    ) -> None:
        """Leaving "Initiales Passwort" empty creates the user without a hash."""
        await run_handler(
            _make_state().create_user(
                {"name": "Carol", "email": "carol@x.com", "password": ""}
            )
        )

        (user,) = await service.list_users()
        async with auth_database() as session:
            entity = await session.get_one(UserEntity, user.user_id)
        assert entity._password is None

    async def test_address_in_use_is_reported(self, service: UserService) -> None:
        await _add(service, "bob@x.com")
        state = _make_state()
        state.add_modal_open = True

        events = await run_handler(
            state.create_user({"name": "B", "email": "bob@x.com", "password": ""})
        )

        assert toast_text(events[-1]) == "Diese E-Mail-Adresse wird bereits verwendet."
        assert state.add_modal_open is True
        assert state.is_loading is False

    async def test_weak_password_is_reported(self, service: UserService) -> None:
        state = _make_state()

        events = await run_handler(
            state.create_user({"name": "B", "email": "b@x.com", "password": "short"})
        )

        assert toast_text(events[-1]) == (
            "Das Passwort erfüllt die Anforderungen nicht: mindestens 12 Zeichen, "
            "Groß- und Kleinbuchstaben, eine Ziffer und ein Sonderzeichen."
        )
        assert await service.list_users() == []
        assert state.is_loading is False

    async def test_undeclared_role_is_reported(self, service: UserService) -> None:
        service_registry().register(
            AccessPolicy([RoleDefinition(name="editor", label="Editor")])
        )
        state = _make_state()
        form = {"name": "B", "email": "b@x.com", "password": "", "role_other": "on"}
        try:
            events = await run_handler(state.create_user(form))
        finally:
            service_registry().unregister(AccessPolicy)

        assert toast_text(events[-1]) == "Unbekannte Rolle: other"
        assert await service.list_users() == []


class TestUpdateUser:
    async def test_no_selected_user(self) -> None:
        state = _make_state()
        await run_handler(state.update_user({"email": "x@y.com"}))
        assert state.is_loading is False

    async def test_saves_the_form_and_closes_the_dialog(
        self, service: UserService
    ) -> None:
        state = _make_state()
        state.selected_user = await _add(service, "bob@x.com")
        state.edit_modal_open = True

        events = await run_handler(
            state.update_user(
                {
                    "name": "Robert",
                    "email": "robert@x.com",
                    "password": "",
                    "is_active": "on",
                    "role_editor": "on",
                }
            )
        )

        (user,) = await service.list_users()
        assert (user.name, user.email) == ("Robert", "robert@x.com")
        assert user.roles == ["editor"]
        assert user.is_active
        assert not user.is_verified
        assert state.edit_modal_open is False
        assert toast_text(events[-1]) == "Benutzer robert@x.com wurde aktualisiert."

    async def test_keeps_what_the_form_does_not_show(
        self, service: UserService
    ) -> None:
        state = _make_state()
        state.selected_user = await service.create(
            UserCreate(
                email="bob@x.com",
                avatar_url="https://x.com/bob.png",
                needs_password_reset=True,
            )
        )

        await run_handler(state.update_user({"name": "Bob", "email": "bob@x.com"}))

        (user,) = await service.list_users()
        assert user.avatar_url == "https://x.com/bob.png"
        assert user.needs_password_reset

    async def test_error_is_reported(self, service: UserService) -> None:
        await _add(service, "alice@x.com")
        state = _make_state()
        state.selected_user = await _add(service, "bob@x.com")
        state.edit_modal_open = True

        events = await run_handler(
            state.update_user({"name": "B", "email": "alice@x.com"})
        )

        assert toast_text(events[-1]) == "Diese E-Mail-Adresse wird bereits verwendet."
        assert state.edit_modal_open is True
        assert state.is_loading is False


class TestDeleteUser:
    async def test_deletes_and_reloads(self, service: UserService) -> None:
        bob = await _add(service, "bob@x.com")
        state = _make_state()
        state.users = [bob]

        events = await run_handler(state.delete_user(bob.user_id))

        assert await service.list_users() == []
        assert state.users == []
        assert toast_text(events[-1]) == "Benutzer wurde gelöscht."

    async def test_not_found(self, service: UserService) -> None:
        state = _make_state()

        events = await run_handler(state.delete_user(99))

        assert "nicht gefunden" in str(toast_text(events[-1]))
        assert state.is_loading is False

    async def test_database_error_is_reported(self) -> None:
        state = _make_state()
        with patch(f"{_PATCH}.get_user_service") as get_service:
            get_service.return_value.delete = AsyncMock(side_effect=RuntimeError("db"))
            events = await run_handler(state.delete_user(1))

        # The text of an unexpected error may hold SQL, so it is not shown.
        assert toast_text(events[-1]) == _FAILED_TEXT
        assert state.is_loading is False


class TestSelectUser:
    async def test_found(self, service: UserService) -> None:
        bob = await _add(service, "bob@x.com")
        state = _make_state()

        await state.select_user_and_open_edit(bob.user_id)

        assert state.selected_user == bob
        assert state.edit_modal_open is True

    async def test_not_found(self, service: UserService) -> None:
        state = _make_state()
        state.selected_user = _user()

        await state.select_user(99)

        assert state.selected_user is None


class TestUserHasRole:
    @pytest.mark.asyncio
    async def test_no_user(self) -> None:
        state = _make_state()
        assert await state.user_has_role("admin") is False

    @pytest.mark.asyncio
    async def test_has_role(self) -> None:
        state = _make_state()
        state.selected_user = User(
            user_id=1, name="A", email="a@x.com", roles=["admin"]
        )
        assert await state.user_has_role("admin") is True
        assert await state.user_has_role("user") is False


def _pending(user_id: int = 3, name: str = "Neu", email: str = "neu@x.com") -> User:
    return User(user_id=user_id, name=name, email=email, is_verified=False)


def _verified(user_id: int = 1, name: str = "Alice", email: str = "a@x.com") -> User:
    return User(user_id=user_id, name=name, email=email, is_verified=True)


class TestPendingFilter:
    def test_set_show_pending_only(self) -> None:
        state = _make_state()
        state.set_show_pending_only(True)
        assert state.show_pending_only is True

    def test_pending_only_hides_approved_users(self) -> None:
        state = _make_state()
        state.users = [_verified(), _pending()]
        state.show_pending_only = True

        result = _CV["filtered_users"].fget(state)

        assert [u.user_id for u in result] == [3]

    def test_pending_only_combines_with_search(self) -> None:
        state = _make_state()
        state.users = [_pending(3, "Neu"), _pending(4, "Bob", "bob@x.com")]
        state.show_pending_only = True
        state.search_filter = "bob"

        assert [u.user_id for u in _CV["filtered_users"].fget(state)] == [4]

    def test_pending_count(self) -> None:
        state = _make_state()
        state.users = [_verified(), _pending(3), _pending(4)]

        assert _CV["pending_count"].fget(state) == 2


class TestApproveUser:
    async def test_approves_and_reloads(self, service: UserService) -> None:
        bob = await _add(service, "bob@x.com")
        state = _make_state()

        events = await run_handler(state.approve_user(bob.user_id))

        assert (await service.get(bob.user_id)).is_verified
        assert state.users[0].is_verified
        assert toast_text(events[-1]) == "Benutzer bob@x.com wurde freigegeben."

    async def test_unknown_user(self, service: UserService) -> None:
        events = await run_handler(_make_state().approve_user(99))

        assert toast_text(events[-1]) == "Benutzer wurde nicht gefunden."

    async def test_error_is_reported(self) -> None:
        state = _make_state()
        with patch(f"{_PATCH}.get_user_service") as get_service:
            get_service.return_value.approve = AsyncMock(side_effect=RuntimeError("db"))
            events = await run_handler(state.approve_user(3))

        # The text of an unexpected error may hold SQL, so it is not shown.
        assert toast_text(events[-1]) == _FAILED_TEXT
        assert state.is_loading is False


class TestAdminAuthorization:
    """Server-side admin gating: non-admins must never read or change users."""

    @pytest.fixture(params=["not an admin", "session revoked"])
    def refused(
        self, request: pytest.FixtureRequest, caller_session: AsyncMock
    ) -> _StubUserState:
        if request.param == "not an admin":
            return _make_state(is_admin=False)
        # The cached authenticated_user still says admin; the database does not.
        caller_session.side_effect = None
        caller_session.return_value = _caller(None, SessionStatus.ABSENT)
        return _make_state()

    async def test_nothing_is_changed_or_shown(
        self, service: UserService, refused: _StubUserState
    ) -> None:
        bob = await _add(service, "bob@x.com")
        form = {"name": "X", "email": "x@y.com", "password": TEST_PASSWORD}

        await run_handler(refused.load_users())
        await run_handler(refused.create_user(form))
        await run_handler(refused.delete_user(bob.user_id))
        await run_handler(refused.approve_user(bob.user_id))
        await refused.select_user(bob.user_id)
        assert refused.selected_user is None
        refused.selected_user = bob
        await run_handler(refused.update_user(form))

        assert await service.list_users() == [bob]
        assert refused.users == []
