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
    check_password,
    loses_rights,
    with_defaults,
)

logger = logging.getLogger(__name__)


class UserStore(Protocol):
    """Where the users are kept.

    ``add`` and ``save`` raise ``EmailAlreadyUsedError``.
    """

    async def find(self, user_id: int) -> User | None: ...
    async def find_by_email(self, email: str) -> User | None: ...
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

    async def find_by_email(self, email: str) -> User | None:
        """The user with exactly this address."""
        async with self._unit_of_work() as work:
            return await work.users.find_by_email(email)

    async def create(self, user: UserCreate) -> User:
        """Create a user. Without a password it can only sign in with OAuth.

        Raises:
            EmailAlreadyUsedError: If another user has the address.
            UnknownRoleError: If the app does not declare a role.
            WeakPasswordError: If the password breaks the password policy.
        """
        self._check_roles(user.roles)
        password_hash = await _hashed(user.password)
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
            WeakPasswordError: If the new password breaks the password policy.
        """
        password_hash = await _hashed(changes.password)
        async with self._unit_of_work() as work:
            before = await self._require(work, user_id)
            return await self._change(work, before, changes, password_hash)

    async def grant_roles(self, user_id: int, roles: list[str]) -> User:
        """Give a user more roles. Roles that the user already has are no error.

        Raises:
            UserNotFoundError: If there is no such user.
            UnknownRoleError: If the app does not declare a new role.
        """
        async with self._unit_of_work() as work:
            user = await self._require(work, user_id)
            changes = UserUpdate(roles=list(dict.fromkeys([*user.roles, *roles])))
            return await self._change(work, user, changes)

    async def revoke_roles(self, user_id: int, roles: list[str]) -> User:
        """Take roles away, which ends the sessions of the user.

        Roles that the user does not have are no error.

        Raises:
            UserNotFoundError: If there is no such user.
        """
        async with self._unit_of_work() as work:
            user = await self._require(work, user_id)
            changes = UserUpdate(roles=[r for r in user.roles if r not in roles])
            return await self._change(work, user, changes)

    async def delete(self, user_id: int) -> None:
        """Delete a user and everything that belongs to it.

        Raises:
            UserNotFoundError: If there is no such user.
        """
        async with self._unit_of_work() as work:
            if not await work.users.remove(user_id):
                raise UserNotFoundError(user_id)
        logger.info("Deleted user_id=%s", user_id)

    async def enable_password(self, user_id: int) -> User:
        """Restore the password login of a user who lost the passkeys.

        There is no password afterwards: the user sets one with a reset email.

        Raises:
            UserNotFoundError: If there is no such user.
        """
        async with self._unit_of_work() as work:
            user = await self._require(work, user_id)
            restored = await work.users.save(
                user.model_copy(update={"passkey_only": False})
            )
        logger.info("Enabled the password login: user_id=%s", user_id)
        return restored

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

    async def _change(
        self,
        work: UserUnitOfWork,
        before: User,
        changes: UserUpdate,
        password_hash: str | None = None,
    ) -> User:
        self._check_roles(changes.roles or [], already_given=before.roles)
        changed = changes.apply_to(before)
        # An administrator restores the password login of a user who lost the
        # passkeys, with a new password or a forced reset.
        if password_hash or changes.needs_password_reset:
            changed = changed.model_copy(update={"passkey_only": False})
        after = await work.users.save(changed)
        if password_hash:
            await work.users.set_password(before.user_id, password_hash)
        if password_hash or loses_rights(before, after):
            await work.sessions.remove_all(before.user_id)
        logger.info("Updated user_id=%s", before.user_id)
        return after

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


async def _hashed(password: str) -> str | None:
    """The hash of a new password, None for none. It must meet the policy."""
    if not password:
        return None
    check_password(password)
    return await hash_password(password)
