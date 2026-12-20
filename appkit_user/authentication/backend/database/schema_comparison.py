"""Compares the tables of a database with the tables appkit-user expects.

Sorts every difference by what it takes to resolve it: missing parts can be
added, harmless differences stay, and conflicts need somebody to decide about
the data.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import (
    ARRAY,
    Boolean,
    Column,
    Connection,
    DateTime,
    DefaultClause,
    Dialect,
    Enum,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    inspect,
)
from sqlalchemy.engine.interfaces import ReflectedColumn
from sqlalchemy.engine.reflection import Inspector
from sqlalchemy.types import TypeEngine

__all__ = ["MissingIndex", "SchemaDifferences", "add_missing", "compare_schema"]

# Enum comes first, because it is a String for SQLAlchemy but not for PostgreSQL.
_TYPE_FAMILIES: tuple[type[TypeEngine], ...] = (
    Enum,
    String,
    Boolean,
    Integer,
    DateTime,
    ARRAY,
)


@dataclass(frozen=True)
class MissingIndex:
    table: str
    name: str
    columns: tuple[str, ...]
    unique: bool


@dataclass
class SchemaDifferences:
    tables: list[Table] = field(default_factory=list)
    columns: list[Column] = field(default_factory=list)
    indexes: list[MissingIndex] = field(default_factory=list)
    harmless: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)

    def describe_missing(self) -> list[str]:
        return [
            *(f"table {t.name}" for t in self.tables),
            *(f"column {c.table.name}.{c.name}" for c in self.columns),
            *(f"index {i.name} on {i.table}" for i in self.indexes),
        ]


def compare_schema(connection: Connection, expected: MetaData) -> SchemaDifferences:
    """Compare the database with the expected tables. Changes nothing.

    Additional columns and indexes, and the names of indexes and constraints,
    are ignored.
    """
    differences = SchemaDifferences()
    inspector = inspect(connection)
    for table in expected.sorted_tables:
        if not inspector.has_table(table.name):
            differences.tables.append(table)
            continue
        _compare_columns(table, inspector, connection.dialect, differences)
        _compare_primary_key(table, inspector, differences)
        _compare_indexes(table, inspector, differences)
        _compare_foreign_keys(table, inspector, differences)
    return differences


def add_missing(connection: Connection, differences: SchemaDifferences) -> None:
    """Create the missing tables, columns and indexes."""
    operations = Operations(MigrationContext.configure(connection))
    for table in differences.tables:
        table.create(connection)
    for column in differences.columns:
        # SQLite can't add the foreign key afterwards.
        operations.add_column(
            column.table.name, _detached(column), inline_references=True
        )
    for index in differences.indexes:
        operations.create_index(
            index.name, index.table, list(index.columns), unique=index.unique
        )


def _detached(column: Column) -> Column:
    """The column without its table. Alembic's own copy loses the foreign keys."""
    default = column.server_default
    return Column(
        column.name,
        column.type,
        *(
            ForeignKey(key.target_fullname, ondelete=key.ondelete)
            for key in column.foreign_keys
        ),
        nullable=column.nullable,
        server_default=default.arg if isinstance(default, DefaultClause) else None,
    )


def _compare_columns(
    table: Table,
    inspector: Inspector,
    dialect: Dialect,
    differences: SchemaDifferences,
) -> None:
    found = {c["name"]: c for c in inspector.get_columns(table.name)}
    for column in table.columns:
        actual = found.get(column.name)
        if actual is not None:
            _compare_column(column, actual, dialect, differences)
        elif obstacle := _obstacle_to_adding(column, dialect):
            differences.conflicts.append(f"{column} is missing, and {obstacle}")
        else:
            differences.columns.append(column)


def _obstacle_to_adding(column: Column, dialect: Dialect) -> str | None:
    """Why the column can't be added to a table with rows, or None if it can."""
    if column.primary_key:
        return "it is the primary key"
    if column.nullable:
        return None
    if column.server_default is None:
        return "it is required and has no default"
    if dialect.name == "sqlite":
        # The defaults are the current time, which SQLite refuses here.
        return "SQLite cannot add a column with a computed default"
    return None


def _compare_column(
    column: Column,
    actual: ReflectedColumn,
    dialect: Dialect,
    differences: SchemaDifferences,
) -> None:
    expected_type = column.type.dialect_impl(dialect)
    if not _is_same_family(expected_type, actual["type"]):
        differences.conflicts.append(
            f"{column} has the type {actual['type']!r}, "
            f"expected {expected_type.compile(dialect=dialect)}"
        )
        return
    differences.harmless.extend(
        f"{column} {difference}"
        for difference in _harmless_type_differences(
            expected_type, actual["type"], dialect
        )
    )

    has_default = actual.get("default") is not None
    if column.nullable and not actual["nullable"] and not has_default:
        differences.conflicts.append(f"{column} is required, but may be empty")
    if not column.nullable and actual["nullable"]:
        differences.harmless.append(f"{column} may be empty, but is required")
    if column.server_default is not None and not has_default:
        # The entities leave such a column out of an INSERT.
        target = differences.harmless if actual["nullable"] else differences.conflicts
        target.append(f"{column} has no default")


