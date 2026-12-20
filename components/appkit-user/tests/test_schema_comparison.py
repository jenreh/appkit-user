"""Tests for sorting the differences between two schemas."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Connection, create_engine

from appkit_user.authentication.backend.database.schema_comparison import (
    SchemaDifferences,
    add_missing,
    compare_schema,
)
from appkit_user.authentication.backend.database.schema_migrations import (
    baseline_metadata,
)

THROTTLE = (
    "CREATE TABLE auth_login_throttle (key VARCHAR(64) NOT NULL, "
    "failures INTEGER NOT NULL, window_started_at TIMESTAMP NOT NULL, "
    "locked_until TIMESTAMP, PRIMARY KEY (key))"
)
REQUESTS = (
    "CREATE TABLE auth_password_reset_requests (id INTEGER NOT NULL PRIMARY KEY, "
    "email VARCHAR(200) NOT NULL, ip_address VARCHAR(45), "
    "created TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL, "
    "updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)"
)
STATES = (
    "CREATE TABLE auth_oauth_states (id INTEGER NOT NULL PRIMARY KEY, "
    "user_id INTEGER, "
    "session_id VARCHAR(200) NOT NULL, state VARCHAR(200) NOT NULL, "
    "provider VARCHAR(50) NOT NULL, code_verifier VARCHAR(200), "
    "expires_at TIMESTAMP NOT NULL, "
    "created TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL, "
    "updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL, "
    "FOREIGN KEY(user_id) REFERENCES auth_users (id) ON DELETE SET NULL)"
)


@pytest.fixture
def connection() -> Iterator[Connection]:
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        yield connection
    engine.dispose()


def compare(connection: Connection, ddl: str) -> SchemaDifferences:
    connection.exec_driver_sql(ddl)
    return compare_schema(connection, baseline_metadata())


@pytest.mark.parametrize(
    ("ddl", "old", "new", "expected"),
    [
        (
            THROTTLE,
            "locked_until TIMESTAMP",
            "locked_until TIMESTAMP NOT NULL",
            "auth_login_throttle.locked_until is required, but may be empty",
        ),
        (
            THROTTLE,
            "PRIMARY KEY (key)",
            "PRIMARY KEY (failures)",
            "auth_login_throttle has the primary key (failures), expected (key)",
        ),
        (
            THROTTLE,
            "key VARCHAR(64) NOT NULL, ",
            "",
            "auth_login_throttle.key is missing, and it is the primary key",
        ),
        (
            REQUESTS,
            "created TIMESTAMP DEFAULT CURRENT_TIMESTAMP",
            "created TIMESTAMP",
            "auth_password_reset_requests.created has no default",
        ),
    ],
)
def test_conflicts(
    connection: Connection, ddl: str, old: str, new: str, expected: str
) -> None:
    if "key VARCHAR" in old:
        ddl = ddl.replace(", PRIMARY KEY (key)", "")

    differences = compare(connection, ddl.replace(old, new))

    assert expected in differences.conflicts


@pytest.mark.parametrize(
    ("ddl", "old", "new", "expected"),
    [
        (
            THROTTLE,
            "VARCHAR(64)",
            "VARCHAR(10)",
            "auth_login_throttle.key holds 10 characters, expected 64",
        ),
        (
            STATES,
            ", FOREIGN KEY(user_id) REFERENCES auth_users (id) ON DELETE SET NULL",
            "",
            "auth_oauth_states.user_id has no foreign key to auth_users",
        ),
        (
            STATES,
            " ON DELETE SET NULL",
            "",
            "auth_oauth_states.user_id has no ON DELETE SET NULL rule",
        ),
    ],
)
def test_harmless_differences(
    connection: Connection, ddl: str, old: str, new: str, expected: str
) -> None:
    differences = compare(connection, ddl.replace(old, new))

    assert differences.harmless == [expected]
    assert differences.conflicts == []


def test_matching_table_has_no_differences(connection: Connection) -> None:
    differences = compare(connection, STATES)

    assert (differences.harmless, differences.conflicts) == ([], [])


def test_column_with_a_foreign_key_is_added(connection: Connection) -> None:
    key = ", FOREIGN KEY(user_id) REFERENCES auth_users (id) ON DELETE SET NULL"
    ddl = STATES.replace("user_id INTEGER, ", "").replace(key, "")

    add_missing(connection, compare(connection, ddl))

    # SQLAlchemy does not read the ON DELETE rule of such a key on SQLite.
    rows = connection.exec_driver_sql("PRAGMA foreign_key_list(auth_oauth_states)")
    (found,) = rows.mappings()
    assert (found["from"], found["table"]) == ("user_id", "auth_users")
    assert found["on_delete"] == "SET NULL"


def test_partial_index_does_not_replace_a_full_one(connection: Connection) -> None:
    connection.exec_driver_sql(THROTTLE)
    partial = "CREATE INDEX i ON auth_login_throttle (window_started_at) WHERE key = ''"

    differences = compare(connection, partial)

    assert [i.name for i in differences.indexes] == [
        "idx_login_throttle_window_started"
    ]
