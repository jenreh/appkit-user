"""Tests for the profile page."""

import pytest
from _events import toast_text
from _states import Tab, add_user, open_tab, sign_in
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.login import LoginOutcome
from appkit_auth.users import User
from appkit_auth.wiring import get_login_service, get_user_service
from appkit_commons.testing import TEST_PASSWORD
from appkit_user.user_management.states.profile_states import ProfileState

_NEW = "Brand-new-secret-1"


@pytest.fixture
async def tab(auth_database: async_sessionmaker[AsyncSession]) -> Tab:  # noqa: ARG001
    return await open_tab("/profile")


@pytest.fixture
async def user(tab: Tab) -> User:
    user = await add_user()
    await sign_in(tab, user)
    return user


@pytest.fixture
async def state(tab: Tab, user: User) -> ProfileState:  # noqa: ARG001
    """The form, filled in correctly."""
    state = await tab.state(ProfileState)
    state.set_current_password(TEST_PASSWORD)
    state.set_new_password(_NEW)
    state.set_confirm_password(_NEW)
    return state


async def _can_sign_in(password: str) -> bool:
    result = await get_login_service().authenticate("alice@example.com", password)
    return result.outcome is LoginOutcome.SUCCESS


@pytest.mark.parametrize(
    ("password", "strength"),
    [
        ("", 0),
        ("aaa", 20),
        ("a" * 13, 40),
        ("A" * 6 + "b" * 7, 60),
        ("Abcdefghijk1", 80),
        (TEST_PASSWORD, 100),
    ],
)
async def test_strength(state: ProfileState, password: str, strength: int) -> None:
    state.set_new_password(password)

    assert state.strength_value == strength


async def test_set_name(state: ProfileState) -> None:
    state.set_name("Alice")

    assert state.name == "Alice"


async def test_confirmation(state: ProfileState) -> None:
    state.set_confirm_password(f"{_NEW}-other")
    assert state.password_error != ""

    state.set_confirm_password(_NEW)
    assert state.password_error == ""


class TestHandlePasswordUpdate:
    async def test_success(self, state: ProfileState, tab: Tab) -> None:
        event = await state.handle_password_update()

        assert "updated successfully" in str(toast_text(event))
        assert await _can_sign_in(_NEW)
        assert (state.current_password, state.new_password) == ("", "")
        assert state.confirm_password == ""
        assert state.strength_value == 0
        # The old session does not outlive the old password.
        assert await tab.session.authenticated_user is None

    @pytest.mark.parametrize(
        ("field", "value", "expected"),
        [
            ("new_password", "weak", "must meet the following criteria"),
            ("confirm_password", f"{_NEW}-other", "do not match"),
            ("current_password", "wrong", "Incorrect current password"),
        ],
    )
    async def test_refused(
        self, state: ProfileState, field: str, value: str, expected: str
    ) -> None:
        setattr(state, field, value)

        event = await state.handle_password_update()

        assert expected in str(toast_text(event))
        assert getattr(state, field) == value
        assert await _can_sign_in(TEST_PASSWORD)

    async def test_reused_password(self, state: ProfileState) -> None:
        await state.handle_password_update()
        state.set_current_password(_NEW)
        state.set_new_password(_NEW)
        state.set_confirm_password(_NEW)

        event = await state.handle_password_update()

        assert "used before" in str(toast_text(event))

    async def test_deleted_user(self, state: ProfileState, user: User) -> None:
        await get_user_service().delete(user.user_id)

        event = await state.handle_password_update()

        assert toast_text(event) == "User not found"

    async def test_database_error(
        self, state: ProfileState, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def crash() -> None:
            raise RuntimeError("db down")

        monkeypatch.setattr("appkit_auth.unit_of_work.get_asyncdb_session", crash)

        event = await state.handle_password_update()

        assert toast_text(event) == "Password could not be updated"
        assert state.new_password == _NEW
