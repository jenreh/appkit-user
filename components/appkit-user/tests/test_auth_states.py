# ruff: noqa: SLF001
"""Tests for the session of a signed-in user, on the real state tree.

``LoginState`` inherits the session vars from ``UserSession``, and Reflex treats
inherited vars in its own way in ``reset()``. So no stub replaces the states.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import reflex as rx
from _events import redirect_path
from _states import Tab, add_user, open_tab, sign_in
from reflex_base.constants.state import FIELD_MARKER
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.database.entities import UserEntity, UserSessionEntity
from appkit_auth.sessions import SessionStatus, SessionValidationResult
from appkit_auth.users import User, UserUpdate
from appkit_auth.wiring import get_session_service, get_user_service
from appkit_user.authentication.decorators import is_authenticated
from appkit_user.authentication.states import UserSession, _session_monitor_interval

Database = async_sessionmaker[AsyncSession]


@pytest.fixture
async def user(auth_database: Database) -> User:  # noqa: ARG001
    return await add_user()


@pytest.fixture
async def tab(user: User) -> Tab:
    """A tab on a protected page, signed in, whose cached expiry is over."""
    tab = await open_tab("/dashboard")
    await sign_in(tab, user)
    tab.login._session_expires_at = None
    return tab


@pytest.fixture
async def shown(tab: Tab) -> Tab:
    """The tab after the browser got all values."""
    await _send(tab)
    return tab


@pytest.fixture
def broken_database(tab: Tab, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ARG001
    """No database any more, after the user has signed in."""

    def unreachable() -> None:
        raise ConnectionError("db down")

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr("appkit_auth.unit_of_work.get_asyncdb_session", unreachable)
    monkeypatch.setattr("appkit_auth.sessions.services.asyncio.sleep", no_wait)


async def _expiry(database: Database) -> datetime | None:
    async with database() as session:
        return (
            await session.execute(select(UserSessionEntity.expires_at))
        ).scalar_one_or_none()


async def _set_expiry(database: Database, expires_at: datetime) -> None:
    async with database() as session, session.begin():
        await session.execute(
            update(UserSessionEntity).values(expires_at=expires_at.replace(tzinfo=None))
        )


async def _expire(database: Database) -> None:
    await _set_expiry(database, datetime.now(UTC) - timedelta(minutes=1))


async def _send(tab: Tab) -> dict[str, Any]:
    """The session values that Reflex sends to the browser after an event."""
    delta = await tab.root._get_resolved_delta()
    tab.root._clean()
    values = delta.get(UserSession.get_full_name(), {})
    return {name.removesuffix(FIELD_MARKER): value for name, value in values.items()}


async def _run_guarded(tab: Tab) -> Any:
    @is_authenticated
    async def handler(_state: rx.State) -> str:
        return "done"

    return await handler(tab.login)


@pytest.fixture
def statements(shown: Tab, auth_database: Database) -> Iterator[list[str]]:  # noqa: ARG001
    """Every SQL statement after the browser got all values."""
    engine = auth_database.kw["bind"].sync_engine
    seen: list[str] = []

    def note(_connection: Any, _cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", note)
    yield seen
    event.remove(engine, "before_cursor_execute", note)


def _assert_signed_out(tab: Tab) -> None:
    session = tab.session
    assert session.user is None
    assert session.user_id == 0
    assert session.auth_token == ""
    assert session.session_cookie == ""
    assert session._session_expires_at is None


class TestStartSession:
    async def test_cookie_carries_the_token_of_the_local_storage(
        self, user: User
    ) -> None:
        """Page loads and REST calls can only read the cookie."""
        tab = await open_tab()

        token = await sign_in(tab, user)

        assert tab.session.auth_token == token
        assert tab.session.session_cookie == token
        assert tab.session.user == user
        assert tab.session.user_id == user.user_id
        assert tab.session._has_unexpired_cache()


class TestAuthenticatedUser:
    async def test_valid_session(self, tab: Tab, user: User) -> None:
        assert await tab.session.authenticated_user == user
        assert await tab.session.is_authenticated is True

    async def test_token_without_a_user_id(self, tab: Tab, user: User) -> None:
        """A new tab has the token from local storage, but no user id."""
        tab.session.user_id = 0

        assert await tab.session.authenticated_user == user
        assert tab.session.user_id == user.user_id

    async def test_anonymous(self, auth_database: Database) -> None:  # noqa: ARG002
        tab = await open_tab()

        assert await tab.session.authenticated_user is None
        assert await tab.session.is_authenticated is False

    async def test_expired_session(self, tab: Tab, auth_database: Database) -> None:
        await _expire(auth_database)

        assert await tab.session.authenticated_user is None

    @pytest.mark.usefixtures("broken_database")
    async def test_database_error(self, tab: Tab) -> None:
        assert await tab.session.authenticated_user is None

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [({"is_active": False}, False), ({"is_verified": False}, True)],
    )
    async def test_only_active_users(
        self,
        tab: Tab,
        auth_database: Database,
        changes: dict[str, bool],
        expected: bool,
    ) -> None:
        # Not through the service, which would also delete the session.
        async with auth_database() as session, session.begin():
            await session.execute(update(UserEntity).values(**changes))

        assert (await tab.session.authenticated_user is not None) is expected


class TestExpiryCache:
    def _result(self, expires_in: timedelta) -> SessionValidationResult:
        return SessionValidationResult(
            SessionStatus.VALID,
            user=User(user_id=7, name="bob"),
            expires_at=datetime.now(UTC) + expires_in,
        )

    async def test_ends_at_the_expiry(self) -> None:
        session = (await open_tab()).session
        assert session._has_unexpired_cache() is False

        session._session_expires_at = datetime.now(UTC) + timedelta(minutes=5)
        assert session._has_unexpired_cache() is True

        session._session_expires_at = datetime.now(UTC) - timedelta(microseconds=1)
        assert session._has_unexpired_cache() is False

    async def test_is_capped_at_the_monitor_interval(self) -> None:
        """A session that was revoked elsewhere must not stay usable for long."""
        session = (await open_tab()).session

        session._cache_session(self._result(timedelta(minutes=25)))

        assert session.user_id == 7
        assert session._session_expires_at is not None
        latest = datetime.now(UTC) + _session_monitor_interval()
        assert session._session_expires_at <= latest

    async def test_is_never_longer_than_the_session(self) -> None:
        session = (await open_tab()).session
        result = self._result(timedelta(seconds=5))

        session._cache_session(result)

        assert session._session_expires_at == result.expires_at

    @pytest.mark.parametrize(
        "status", [SessionStatus.EXPIRED, SessionStatus.ABSENT, SessionStatus.ERROR]
    )
    async def test_refusal_is_not_cached(self, status: SessionStatus) -> None:
        session = (await open_tab()).session

        session._cache_session(SessionValidationResult(status))

        assert session.user is None
        assert session._session_expires_at is None

    @pytest.mark.parametrize(
        ("cookie", "expected"), [("", "token"), ("current", "current")]
    )
    async def test_missing_cookie_is_filled(self, cookie: str, expected: str) -> None:
        """Sessions from before the cookie existed have only local storage."""
        session = (await open_tab()).session
        session.auth_token = "token"
        session.session_cookie = cookie

        session._cache_session(self._result(timedelta(minutes=25)))

        assert session.session_cookie == expected


class TestRepeatedCheck:
    """Every guarded event checks the session in the database."""

    async def test_same_user_is_read_only_once(
        self, shown: Tab, statements: list[str]
    ) -> None:
        assert await _run_guarded(shown) == "done"
        sent = await _send(shown)

        assert len(statements) == 1
        assert sent == {}

    async def test_monitor_reads_the_session_only_once(
        self, shown: Tab, statements: list[str]
    ) -> None:
        shown.login._session_expires_at = None

        assert await shown.login.check_auth() is None
        await _send(shown)

        assert len(statements) == 1

    async def test_changed_user_is_shown_at_once(
        self, shown: Tab, auth_database: Database
    ) -> None:
        async with auth_database() as session, session.begin():
            await session.execute(update(UserEntity).values(name="Alice B."))

        await _run_guarded(shown)
        sent = await _send(shown)

        assert sent["user"].name == "Alice B."
        assert sent["authenticated_user"].name == "Alice B."

    async def test_revoked_session_is_shown_at_once(self, shown: Tab) -> None:
        await get_session_service().revoke(shown.session.auth_token)

        denial = await _run_guarded(shown)
        sent = await _send(shown)

        assert redirect_path(denial) == "/login"
        assert sent["is_authenticated"] is False
        assert sent["user"] is None


class TestProlongSession:
    async def test_moves_the_row_and_the_cache(
        self, tab: Tab, auth_database: Database
    ) -> None:
        soon = datetime.now(UTC) + timedelta(seconds=5)
        await _set_expiry(auth_database, soon)
        tab.session._session_expires_at = soon

        await tab.session.prolong_session()

        stored = await _expiry(auth_database)
        assert stored is not None
        assert stored.replace(tzinfo=UTC) > soon + timedelta(minutes=10)
        assert tab.session._session_expires_at > soon

    async def test_expired_session_stays_expired(
        self, tab: Tab, auth_database: Database
    ) -> None:
        await _expire(auth_database)
        before = await _expiry(auth_database)

        await tab.session.prolong_session()

        assert await _expiry(auth_database) == before
        assert tab.session._session_expires_at is None

    async def test_anonymous(self, auth_database: Database) -> None:
        tab = await open_tab()

        await tab.session.prolong_session()

        assert tab.session._session_expires_at is None
        assert await _expiry(auth_database) is None

    @pytest.mark.usefixtures("broken_database")
    async def test_database_error_keeps_the_session(self, tab: Tab) -> None:
        await tab.session.prolong_session()

        assert tab.session.auth_token != ""
        assert tab.session._session_expires_at is None


class TestLogout:
    async def test_ends_the_session(self, tab: Tab, auth_database: Database) -> None:
        events = await tab.login.logout()

        _assert_signed_out(tab)
        assert await _expiry(auth_database) is None
        assert await tab.login.is_authenticated is False
        clear, redirect = events
        assert "clear_session_storage" in clear.handler.fn.__qualname__
        assert redirect_path(redirect) == "/login"

    @pytest.mark.usefixtures("broken_database")
    async def test_browser_forgets_the_session_even_without_a_database(
        self, tab: Tab
    ) -> None:
        await tab.login.logout()

        _assert_signed_out(tab)

    async def test_other_sessions_stay(
        self, tab: Tab, user: User, auth_database: Database
    ) -> None:
        other = await get_session_service().create(user)

        await tab.login.logout()

        assert await get_session_service().current_user(other.token) == user
        assert await _expiry(auth_database) is not None


class TestCheckAuth:
    async def test_valid_session(self, tab: Tab, user: User) -> None:
        await get_user_service().update(user.user_id, UserUpdate(name="Renamed"))

        assert await tab.login.check_auth() is None

        assert tab.session.user is not None
        assert tab.session.user.name == "Renamed"
        assert tab.session._has_unexpired_cache()

    @pytest.mark.usefixtures("broken_database")
    async def test_cached_expiry_needs_no_database(self, tab: Tab) -> None:
        """Every event runs this check while it holds the lock of the session."""
        tab.login._session_expires_at = datetime.now(UTC) + timedelta(minutes=5)

        assert await tab.login.check_auth() is None

    @pytest.mark.parametrize("reason", ["expired", "revoked", "deactivated"])
    async def test_dead_session_ends_at_the_login_page(
        self, tab: Tab, user: User, auth_database: Database, reason: str
    ) -> None:
        match reason:
            case "expired":
                await _expire(auth_database)
            case "revoked":
                await get_session_service().revoke_all(user.user_id)
            case "deactivated":
                async with auth_database() as session, session.begin():
                    await session.execute(update(UserEntity).values(is_active=False))

        events = await tab.login.check_auth()

        assert events is not None
        assert redirect_path(events[-1]) == "/login"
        _assert_signed_out(tab)
        assert await _expiry(auth_database) is None
        # The login leads back to the page.
        assert tab.login.redirect_to == "/dashboard"

    @pytest.mark.usefixtures("broken_database")
    @pytest.mark.parametrize("stale", [False, True])
    async def test_database_error_refuses_but_keeps_the_session(
        self, tab: Tab, stale: bool
    ) -> None:
        """An outage must not open the pages. The next check may succeed."""
        if stale:
            past = datetime.now(UTC) - timedelta(seconds=1)
            tab.login._session_expires_at = past

        events = await tab.login.check_auth()

        assert events is not None
        assert [redirect_path(event) for event in events] == ["/login"]
        assert tab.session.auth_token != ""
        assert tab.session.session_cookie != ""


class _PrefsState(UserSession):
    """A page of an app that keeps a setting in the browser."""

    view: str = rx.LocalStorage("table", name="test_prefs_view")
    selected_id: int = 0


class TestBrowserStorageOfTheApp:
    """``reset()`` would overwrite the settings of the app's pages."""

    async def test_logout_keeps_it(self, tab: Tab) -> None:
        prefs = await tab.state(_PrefsState)
        prefs.view = "cards"
        prefs.selected_id = 5
        tab.login.redirect_to = "/projects"
        tab.login.oauth_state = "stale"

        await tab.login.logout()

        assert prefs.view == "cards"
        assert prefs.selected_id == 0
        assert tab.login.redirect_to == ""
        assert tab.login.oauth_state == ""

    async def test_login_keeps_it(self, tab: Tab) -> None:
        prefs = await tab.state(_PrefsState)
        prefs.view = "cards"

        await tab.login._prepare_login()

        assert prefs.view == "cards"
