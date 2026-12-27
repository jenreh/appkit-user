#!/usr/bin/env python3
"""Copies the appkit-user skill into the jenreh-reflex plugin of agent-skills.

The skill is edited in this repository. Its copy in agent-skills is overwritten,
then the marketplace is validated. Legacy registries are rebuilt with skill-dojo.
Review and commit the result there.

Usage: sync_agent_skill.py <path to the agent-skills checkout>
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

SOURCE = (
    Path(__file__).resolve().parent.parent / "agent-plugin" / "skills" / "appkit-user"
)
PLUGIN = "jenreh-reflex"
TARGET = Path("plugins") / PLUGIN / "skills" / "appkit-user"
LOCK = Path("registry/lock.json")
# Keep the version equal to the one in Taskfile.yml of agent-skills.
SKILL_DOJO = ["uvx", "skill-dojo==0.0.1"]

Runner = Callable[[list[str], Path], None]


def mirror(source: Path, target: Path) -> None:
    """Make target an exact copy of source. The target must already be a skill."""
    if not (target / "SKILL.md").is_file():
        raise FileNotFoundError(f"No skill to overwrite at {target}")
    shutil.rmtree(target)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(".DS_Store"))


def run_command(command: list[str], cwd: Path) -> None:
    subprocess.run(command, cwd=cwd, check=True)


def _read_parts(lock: Path) -> list[object]:
    return json.loads(lock.read_text("utf-8"))["items"][PLUGIN].get("parts", [])


def _write_parts(lock: Path, parts: list[object]) -> None:
    data = json.loads(lock.read_text("utf-8"))
    data["items"][PLUGIN]["parts"] = parts
    text = json.dumps(data, indent=2, ensure_ascii=False)
    lock.write_text(f"{text}\n", "utf-8")


def sync(source: Path, repository: Path, run: Runner = run_command) -> None:
    lock = repository / LOCK
    if not lock.is_file():
        marketplace = repository / ".claude-plugin" / "marketplace.json"
        if not marketplace.is_file():
            raise FileNotFoundError(f"No marketplace or registry found in {repository}")
        mirror(source, repository / TARGET)
        run(["claude", "plugin", "validate", "."], repository)
        return
    parts = _read_parts(lock)
    mirror(source, repository / TARGET)
    # Only this plugin, so that other uncommitted work is not recorded.
    run([*SKILL_DOJO, "lock", "refresh", "--item", PLUGIN], repository)
    # skill-dojo 0.0.1 drops the parts (where bundled agents and servers came
    # from) when it refreshes an edited plugin, so put them back before building.
    _write_parts(lock, parts)
    run([*SKILL_DOJO, "build"], repository)
    run([*SKILL_DOJO, "validate"], repository)


def main(args: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if len(args) != 1:
        log.error("Usage: sync_agent_skill.py <path to the agent-skills checkout>")
        return 2
    repository = Path(args[0]).expanduser().resolve()
    try:
        sync(SOURCE, repository)
    except (FileNotFoundError, subprocess.CalledProcessError) as error:
        log.error("Sync failed, check %s: %s", repository, error)
        return 1
    log.info("Synced. Review and commit the changes in %s", repository)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
