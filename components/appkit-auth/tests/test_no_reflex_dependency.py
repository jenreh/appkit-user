"""appkit-auth must work where Reflex and appkit-user are not installed."""

import subprocess
import sys

_IMPORT_EVERYTHING = """
import pkgutil, sys
for name in ("reflex", "reflex_base", "appkit_user", "appkit_mantine", "appkit_ui"):
    sys.modules[name] = None
import appkit_auth
skipped = ("appkit_auth.database.migrations", "appkit_auth.testing")
for module in pkgutil.walk_packages(appkit_auth.__path__, "appkit_auth."):
    if module.name.startswith(skipped) or module.name.endswith("__main__"):
        continue
    __import__(module.name)
    print(module.name)
"""


def test_every_module_imports_without_reflex() -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _IMPORT_EVERYTHING],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "appkit_auth.fastapi.dependencies" in result.stdout
