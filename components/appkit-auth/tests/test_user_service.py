"""Tests for the administration of users, against a real database."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_auth.database.entities import UserEntity, UserSessionEntity
from appkit_auth.passwords import PasswordRule
from appkit_auth.unit_of_work import sql_unit_of_work
from appkit_auth.users import (
    EmailAlreadyUsedError,
    UnknownRoleError,
    UserCreate,
    UserNotFoundError,
    UserUpdate,
    WeakPasswordError,
    get_name_from_email,
)
from appkit_auth.users.services import UserService
from appkit_auth.wiring import get_user_service
from appkit_commons.registry import service_registry
from appkit_commons.testing import TEST_PASSWORD

type Database = async_sessionmaker[AsyncSession]


@pytest.fixture
def service(auth_database: Database) -> UserService:  # noqa: ARG001
    return get_user_service()


async def _entity(db: Database, user_id: int) -> UserEntity:
    async with db() as session:
        return await session.get_one(UserEntity, user_id)


async def _add_session(db: Database, user_id: int) -> None:
    async with db() as session, session.begin():
        session.add(
            UserSessionEntity(
                user_id=user_id,
                session_id=f"hash-of-{user_id}",
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )


async def _session_count(db: Database) -> int:
    async with db() as session:
        query = select(func.count()).select_from(UserSessionEntity)
        return (await session.execute(query)).scalar_one()


class TestCreate:
    async def test_stores_the_user_with_a_hashed_password(
        self, service: UserService, auth_database: Database
    ) -> None:
        user = await service.create(
            UserCreate(
                name="Ada", email="ada@example.com", password=TEST_PASSWORD, roles=["x"]
            )
        )

        assert user.user_id > 0
        assert (user.name, user.email, user.roles) == ("Ada", "ada@example.com", ["x"])
        entity = await _entity(auth_database, user.user_id)
        assert entity.check_password(TEST_PASSWORD)
        assert entity._password != TEST_PASSWORD  # noqa: SLF001

    async def test_refuses_a_weak_password(
        self, service: UserService, auth_database: Database
    ) -> None:
        with pytest.raises(WeakPasswordError) as raised:
            await service.create(UserCreate(email="ada@example.com", password="a"))

        assert PasswordRule.LENGTH in raised.value.rules
        assert await service.find_by_email("ada@example.com") is None

    async def test_without_a_password_stores_no_hash(
        self, service: UserService, auth_database: Database
    ) -> None:
        user = await service.create(UserCreate(email="ada@example.com"))

        entity = await _entity(auth_database, user.user_id)
        assert entity._password is None  # noqa: SLF001
        assert not entity.check_password("")

    async def test_fills_in_name_and_default_role(self, service: UserService) -> None:
        user = await service.create(UserCreate(email="ada@example.com"))

        assert user.name == "ada"
        assert user.roles == ["user"]

    async def test_refuses_an_address_in_use(self, service: UserService) -> None:
        await service.create(UserCreate(email="ada@example.com"))

        with pytest.raises(EmailAlreadyUsedError):
            await service.create(UserCreate(email="ada@example.com"))

        assert len(await service.list_users()) == 1


class TestRead:
    async def test_list_is_ordered_and_paginated(self, service: UserService) -> None:
        for name in ("c", "a", "b"):
            await service.create(UserCreate(email=f"{name}@example.com"))

        assert [u.email for u in await service.list_users(limit=2)] == [
            "a@example.com",
            "b@example.com",
        ]
        assert [u.email for u in await service.list_users(offset=2)] == [
            "c@example.com"
        ]

    async def test_get(self, service: UserService) -> None:
        created = await service.create(UserCreate(email="ada@example.com"))

        assert await service.get(created.user_id) == created

    async def test_get_unknown_user(self, service: UserService) -> None:
        with pytest.raises(UserNotFoundError):
            await service.get(99)

    async def test_find_by_email(self, service: UserService) -> None:
        created = await service.create(UserCreate(email="ada@example.com"))

        assert await service.find_by_email("ada@example.com") == created
        assert await service.find_by_email("bob@example.com") is None


class TestUpdate:
    async def test_changes_only_the_given_fields(
        self, service: UserService, auth_database: Database
    ) -> None:
        created = await service.create(
            UserCreate(
                name="Ada",
                email="ada@example.com",
                password=TEST_PASSWORD,
                avatar_url="https://example.com/ada.png",
                is_verified=True,
                needs_password_reset=True,
                roles=["editor"],
            )
        )

        updated = await service.update(created.user_id, UserUpdate(name="Ada L."))

        assert updated == created.model_copy(update={"name": "Ada L."})
        entity = await _entity(auth_database, created.user_id)
        assert entity.avatar_url == "https://example.com/ada.png"
        assert entity.needs_password_reset
        assert entity.check_password(TEST_PASSWORD)

    async def test_empty_password_keeps_the_old_one(
        self, service: UserService, auth_database: Database
    ) -> None:
        user = await service.create(
            UserCreate(email="ada@example.com", password=TEST_PASSWORD)
        )

        await service.update(user.user_id, UserUpdate(password=""))

        entity = await _entity(auth_database, user.user_id)
        assert entity.check_password(TEST_PASSWORD)

    async def test_new_password_replaces_the_old_one(
        self, service: UserService, auth_database: Database
    ) -> None:
        user = await service.create(
            UserCreate(email="ada@example.com", password=TEST_PASSWORD)
        )

        await service.update(user.user_id, UserUpdate(password=f"{TEST_PASSWORD}-new"))

        entity = await _entity(auth_database, user.user_id)
        assert entity.check_password(f"{TEST_PASSWORD}-new")

    async def test_refuses_a_weak_password(
        self, service: UserService, auth_database: Database
    ) -> None:
        user = await service.create(
            UserCreate(email="ada@example.com", password=TEST_PASSWORD)
        )

        with pytest.raises(WeakPasswordError) as raised:
            await service.update(user.user_id, UserUpdate(password="short"))

        assert PasswordRule.LENGTH in raised.value.rules
        entity = await _entity(auth_database, user.user_id)
        assert entity.check_password(TEST_PASSWORD)

    async def test_unknown_user(self, service: UserService) -> None:
        with pytest.raises(UserNotFoundError):
            await service.update(99, UserUpdate(name="x"))

    async def test_refuses_an_address_in_use(self, service: UserService) -> None:
        await service.create(UserCreate(email="ada@example.com"))
        bob = await service.create(UserCreate(email="bob@example.com"))

        with pytest.raises(EmailAlreadyUsedError):
            await service.update(bob.user_id, UserUpdate(email="ada@example.com"))

        assert (await service.get(bob.user_id)).email == "bob@example.com"

    @pytest.mark.parametrize(
        "change",
        [
            UserUpdate(password=f"{TEST_PASSWORD}-new"),
            UserUpdate(is_active=False),
            UserUpdate(is_admin=False),
            UserUpdate(roles=["user", "editor"]),
        ],
        ids=["new password", "deactivated", "no longer admin", "role removed"],
    )
    async def test_lost_rights_end_the_sessions(
        self, service: UserService, auth_database: Database, change: UserUpdate
    ) -> None:
        user = await service.create(
            UserCreate(email="a@x.de", is_admin=True, roles=["editor", "auditor"])
        )
        await _add_session(auth_database, user.user_id)

        await service.update(user.user_id, change)

        assert await _session_count(auth_database) == 0

    @pytest.mark.parametrize(
        "change",
        [
            UserUpdate(name="New"),
            UserUpdate(is_admin=True),
            UserUpdate(roles=["editor"]),
        ],
        ids=["renamed", "becomes admin", "only the placeholder role removed"],
    )
    async def test_other_changes_keep_the_sessions(
        self, service: UserService, auth_database: Database, change: UserUpdate
    ) -> None:
        user = await service.create(UserCreate(email="a@x.de", roles=["user"]))
        await _add_session(auth_database, user.user_id)

        await service.update(user.user_id, change)

        assert await _session_count(auth_database) == 1


class TestDelete:
    async def test_removes_user_and_sessions(
        self, service: UserService, auth_database: Database
    ) -> None:
        user = await service.create(UserCreate(email="ada@example.com"))
        await _add_session(auth_database, user.user_id)

        await service.delete(user.user_id)

        assert await service.list_users() == []
        assert await _session_count(auth_database) == 0

    async def test_unknown_user(self, service: UserService) -> None:
        with pytest.raises(UserNotFoundError):
            await service.delete(99)


class TestApprove:
    async def test_verifies_the_user_and_gives_the_default_role(
        self, service: UserService, auth_database: Database
    ) -> None:
        async with auth_database() as session, session.begin():
            session.add(UserEntity(id=5, email="p@x.de", is_verified=False, roles=[]))

        user = await service.approve(5)

        assert user.is_verified
        assert user.roles == ["user"]

    async def test_keeps_existing_roles(self, service: UserService) -> None:
        user = await service.create(UserCreate(email="a@x.de", roles=["editor"]))

        assert (await service.approve(user.user_id)).roles == ["editor"]

    async def test_unknown_user(self, service: UserService) -> None:
        with pytest.raises(UserNotFoundError):
            await service.approve(99)


class TestGrantAndRevokeRoles:
    async def test_grant_adds_to_the_roles(
        self, service: UserService, auth_database: Database
    ) -> None:
        user = await service.create(UserCreate(email="a@x.de", roles=["editor"]))
        await _add_session(auth_database, user.user_id)

        changed = await service.grant_roles(user.user_id, ["editor", "auditor"])

        assert changed.roles == ["editor", "auditor"]
        assert await service.get(user.user_id) == changed
        assert await _session_count(auth_database) == 1

    async def test_revoke_ends_the_sessions(
        self, service: UserService, auth_database: Database
    ) -> None:
        user = await service.create(
            UserCreate(email="a@x.de", roles=["editor", "auditor"])
        )
        await _add_session(auth_database, user.user_id)

        changed = await service.revoke_roles(user.user_id, ["editor", "absent"])

        assert changed.roles == ["auditor"]
        assert await _session_count(auth_database) == 0

    async def test_the_default_role_replaces_the_last_one(
        self, service: UserService
    ) -> None:
        user = await service.create(UserCreate(email="a@x.de", roles=["editor"]))

        changed = await service.revoke_roles(user.user_id, ["editor"])

        assert changed.roles == ["user"]

    async def test_unknown_user(self, service: UserService) -> None:
        with pytest.raises(UserNotFoundError):
            await service.grant_roles(99, ["editor"])
        with pytest.raises(UserNotFoundError):
            await service.revoke_roles(99, ["editor"])


class TestKnownRoles:
    @pytest.fixture
    def strict(self, auth_database: Database) -> UserService:  # noqa: ARG002
        """Only these roles can be given."""
        return UserService(sql_unit_of_work, known_roles=frozenset({"editor"}))

    async def test_create_refuses_an_unknown_role(
        self, strict: UserService, auth_database: Database
    ) -> None:
        with pytest.raises(UnknownRoleError) as refused:
            await strict.create(UserCreate(email="a@x.de", roles=["editor", "edtor"]))

        assert refused.value.roles == ["edtor"]
        async with auth_database() as session:
            query = select(func.count()).select_from(UserEntity)
            assert (await session.execute(query)).scalar_one() == 0

    @pytest.mark.parametrize("roles", [[], ["user"], ["editor"], ["user", "editor"]])
    async def test_known_roles(self, strict: UserService, roles: list[str]) -> None:
        user = await strict.create(UserCreate(email="a@x.de", roles=roles))

        assert user.roles == (roles or ["user"])

    async def test_update_refuses_only_new_unknown_roles(
        self, strict: UserService, service: UserService
    ) -> None:
        """A role that the app has retired must not block other changes."""
        user = await service.create(UserCreate(email="a@x.de", roles=["retired"]))

        kept = await strict.update(
            user.user_id, UserUpdate(name="Ada", roles=["retired", "editor"])
        )
        assert kept.roles == ["retired", "editor"]

        with pytest.raises(UnknownRoleError):
            await strict.update(user.user_id, UserUpdate(roles=["other"]))
        assert (await strict.get(user.user_id)).roles == ["retired", "editor"]

    async def test_grant_refuses_an_unknown_role(
        self, strict: UserService, service: UserService
    ) -> None:
        user = await service.create(UserCreate(email="a@x.de", roles=["retired"]))

        with pytest.raises(UnknownRoleError) as refused:
            await strict.grant_roles(user.user_id, ["editor", "edtor"])

        assert refused.value.roles == ["edtor"]
        assert (await strict.get(user.user_id)).roles == ["retired"]

    async def test_registered_policy_decides(self, auth_database: Database) -> None:  # noqa: ARG002
        service_registry().register(
            AccessPolicy([RoleDefinition(name="editor", label="Editor")])
        )
        try:
            with pytest.raises(UnknownRoleError):
                await get_user_service().create(
                    UserCreate(email="a@x.de", roles=["other"])
                )
        finally:
            service_registry().unregister(AccessPolicy)

    async def test_every_role_is_known_without_a_policy(
        self, service: UserService
    ) -> None:
        user = await service.create(UserCreate(email="a@x.de", roles=["anything"]))

        assert user.roles == ["anything"]


@pytest.mark.parametrize(
    ("email", "name", "expected"),
    [
        ("john.doe@example.com", "John Doe", "John Doe"),
        ("john.doe@example.com", None, "john.doe"),
        ("john.doe@example.com", "   ", "john.doe"),
        ("no-address", "", ""),
        (None, None, None),
    ],
)
def test_get_name_from_email(
    email: str | None, name: str | None, expected: str | None
) -> None:
    assert get_name_from_email(email, name) == expected
