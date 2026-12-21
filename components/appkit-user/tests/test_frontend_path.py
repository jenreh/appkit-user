"""appkit-user gives appkit-auth the path prefix of the Reflex app."""

import subprocess
import sys

import pytest

from appkit_auth.configuration import get_auth_config
from appkit_auth.public_path import public_prefix
from appkit_user.testing import set_public_path_prefix


def test_prefix_is_the_frontend_path(monkeypatch: pytest.MonkeyPatch) -> None:
    set_public_path_prefix(monkeypatch, "/knai")

    assert public_prefix() == "/knai"
    assert get_auth_config().effective_session_cookie_name == "knai_session"


def test_any_import_of_the_package_is_enough() -> None:
    script = (
        "import os; os.environ['REFLEX_FRONTEND_PATH'] = 'knai'\n"
        "import appkit_user.configuration\n"
        "from appkit_auth.public_path import public_prefix\n"
        "print(public_prefix())"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script], capture_output=True, text=True, check=False
    )

    assert result.stdout.strip() == "/knai", result.stderr
