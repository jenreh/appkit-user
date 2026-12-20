"""Tests for roles and permissions."""

import logging
from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from appkit_auth.access import AccessPolicy, RoleDefinition
from appkit_auth.users import User
from appkit_auth.wiring import get_access_policy
from appkit_commons.registry import service_registry
from appkit_commons.roles import Role


def _role(name: str, *permissions: str) -> RoleDefinition:
    return RoleDefinition(
        name=name, label=name.title(), permissions=frozenset(permissions)
    )


@pytest.fixture
def policy() -> AccessPolicy:
    return AccessPolicy(
        [
            _role("reader", "report:read"),
            _role("editor", "report:read", "report:write"),
            _role("guest"),
        ]
    )


@pytest.mark.parametrize(
    ("roles", "expected"),
    [
        ([], set()),
        (["reader"], {"report:read"}),
        (["reader", "editor"], {"report:read", "report:write"}),
        (["guest"], set()),
        # Stored by an older version of the app.
        (["retired"], set()),
        (["retired", "reader"], {"report:read"}),
    ],
)
def test_permissions_come_from_the_roles(
    policy: AccessPolicy, roles: list[str], expected: set[str]
) -> None:
    user = User(roles=roles)

    assert policy.permissions_of(user) == expected
    assert policy.allows(user, "report:read") is ("report:read" in expected)
    assert policy.allows(user, "report:write") is ("report:write" in expected)


def test_administrator_holds_every_declared_permission(policy: AccessPolicy) -> None:
    admin = User(is_admin=True)

    assert policy.permissions_of(admin) == {"report:read", "report:write"}
    assert policy.allows(admin, "report:write")


@pytest.mark.parametrize("is_admin", [False, True])
def test_undeclared_permission_is_refused_for_everyone(
    policy: AccessPolicy, is_admin: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """A typo in a route must not open it, and somebody has to notice it."""
    user = User(roles=["editor"], is_admin=is_admin)

    with caplog.at_level(logging.ERROR):
        assert policy.allows(user, "report:raed") is False

    assert "report:raed" in caplog.text


@pytest.mark.parametrize(
    "permission",
    ["", "report", "report:", ":read", "Report:read", "report:read:all", "a b:c", "*"],
)
def test_malformed_permission_fails_at_construction(permission: str) -> None:
    with pytest.raises(ValidationError, match="resource:action"):
        _role("editor", permission)


def test_duplicate_role_fails_at_construction() -> None:
    with pytest.raises(ValueError, match="editor"):
        AccessPolicy([_role("editor", "report:read"), _role("editor")])


def test_definition_is_a_role_of_appkit_commons() -> None:
    """So the user administration of appkit-user takes the same list."""
    assert isinstance(_role("editor"), Role)


def test_catalog_keeps_the_order(policy: AccessPolicy) -> None:
    assert [role.name for role in policy.roles] == ["reader", "editor", "guest"]


class TestWiring:
    @pytest.fixture(autouse=True)
    def clean_registry(self) -> Iterator[None]:
        yield
        service_registry().unregister(AccessPolicy)

    def test_registered_policy(self, policy: AccessPolicy) -> None:
        service_registry().register(policy)

        assert get_access_policy() is policy

    def test_without_a_policy_nobody_has_permissions(self) -> None:
        policy = get_access_policy()

        assert policy.roles == ()
        assert policy.permissions_of(User(is_admin=True, roles=["x"])) == frozenset()
