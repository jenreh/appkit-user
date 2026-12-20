"""Build the real Reflex state tree for tests."""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import reflex as rx
from reflex.istate.data import RouterData

from appkit_auth.users import User, UserCreate
from appkit_auth.wiring import get_session_service, get_user_service
from appkit_commons.testing import TEST_PASSWORD
from appkit_user.authentication.states import LoginState, UserSession


@dataclass
class Tab:
    """One browser tab: its states and the page that it shows."""

    root: rx.State
    session: UserSession
    login: LoginState

    def visit(self, path: str, ip: str = "1.2.3.4", **query: str) -> None:
        """Show ``path``. Reflex puts its ``frontend_path`` in front of it."""
        self.root.router = RouterData.from_router_data(
            {
                "pathname": path,
                "asPath": f"{path}?{urlencode(query)}" if query else path,
                "query": query,
                "token": "tab",
                "ip": ip,
                "headers": {"origin": "http://localhost:3000"},
            }
        )

    async def state[T: rx.State](self, cls: type[T]) -> T:
        return await self.root.get_state(cls)


async def open_tab(path: str = "/") -> Tab:
    """A hydrated tab of an anonymous visitor."""
    root = rx.State(_reflex_internal_init=True)  # type: ignore[call-arg]
    tab = Tab(
        root=root,
        session=await root.get_state(UserSession),
        login=await root.get_state(LoginState),
    )
    root.is_hydrated = True
    tab.visit(path)
    return tab


async def add_user(email: str = "alice@example.com", **fields: Any) -> User:
    """Save an approved user who can sign in with ``TEST_PASSWORD``."""
    values = {"name": "Alice", "password": TEST_PASSWORD, "is_verified": True}
    return await get_user_service().create(
        UserCreate(**{"email": email, **values, **fields})
    )


async def sign_in(tab: Tab, user: User) -> str:
    """Give the tab a session of ``user`` and return its token."""
    issued = await get_session_service().create(user)
    tab.login._start_session(issued)  # noqa: SLF001
    return issued.token
