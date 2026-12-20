"""Tests for the UI gates that hide parts of a page."""

from collections.abc import Callable
from functools import partial

import pytest
import reflex as rx

import appkit_mantine as mn
from appkit_user.authentication.components import (
    requires_admin,
    requires_authenticated,
    requires_role,
)

GATES = [
    pytest.param(requires_authenticated, id="authenticated"),
    pytest.param(requires_admin, id="admin"),
    pytest.param(partial(requires_role, role="editor"), id="role"),
]


@pytest.mark.parametrize("gate", GATES)
def test_gate_without_fallback_renders_nothing_else(
    gate: Callable[..., rx.Component],
) -> None:
    rendered = str(gate(mn.text("secret")))

    assert "secret" in rendered
    assert rendered.count("jsx(Fragment,{},null)") == 1


@pytest.mark.parametrize("gate", GATES)
def test_gate_renders_given_fallback(gate: Callable[..., rx.Component]) -> None:
    rendered = str(gate(mn.text("secret"), fallback=mn.text("please sign in")))

    assert "secret" in rendered
    assert "please sign in" in rendered
