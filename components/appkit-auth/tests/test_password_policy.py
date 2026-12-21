"""Tests for the password rules."""

import pytest

from appkit_auth.passwords import PasswordRule, broken_rules
from appkit_auth.users.password_policy import PASSWORD_REGEX


@pytest.mark.parametrize(
    ("password", "expected"),
    [
        ("Abcdefgh12!x", []),
        ("Abcdefg12!x", [PasswordRule.LENGTH]),
        ("abcdefgh12!x", [PasswordRule.UPPERCASE]),
        ("ABCDEFGH12!X", [PasswordRule.LOWERCASE]),
        ("Abcdefghij!x", [PasswordRule.DIGIT]),
        ("Abcdefgh123x", [PasswordRule.SPECIAL]),
        ("", list(PasswordRule)),
        # Umlauts count as special characters, not as letters.
        ("ÄÖÜabcdefgh1", [PasswordRule.UPPERCASE]),
    ],
)
def test_names_the_broken_rules(password: str, expected: list[PasswordRule]) -> None:
    assert broken_rules(password) == expected
    assert (PASSWORD_REGEX.match(password) is not None) == (not expected)
