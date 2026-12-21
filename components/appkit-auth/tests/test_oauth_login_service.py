"""Tests for the sign-in with an OAuth provider."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, timedelta
from threading import get_ident
from typing import Any

import pytest
from _fakes import FakeClock
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.database.entities import (
    OAuthAccountEntity,
    OAuthStateEntity,
    UserEntity,
)
from appkit_auth.oauth import OAuthLogin, OAuthLoginError, OAuthLoginService
from appkit_auth.sessions import SessionIssuer
from appkit_auth.unit_of_work import SqlUnitOfWork, sql_unit_of_work
from appkit_auth.users import User, UserCreate, UserUpdate
from appkit_auth.wiring import get_session_service, get_user_service

Database = async_sessionmaker[AsyncSession]

_PROFILE = {
    "id": "12345678",
    "email": "test@example.com",
    "email_verified": True,
    "email_linkable": True,
    "name": "Test User",
    "avatar_url": "https://example.com/12345678.png",
}
_TOKEN = {
    "access_token": "gho_access",
    "token_type": "bearer",
    "scope": "read:user,user:email",
}


@dataclass
class _Provider:
    """The identity provider, without the network."""

    profile: dict[str, Any] = field(default_factory=lambda: dict(_PROFILE))
    token: dict[str, Any] = field(default_factory=lambda: dict(_TOKEN))
    exchanges: list[tuple[str, str, str, str | None]] = field(default_factory=list)
    threads: set[int] = field(default_factory=set)
    states: int = 0

    def enabled_providers(self) -> list[str]:
        return ["github", "azure"]

    def get_auth_url(self, provider: str) -> tuple[str, str, str | None]:
        self.states += 1
        state = f"state-{self.states}"
        return f"https://{provider}/authorize?state={state}", state, "verifier"

    def exchange_code_for_token(
        self, provider: str, code: str, state: str, code_verifier: str | None = None
    ) -> dict[str, Any]:
        self.threads.add(get_ident())
        self.exchanges.append((provider, code, state, code_verifier))
        return self.token

    def get_user_info(self, _provider: str, _token: dict[str, Any]) -> dict[str, Any]:
        self.threads.add(get_ident())
        return self.profile


@dataclass
class _Notices:
    """The approval notices, and what the database held when they were sent."""

    users: list[User] = field(default_factory=list)

    def schedule(self, user: User) -> None:
        self.users.append(user)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def provider() -> _Provider:
    return _Provider()


@pytest.fixture
def notices() -> _Notices:
    return _Notices()


def _service(
    provider: _Provider,
    notices: _Notices,
    clock: FakeClock,
    *,
    require_approval: bool = False,
    unit_of_work: Any = sql_unit_of_work,
) -> OAuthLoginService:
    return OAuthLoginService(
        unit_of_work,
        provider,
        SessionIssuer(timedelta(minutes=25), clock),
        clock,
        notifier=notices,
        require_approval=require_approval,
        state_lifetime=timedelta(minutes=25),
    )


@pytest.fixture
def service(
    auth_database: Database,  # noqa: ARG001
    provider: _Provider,
    notices: _Notices,
    clock: FakeClock,
) -> OAuthLoginService:
    return _service(provider, notices, clock)


@pytest.fixture
def gated(
    auth_database: Database,  # noqa: ARG001
    provider: _Provider,
    notices: _Notices,
    clock: FakeClock,
) -> OAuthLoginService:
    """Like ``service``, but new users need approval."""
    return _service(provider, notices, clock, require_approval=True)


async def _login(service: OAuthLoginService, provider: str = "github") -> OAuthLogin:
    request = await service.begin(provider)
    return await service.complete(provider, "code", request.state, request.state)


async def _refusal(service: OAuthLoginService) -> str:
    with pytest.raises(OAuthLoginError) as refused:
        await _login(service)
    return refused.value.code


async def _add_user(**fields: Any) -> User:
    return await get_user_service().create(
        UserCreate(**{"email": _PROFILE["email"], "is_verified": True, **fields})
    )


async def _all[T](database: Database, entity: type[T]) -> list[T]:
    async with database() as session:
        return list((await session.execute(select(entity))).scalars())


class TestBegin:
    async def test_returns_the_page_of_the_provider(
        self, service: OAuthLoginService, auth_database: Database, clock: FakeClock
    ) -> None:
        request = await service.begin("github", browser_id="tab")

        assert request.url == f"https://github/authorize?state={request.state}"
        (row,) = await _all(auth_database, OAuthStateEntity)
        assert (row.state, row.provider, row.session_id) == (
            request.state,
            "github",
            "tab",
        )
        assert row.code_verifier == "verifier"
        assert row.expires_at.replace(tzinfo=UTC) == clock.now + timedelta(minutes=25)

    async def test_replaces_the_state_of_the_same_browser(
        self, service: OAuthLoginService, auth_database: Database
    ) -> None:
        await service.begin("github", browser_id="tab")
        other = await service.begin("github", browser_id="other")
        second = await service.begin("github", browser_id="tab")

        states = {row.state for row in await _all(auth_database, OAuthStateEntity)}
        assert states == {other.state, second.state}

    async def test_unnamed_browsers_do_not_disturb_each_other(
        self, service: OAuthLoginService, auth_database: Database
    ) -> None:
        await service.begin("github")
        await service.begin("github")

        assert len(await _all(auth_database, OAuthStateEntity)) == 2

    async def test_expired_states_are_removed(
        self, service: OAuthLoginService, auth_database: Database, clock: FakeClock
    ) -> None:
        await service.begin("github")
        clock.advance(minutes=26)
        request = await service.begin("github")

        (row,) = await _all(auth_database, OAuthStateEntity)
        assert row.state == request.state

    @pytest.mark.parametrize("name", ["google", "nonsense", ""])
    async def test_provider_that_is_not_enabled(
        self, service: OAuthLoginService, name: str
    ) -> None:
        with pytest.raises(OAuthLoginError) as refused:
            await service.begin(name)

        assert refused.value.code == "unsupported_provider"

    def test_enabled_providers(self, service: OAuthLoginService) -> None:
        assert service.enabled_providers() == ["github", "azure"]


class TestCompleteState:
    async def test_creates_a_session_and_removes_the_state(
        self, service: OAuthLoginService, provider: _Provider, auth_database: Database
    ) -> None:
        login = await _login(service)

        current = await get_session_service().current_user(login.session.token)
        assert current == login.user
        assert provider.exchanges == [("github", "code", "state-1", "verifier")]
        assert await _all(auth_database, OAuthStateEntity) == []

    async def test_provider_is_called_off_the_event_loop(
        self, service: OAuthLoginService, provider: _Provider
    ) -> None:
        await _login(service)

        assert get_ident() not in provider.threads

    async def test_provider_is_called_outside_of_a_transaction(
        self,
        auth_database: Database,  # noqa: ARG002
        provider: _Provider,
        notices: _Notices,
        clock: FakeClock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        open_transactions: list[int] = [0]
        seen: list[int] = []

        @asynccontextmanager
        async def counted() -> AsyncGenerator[SqlUnitOfWork]:
            open_transactions[0] += 1
            async with sql_unit_of_work() as work:
                yield work
            open_transactions[0] -= 1

        def exchange(*_args: Any) -> dict[str, Any]:
            seen.append(open_transactions[0])
            return dict(_TOKEN)

        monkeypatch.setattr(provider, "exchange_code_for_token", exchange)

        await _login(_service(provider, notices, clock, unit_of_work=counted))

        assert seen == [0]

    @pytest.mark.parametrize("expected", ["", "other", "stäte"])
    async def test_state_of_another_browser(
        self, service: OAuthLoginService, provider: _Provider, expected: str
    ) -> None:
        """Otherwise an attacker could log a victim into the attacker's account."""
        request = await service.begin("github")

        with pytest.raises(OAuthLoginError) as refused:
            await service.complete("github", "code", request.state, expected)

        assert refused.value.code == "invalid_state"
        assert provider.exchanges == []

    async def test_state_works_only_once(
        self, service: OAuthLoginService, provider: _Provider
    ) -> None:
        request = await service.begin("github")
        await service.complete("github", "code", request.state, request.state)

        with pytest.raises(OAuthLoginError) as refused:
            await service.complete("github", "code", request.state, request.state)

        assert refused.value.code == "invalid_state"
        assert len(provider.exchanges) == 1

    async def test_parallel_callbacks_create_one_session(
        self,
        service: OAuthLoginService,
        provider: _Provider,
        auth_database: Database,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The other callback took the state while this one asked the provider."""
        request = await service.begin("github")
        original = provider.get_user_info

        async def remove() -> None:
            async with sql_unit_of_work() as work:
                await work.oauth_states.remove(request.state, "github")

        async def call(function: Any, *args: Any) -> Any:
            if function == original:
                await remove()
            return function(*args)

        monkeypatch.setattr("appkit_auth.oauth.services.asyncio.to_thread", call)

        with pytest.raises(OAuthLoginError) as refused:
            await service.complete("github", "code", request.state, request.state)

        assert refused.value.code == "invalid_state"
        assert await _all(auth_database, UserEntity) == []

    async def test_expired_state(
        self, service: OAuthLoginService, clock: FakeClock
    ) -> None:
        request = await service.begin("github")
        clock.advance(minutes=25)

        with pytest.raises(OAuthLoginError) as refused:
            await service.complete("github", "code", request.state, request.state)

        assert refused.value.code == "invalid_state"

    async def test_state_of_another_provider(self, service: OAuthLoginService) -> None:
        request = await service.begin("github")

        with pytest.raises(OAuthLoginError) as refused:
            await service.complete("azure", "code", request.state, request.state)

        assert refused.value.code == "invalid_state"

    async def test_unusable_answer_of_the_provider(
        self,
        service: OAuthLoginService,
        provider: _Provider,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def unusable(*_args: Any) -> dict[str, Any]:
            raise ValueError("<reflex.Var>secret</reflex.Var>")

        monkeypatch.setattr(provider, "get_user_info", unusable)

        with pytest.raises(OAuthLoginError) as refused:
            await _login(service)

        assert refused.value.code == "provider_error"
        assert "secret" not in str(refused.value)


class TestNewUser:
    async def test_gets_access_without_approval(
        self,
        service: OAuthLoginService,
        auth_database: Database,
        notices: _Notices,
        clock: FakeClock,
    ) -> None:
        login = await _login(service)

        assert login.created
        assert login.user.email == _PROFILE["email"]
        assert login.user.name == _PROFILE["name"]
        assert login.user.avatar_url == _PROFILE["avatar_url"]
        assert login.user.is_verified
        assert login.user.is_active
        assert login.user.roles == ["user"]
        assert notices.users == []
        (row,) = await _all(auth_database, UserEntity)
        assert row.last_login.replace(tzinfo=UTC) == clock.now

    async def test_awaits_approval(
        self, gated: OAuthLoginService, notices: _Notices
    ) -> None:
        login = await _login(gated)

        assert login.created
        assert not login.user.is_verified
        assert login.user.is_active
        assert login.user.roles == []
        assert notices.users == [login.user]

    async def test_name_defaults_to_the_address(
        self, service: OAuthLoginService, provider: _Provider
    ) -> None:
        provider.profile["name"] = ""

        assert (await _login(service)).user.name == "test"

    async def test_unconfirmed_address_creates_nothing(
        self, service: OAuthLoginService, provider: _Provider, auth_database: Database
    ) -> None:
        provider.profile["email_verified"] = False

        assert await _refusal(service) == "email_not_confirmed"
        assert await _all(auth_database, UserEntity) == []

    async def test_no_address_creates_nothing(
        self, service: OAuthLoginService, provider: _Provider, auth_database: Database
    ) -> None:
        provider.profile["email"] = ""

        assert await _refusal(service) == "email_not_confirmed"
        assert await _all(auth_database, UserEntity) == []

    async def test_unlinkable_address_may_sign_up(
        self, gated: OAuthLoginService, provider: _Provider
    ) -> None:
        provider.profile["email_linkable"] = False

        login = await _login(gated, "azure")

        assert login.created
        assert not login.user.is_verified

    async def test_no_notice_if_nothing_was_saved(
        self,
        gated: OAuthLoginService,
        notices: _Notices,
        auth_database: Database,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        async def crash(*_args: object) -> None:
            raise RuntimeError("db")

        monkeypatch.setattr(
            "appkit_auth.sessions.repositories.SqlSessionStore.add", crash
        )
        with pytest.raises(RuntimeError, match="db"):
            await _login(gated)

        assert notices.users == []
        assert await _all(auth_database, UserEntity) == []


class TestKnownAddress:
    async def test_links_the_existing_user(
        self, gated: OAuthLoginService, auth_database: Database, notices: _Notices
    ) -> None:
        user = await _add_user(is_admin=True, roles=["editor"])

        login = await _login(gated)

        assert not login.created
        assert login.user.user_id == user.user_id
        assert login.user.is_admin
        assert login.user.roles == ["editor"]
        assert login.user.name == _PROFILE["name"]
        assert notices.users == []
        (account,) = await _all(auth_database, OAuthAccountEntity)
        assert (account.user_id, account.provider) == (user.user_id, "github")

    async def test_pending_user_stays_pending(
        self, service: OAuthLoginService, notices: _Notices
    ) -> None:
        await _add_user(is_verified=False)

        assert not (await _login(service)).user.is_verified
        assert notices.users == []

    async def test_unconfirmed_address_takes_nothing_over(
        self, service: OAuthLoginService, provider: _Provider, auth_database: Database
    ) -> None:
        """Anyone can enter the address of somebody else at a provider."""
        await _add_user()
        provider.profile["email_verified"] = False

        assert await _refusal(service) == "email_not_confirmed"
        assert await _all(auth_database, OAuthAccountEntity) == []

    @pytest.mark.parametrize("linkable", [False, None])
    async def test_unlinkable_address_takes_nothing_over(
        self,
        service: OAuthLoginService,
        provider: _Provider,
        auth_database: Database,
        linkable: bool | None,
    ) -> None:
        """nOAuth: the admin of an Entra tenant can give a user any address."""
        user = await _add_user()
        del provider.profile["email_linkable"]
        if linkable is not None:
            provider.profile["email_linkable"] = linkable

        assert await _refusal(service) == "account_exists"
        assert await _all(auth_database, OAuthAccountEntity) == []
        assert await get_user_service().list_users() == [user]

    async def test_deactivated_user_is_refused(
        self, service: OAuthLoginService, auth_database: Database
    ) -> None:
        await _add_user(is_active=False)

        assert await _refusal(service) == "account_inactive"
        assert await _all(auth_database, OAuthAccountEntity) == []


class TestLinkedAccount:
    @pytest.fixture
    async def user(self, service: OAuthLoginService) -> User:
        return (await _login(service)).user

    async def test_updates_the_profile(
        self, service: OAuthLoginService, provider: _Provider, user: User
    ) -> None:
        provider.profile |= {
            "email": "new@example.com",
            "name": "New Name",
            "avatar_url": "https://example.com/new.png",
        }

        login = await _login(service)

        assert not login.created
        assert login.user.user_id == user.user_id
        assert login.user.email == "new@example.com"
        assert login.user.name == "New Name"
        assert login.user.avatar_url == "https://example.com/new.png"

    async def test_keeps_what_the_provider_does_not_say(
        self, service: OAuthLoginService, provider: _Provider, user: User
    ) -> None:
        """Apple leaves the address out after the first login."""
        provider.profile = {"id": _PROFILE["id"], "email": "", "name": ""}

        assert (await _login(service)).user == user

    @pytest.mark.parametrize("flag", ["email_verified", "email_linkable"])
    async def test_ignores_an_address_nobody_vouches_for(
        self, service: OAuthLoginService, provider: _Provider, user: User, flag: str
    ) -> None:
        provider.profile |= {"email": "victim@example.com", flag: False}

        login = await _login(service)

        assert login.user.user_id == user.user_id
        assert login.user.email == _PROFILE["email"]

    async def test_new_address_of_another_user(
        self, service: OAuthLoginService, provider: _Provider, user: User
    ) -> None:
        await _add_user(email="taken@example.com")
        provider.profile["email"] = "taken@example.com"

        assert await _refusal(service) == "account_exists"
        assert await get_user_service().get(user.user_id) == user

    async def test_deactivated_user_is_refused(
        self, service: OAuthLoginService, user: User
    ) -> None:
        await get_user_service().update(user.user_id, UserUpdate(is_active=False))

        assert await _refusal(service) == "account_inactive"

    async def test_login_does_not_approve(
        self, service: OAuthLoginService, user: User
    ) -> None:
        await get_user_service().update(user.user_id, UserUpdate(is_verified=False))

        assert not (await _login(service)).user.is_verified

    async def test_account_of_another_provider_is_another_one(
        self, service: OAuthLoginService, user: User, auth_database: Database
    ) -> None:
        login = await _login(service, "azure")

        assert login.user.user_id == user.user_id
        providers = {
            account.provider
            for account in await _all(auth_database, OAuthAccountEntity)
        }
        assert providers == {"github", "azure"}


async def test_account_without_an_id_is_refused(
    service: OAuthLoginService, provider: _Provider
) -> None:
    """All of them would share one account."""
    del provider.profile["id"]

    assert await _refusal(service) == "provider_error"


class TestProviderTokens:
    async def _account(
        self,
        service: OAuthLoginService,
        provider: _Provider,
        database: Database,
        **token: Any,
    ) -> OAuthAccountEntity:
        provider.token = {"access_token": "token"} | token
        await _login(service)
        (account,) = await _all(database, OAuthAccountEntity)
        return account

    async def test_are_stored(
        self,
        service: OAuthLoginService,
        provider: _Provider,
        auth_database: Database,
        clock: FakeClock,
    ) -> None:
        account = await self._account(
            service,
            provider,
            auth_database,
            refresh_token="refresh",
            token_type="bearer",
            scope=["read:user", "user:email"],
            expires_in=7200,
        )

        assert account.access_token == "token"
        assert account.refresh_token == "refresh"
        assert account.token_type == "bearer"
        assert account.scope == "read:user user:email"
        assert account.account_email == _PROFILE["email"]
        assert account.expires_at is not None
        expected = clock.now.replace(second=0, microsecond=0) + timedelta(hours=2)
        assert account.expires_at.replace(tzinfo=UTC) == expected

    async def test_next_login_replaces_them(
        self, service: OAuthLoginService, provider: _Provider, auth_database: Database
    ) -> None:
        first = await self._account(
            service, provider, auth_database, refresh_token="refresh", expires_in=60
        )
        # No expiry in the answer keeps the old one, an empty one removes it.
        unchanged = await self._account(service, provider, auth_database, scope="a")
        removed = await self._account(
            service, provider, auth_database, access_token="new", expires_in=None
        )

        assert (unchanged.refresh_token, unchanged.scope) == (None, "a")
        assert unchanged.expires_at == first.expires_at
        assert removed.access_token == "new"
        assert removed.expires_at is None
