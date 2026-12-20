"""Runs the Alembic revisions of the appkit-user tables and records them.

The record is kept in `auth_schema_version`, apart from the `alembic_version`
table of the app. All functions run in the transaction of the caller.
"""

import functools
from pathlib import Path
from typing import Final

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import (
    Column,
    Connection,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    inspect,
    literal_column,
    select,
)

__all__ = [
    "VERSION_TABLE",
    "baseline_metadata",
    "current_revision",
    "drop_record",
    "is_known_revision",
    "newest_revision",
    "record_baseline",
    "record_newest",
    "run_upgrade",
]

VERSION_TABLE: Final = "auth_schema_version"
_BASELINE: Final = "0001"
_SCRIPTS: Final = Path(__file__).parent / "migrations"

# The layout Alembic itself gives a version table.
_version_table = Table(
    VERSION_TABLE,
    MetaData(),
    Column("version_num", String(32), nullable=False),
    PrimaryKeyConstraint("version_num", name=f"{VERSION_TABLE}_pkc"),
)


def _config() -> Config:
    config = Config()
    # Config interpolates `%`, which a path may contain.
    config.set_main_option("script_location", str(_SCRIPTS).replace("%", "%%"))
    config.attributes["version_table"] = VERSION_TABLE
    return config


@functools.cache
def _scripts() -> ScriptDirectory:
    return ScriptDirectory.from_config(_config())


def newest_revision() -> str:
    revision = _scripts().get_current_head()
    if revision is None:
        raise RuntimeError(f"No revisions found in {_SCRIPTS}")
    return revision


def is_known_revision(revision: str) -> bool:
    return any(s.revision == revision for s in _scripts().walk_revisions())


def baseline_metadata() -> MetaData:
    """The tables of revision 1."""
    return _scripts().get_revision(_BASELINE).module.metadata


def current_revision(connection: Connection) -> str | None:
    """The recorded revision, or None without a record."""
    if not inspect(connection).has_table(VERSION_TABLE):
        return None
    return connection.scalar(select(_version_table.c.version_num))


def record_newest(connection: Connection, *, offline: bool = False) -> None:
    """Record the newest revision without running any.

    Offline, the connection only writes SQL: it can neither check for the table
    nor bind parameters, so the revision is part of the statement.
    """
    _version_table.create(connection, checkfirst=not offline)
    if not offline:
        connection.execute(_version_table.delete())
    revision = literal_column(f"'{newest_revision()}'")
    connection.execute(_version_table.insert().values(version_num=revision))


def drop_record(connection: Connection, *, offline: bool = False) -> None:
    _version_table.drop(connection, checkfirst=not offline)


def record_baseline(connection: Connection) -> None:
    """Record revision 1 without running it."""
    config = _config()
    config.attributes["connection"] = connection
    command.stamp(config, _BASELINE)


def run_upgrade(connection: Connection) -> None:
    """Run the revisions that are newer than the recorded one."""
    config = _config()
    config.attributes["connection"] = connection
    command.upgrade(config, "head")