def _family(type_: TypeEngine) -> type[TypeEngine] | None:
    return next((f for f in _TYPE_FAMILIES if isinstance(type_, f)), None)


def _is_same_family(expected: TypeEngine, actual: TypeEngine) -> bool:
    if _family(expected) is not _family(actual):
        return False
    if isinstance(expected, ARRAY) and isinstance(actual, ARRAY):
        return _is_same_family(expected.item_type, actual.item_type)
    return True


def _harmless_type_differences(
    expected: TypeEngine, actual: TypeEngine, dialect: Dialect
) -> Iterable[str]:
    if isinstance(expected, String) and isinstance(actual, String):
        limit = expected.length
        if actual.length is not None and (limit is None or actual.length < limit):
            wanted = "any length" if limit is None else str(limit)
            yield f"holds {actual.length} characters, expected {wanted}"
    # SQLite stores no time zone, whatever the column is declared as.
    if (
        isinstance(expected, DateTime)
        and isinstance(actual, DateTime)
        and dialect.name != "sqlite"
        and expected.timezone != actual.timezone
    ):
        yield f"is stored {'with' if actual.timezone else 'without'} a time zone"


def _compare_primary_key(
    table: Table, inspector: Inspector, differences: SchemaDifferences
) -> None:
    expected = {c.name for c in table.primary_key.columns}
    actual = set(inspector.get_pk_constraint(table.name)["constrained_columns"])
    if actual != expected:
        differences.conflicts.append(
            f"{table.name} has the primary key ({', '.join(sorted(actual))}), "
            f"expected ({', '.join(sorted(expected))})"
        )


def _compare_indexes(
    table: Table, inspector: Inspector, differences: SchemaDifferences
) -> None:
    # A partial index covers only some rows, so it does not count.
    indexes = [
        i
        for i in inspector.get_indexes(table.name)
        if not any(o.endswith("_where") for o in i.get("dialect_options", {}))
    ]
    constraints = inspector.get_unique_constraints(table.name)
    unique = {
        *(frozenset(c["column_names"]) for c in constraints),
        *(frozenset(i["column_names"]) for i in indexes if i["unique"]),
    }
    ordered = {
        *(tuple(c["column_names"]) for c in constraints),
        *(tuple(i["column_names"]) for i in indexes),
    }
    missing = {c.name for c in differences.columns if c.table is table}
    unavailable = {c.name for c in table.columns} - missing - _names(table, inspector)
    for index in _expected_indexes(table):
        exists = (
            frozenset(index.columns) in unique
            if index.unique
            else index.columns in ordered
        )
        # A column that can't be added is already reported as a conflict.
        if not exists and unavailable.isdisjoint(index.columns):
            differences.indexes.append(index)


def _names(table: Table, inspector: Inspector) -> set[str]:
    return {c["name"] for c in inspector.get_columns(table.name)}


def _expected_indexes(table: Table) -> list[MissingIndex]:
    def build(source: Index | UniqueConstraint, *, unique: bool) -> MissingIndex:
        columns = tuple(c.name for c in source.columns)
        name = source.name or "_".join(("uq", table.name, *columns))
        return MissingIndex(table.name, str(name), columns, unique)

    constraints = [c for c in table.constraints if isinstance(c, UniqueConstraint)]
    return sorted(
        [
            *(build(i, unique=bool(i.unique)) for i in table.indexes),
            *(build(c, unique=True) for c in constraints),
        ],
        key=lambda index: index.name,
    )


def _compare_foreign_keys(
    table: Table, inspector: Inspector, differences: SchemaDifferences
) -> None:
    actual = {
        (tuple(k["constrained_columns"]), k["referred_table"]): k["options"]
        for k in inspector.get_foreign_keys(table.name)
    }
    added = {c.name for c in differences.columns if c.table is table}
    for key in table.foreign_key_constraints:
        columns = tuple(key.column_keys)
        if not added.isdisjoint(columns):
            continue
        where = f"{table.name}.{', '.join(columns)}"
        options = actual.get((columns, key.referred_table.name))
        if options is None:
            differences.harmless.append(
                f"{where} has no foreign key to {key.referred_table.name}"
            )
        elif (options.get("ondelete") or "NO ACTION") != key.ondelete:
            differences.harmless.append(f"{where} has no ON DELETE {key.ondelete} rule")
