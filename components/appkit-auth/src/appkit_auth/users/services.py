"""Administration of users."""

import logging
from collections.abc import Callable, Iterable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

from appkit_auth.hashing import hash_password
from appkit_auth.users.domain import (
    DefaultUserRoles,
    UnknownRoleError,
    User,
    UserCreate,
    UserNotFoundError,
    UserUpdate,
    loses_rights,
    with_defaults,
)

logger = logging.getLogger(__name__)


class UserStore(Protocol):
    """Where the users are kept.

    ``add`` and ``save`` raise ``EmailAlreadyUsedError``.
    """

    async def find(self, user_id: int) -> User | None: ...
    async def find_page(self, limit: int, offset: int) -> list[User]: ...
    async def add(self, user: User, password_hash: str | None = None) -> User: ...
    async def save(self, user: User) -> User: ...
    async def set_password(self, user_id: int, password_hash: str) -> None: ...
    async def remove(self, user_id: int) -> bool: ...


class SessionRevoker(Protocol):
    """Ends the sessions of a user."""

    async def remove_all(self, user_id: int) -> int: ...


class UserUnitOfWork(Protocol):
    """One transaction."""

    @property
    def users(self) -> UserStore: ...
    @property
    def sessions(self) -> SessionRevoker: ...


class UserService:
    """Creates, changes and deletes users.

    The caller has to check that the acting user may do this.
    """

    def __init__(
        self,
        unit_of_work: Callable[[], AbstractAsyncContextManager[UserUnitOfWork]],
        known_roles: frozenset[str] | None = None,
    ) -> None:
        """Without ``known_roles``, every role name can be given to a user."""
        self._unit_of_work = unit_of_work
        self._known_roles = known_roles

    async def list_users(self, limit: int = 200, offset: int = 0) -> list[User]:
        """Users ordered by email address."""
        async with self._unit_of_work() as work:
            return await work.users.find_page(limit, offset)

    async def get(self, user_id: int) -> User:
        """Raises ``UserNotFoundError`` for an unknown id."""
        async with self._unit_of_work() as work:
            return await self._require(work, user_id)

    async def create(self, user: UserCreate) -> User:
        """Create a user. Without a password it can only sign in with OAuth.

        Raises:
            EmailAlreadyUsedError: If another user has the address.
            UnknownRoleError: If the app does not declare a role.
        """
        self._check_roles(user.roles)
        password_hash = await hash_password(user.password) if user.password else None
        async with self._unit_of_work() as work:
            created = await work.users.add(with_defaults(user), password_hash)
        logger.info("Created user_id=%s", created.user_id)
        return created

    async def update(self, user_id: int, changes: UserUpdate) -> User:
        """Change a user.

        A new password, deactivation or lost rights also end all sessions of
        the user, in the same transaction. Otherwise a stolen session would
        survive. This includes the sessions of the acting administrator.

        Raises:
            UserNotFoundError: If there is no such user.
            EmailAlreadyUsedError: If another user has the new address.
            UnknownRoleError: If the app does not declare a new role. Roles
                that the user already has may stay.
        """
        password_hash = (
            await hash_password(changes.password) if changes.password else None
        )
        async with self._unit_of_work() as work:
            before = await self._require(work, user_id)
            self._check_roles(changes.roles or [], already_given=before.roles)
            after = await work.users.save(changes.apply_to(before))
            if password_hash:
                await work.users.set_password(user_id, password_hash)
            if password_hash or loses_rights(before, after):
                await work.sessions.remove_all(user_id)
        logger.info("Updated user_id=%s", user_id)
        return after

    async def delete(self, user_id: int) -> None:
        """Delete a user and everything that belongs to it.

        Raises:
            UserNotFoundError: If there is no such user.
        """
        async with self._unit_of_work() as work:
            if not await work.users.remove(user_id):
                raise UserNotFoundError(user_id)
        logger.info("Deleted user_id=%s", user_id)

    async def approve(self, user_id: int) -> User:
        """Give a user who awaits approval access to the app.

        Raises:
            UserNotFoundError: If there is no such user.
        """
        approval = UserUpdate(is_verified=True)
        async with self._unit_of_work() as work:
            user = await self._require(work, user_id)
            approved = await work.users.save(approval.apply_to(user))
        logger.info("Approved user_id=%s", user_id)
        return approved

    def _check_roles(self, roles: list[str], already_given: Iterable[str] = ()) -> None:
        if self._known_roles is None:
            return
        allowed = {*self._known_roles, *already_given, DefaultUserRoles.USER}
        if unknown := [role for role in roles if role not in allowed]:
            raise UnknownRoleError(unknown)

    @staticmethod
    async def _require(work: UserUnitOfWork, user_id: int) -> User:
        user = await work.users.find(user_id)
        if user is None:
            raise UserNotFoundError(user_id)
        return user
