"""appkit-auth works without Reflex, and neither package needs appkit-ui."""

import ast
import tomllib
from pathlib import Path

import pytest

COMPONENTS = Path(__file__).resolve().parent.parent / "components"
FORBIDDEN = {
    "appkit-auth": {
        "appkit_mantine",
        "appkit_ui",
        "appkit_user",
        "reflex",
        "reflex_base",
    },
    "appkit-user": {"appkit_ui"},
}
SOURCES = [
    pytest.param(package, path, id=str(path.relative_to(COMPONENTS)))
    for package in FORBIDDEN
    for path in sorted((COMPONENTS / package / "src").rglob("*.py"))
]


def _imported_packages(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    packages: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            packages.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            packages.add(node.module.split(".")[0])
    return packages


def test_sources_found() -> None:
    assert {param.values[0] for param in SOURCES} == set(FORBIDDEN)


@pytest.mark.parametrize(("package", "path"), SOURCES)
def test_module_imports_no_forbidden_package(package: str, path: Path) -> None:
    assert not _imported_packages(path) & FORBIDDEN[package]


@pytest.mark.parametrize("package", FORBIDDEN)
def test_pyproject_declares_no_forbidden_package(package: str) -> None:
    text = (COMPONENTS / package / "pyproject.toml").read_text("utf-8")
    dependencies = tomllib.loads(text)["project"]["dependencies"]
    forbidden = tuple(name.replace("_", "-") for name in FORBIDDEN[package])

    assert not [d for d in dependencies if d.startswith(forbidden)]
