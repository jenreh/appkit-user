"""Tests for scripts/sync_agent_skill.py."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sync_agent_skill.py"
_spec = importlib.util.spec_from_file_location("sync_agent_skill", SCRIPT)
sync_agent_skill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_agent_skill)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    write(root / "SKILL.md", "new")
    write(root / "references" / "scheduler.md", "jobs")
    write(root / ".DS_Store", "junk")
    return root


def test_mirror_copies_changes_and_removes_stale_files(
    tmp_path: Path, source: Path
) -> None:
    target = tmp_path / "target"
    write(target / "SKILL.md", "old")
    write(target / "references" / "removed.md", "stale")

    sync_agent_skill.mirror(source, target)

    files = {p.relative_to(target).as_posix() for p in target.rglob("*.*")}
    assert files == {"SKILL.md", "references/scheduler.md"}
    assert (target / "SKILL.md").read_text() == "new"


def test_mirror_refuses_a_target_that_is_not_a_skill(
    tmp_path: Path, source: Path
) -> None:
    target = tmp_path / "elsewhere"
    write(target / "keep.txt", "mine")

    with pytest.raises(FileNotFoundError):
        sync_agent_skill.mirror(source, target)

    assert (target / "keep.txt").read_text() == "mine"


PARTS = [{"name": "code-simplifier"}]


def test_sync_mirrors_refreshes_and_rebuilds(tmp_path: Path, source: Path) -> None:
    repo = tmp_path / "agent-skills"
    target = repo / sync_agent_skill.TARGET
    lock = repo / "registry" / "lock.json"
    write(target / "SKILL.md", "old")
    write(lock, json.dumps({"items": {"jenreh-reflex": {"parts": PARTS}}}))
    commands: list[str] = []
    parts_at_build: list[object] = []

    def run(command: list[str], cwd: Path) -> None:
        assert cwd == repo
        assert (target / "SKILL.md").read_text() == "new"
        commands.append(" ".join(command[2:]))
        data = json.loads(lock.read_text())
        if command[2] == "lock":
            # skill-dojo 0.0.1 loses the parts of an edited plugin here.
            data["items"]["jenreh-reflex"]["parts"] = []
            write(lock, json.dumps(data))
        if command[2] == "build":
            parts_at_build.append(data["items"]["jenreh-reflex"]["parts"])

    sync_agent_skill.sync(source, repo, run)

    assert commands == ["lock refresh --item jenreh-reflex", "build", "validate"]
    assert parts_at_build == [PARTS]


def test_sync_validates_a_native_plugin_marketplace(
    tmp_path: Path, source: Path
) -> None:
    repo = tmp_path / "agent-skills"
    target = repo / sync_agent_skill.TARGET
    write(target / "SKILL.md", "old")
    write(repo / ".claude-plugin/marketplace.json", '{"name": "jenreh"}')
    commands: list[list[str]] = []

    def run(command: list[str], cwd: Path) -> None:
        assert cwd == repo
        commands.append(command)

    sync_agent_skill.sync(source, repo, run)

    assert (target / "SKILL.md").read_text() == "new"
    assert commands == [["claude", "plugin", "validate", "."]]
    assert not (repo / "registry").exists()


def test_sync_checks_layout_before_overwriting_target(
    tmp_path: Path, source: Path
) -> None:
    repo = tmp_path / "unknown-layout"
    target = repo / sync_agent_skill.TARGET
    write(target / "SKILL.md", "uncommitted work")
    with pytest.raises(FileNotFoundError):
        sync_agent_skill.sync(source, repo)
    assert (target / "SKILL.md").read_text() == "uncommitted work"
