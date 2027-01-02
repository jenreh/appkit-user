"""Tests for upgrading the appkit-user tables, on SQLite and on PostgreSQL."""

import asyncio
import logging
import shutil
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from _databases import DIALECTS, async_url, empty_database
from sqlalchemy import Connection, Engine, Table, create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from appkit_auth.database import is_app_name, schema, schema_migrations
from appkit_auth.database.schema import (
    UserSchemaError,
    check_user_database,
    create_user_tables,
    init_user_database,
    is_app_object,
)
from appkit_commons.database.sessionmanager import AsyncSessionManager

LEGACY = Path(__file__).parent / "legacy_schemas"
TABLES = {t.name for t in schema._user_tables()}
RECORD = schema_migrations.VERSION_TABLE
INSERT_USER = (
    "INSERT INTO auth_users (email, is_verified, is_admin, is_active, "
    "needs_password_reset, roles) "
    "VALUES ('{email}', true, false, true, false, '{roles}')"
)


@pytest.fixture(params=DIALECTS)
def url(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[str]:
    with empty_database(request.param, tmp_path) as address:
        yield address


@pytest.fixture
def engine(url: str) -> Iterator[Engine]:
    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def _configured_database(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Let the routines under test open `url`, with one engine per call."""

    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        manager = AsyncSessionManager(async_url(url))
        try:
            async with manager.session() as opened:
                yield opened
        finally:
            await manager.close()

    monkeypatch.setattr(schema, "get_asyncdb_session", session)


def run(engine: Engine, *statements: str) -> None:
    with engine.begin() as connection:
        for statement in statements:
            connection.exec_driver_sql(statement)


def build_baseline(engine: Engine) -> None:
    """The tables of revision 1 without a record, as older versions left them."""
    schema_migrations.baseline_metadata().create_all(engine)


def add_user(engine: Engine, email: str = "a@example.com") -> None:
    roles = "{user}" if engine.dialect.name == "postgresql" else '["user"]'
    run(engine, INSERT_USER.format(email=email, roles=roles))


def emails(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        rows = connection.exec_driver_sql("SELECT email FROM auth_users")
        return list(rows.scalars())


def revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return schema_migrations.current_revision(connection)


def describe(connection: Connection) -> dict[str, Any]:
    """Everything the inspector knows about the appkit-user tables."""
    inspector = inspect(connection)

    def by_name(items: list[Any]) -> list[str]:
        return sorted(repr(sorted(item.items(), key=str)) for item in items)

    return {
        table: {
            "columns": by_name(
                [{**c, "type": repr(c["type"])} for c in inspector.get_columns(table)]
            ),
            "primary key": inspector.get_pk_constraint(table),
            "foreign keys": by_name(inspector.get_foreign_keys(table)),
            "unique": by_name(inspector.get_unique_constraints(table)),
            "indexes": by_name(inspector.get_indexes(table)),
        }
        for table in sorted({*TABLES, RECORD})
    }


def snapshot(engine: Engine) -> dict[str, Any]:
    with engine.connect() as connection:
        return describe(connection)


# ============================================================================
# The revisions and the entities describe the same schema
# ============================================================================


def test_upgraded_database_equals_a_new_one(url: str, engine: Engine) -> None:
    with engine.begin() as connection:
        schema_migrations.run_upgrade(connection)
        upgraded = describe(connection)
        schema.drop_user_tables(connection)
        create_user_tables(connection)
        created = describe(connection)

    assert upgraded == created


# ============================================================================
# Each state a database can be in
# ============================================================================


async def test_empty_database_gets_all_tables_at_the_newest_revision(
    engine: Engine,
) -> None:
    created = await init_user_database()

    assert set(created) == TABLES
    assert revision(engine) == schema_migrations.newest_revision()


async def test_matching_database_is_recorded_and_unchanged(engine: Engine) -> None:
    build_baseline(engine)
    add_user(engine)

    assert await init_user_database() == []

    assert revision(engine) == schema_migrations.newest_revision()
    assert emails(engine) == ["a@example.com"]


async def test_second_run_changes_nothing(engine: Engine) -> None:
    await init_user_database()
    before = snapshot(engine)

    assert await init_user_database() == []
    assert snapshot(engine) == before


async def test_missing_parts_are_logged_and_added(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    build_baseline(engine)
    add_user(engine)
    run(
        engine,
        "DROP TABLE auth_login_throttle",
        "DROP INDEX ix_oauth_states_expires_at",
        "ALTER TABLE auth_oauth_states DROP COLUMN code_verifier",
    )

    with caplog.at_level(logging.WARNING):
        created = await init_user_database()

    assert created == ["auth_login_throttle"]
    inspector = inspect(engine)
    assert inspector.has_table("auth_login_throttle")
    assert inspector.has_index("auth_oauth_states", "ix_oauth_states_expires_at")
    assert "code_verifier" in {
        c["name"] for c in inspector.get_columns("auth_oauth_states")
    }
    assert emails(engine) == ["a@example.com"]
    for part in (
        "table auth_login_throttle",
        "column auth_oauth_states.code_verifier",
        "index ix_oauth_states_expires_at",
    ):
        assert part in caplog.text


async def test_missing_unique_rule_is_restored(engine: Engine) -> None:
    build_baseline(engine)
    _remove_unique_email(engine)

    await init_user_database()

    add_user(engine)
    with pytest.raises(IntegrityError):
        add_user(engine)


async def test_failed_upgrade_is_rolled_back(engine: Engine) -> None:
    build_baseline(engine)
    _remove_unique_email(engine)
    run(engine, "DROP TABLE auth_login_throttle")
    add_user(engine)
    add_user(engine)

    # Two users share an address, so the unique index can't be created.
    with pytest.raises(IntegrityError):
        await init_user_database()

    inspector = inspect(engine)
    assert not inspector.has_table("auth_login_throttle")
    assert not inspector.has_table(RECORD)
    assert len(emails(engine)) == 2


def _remove_unique_email(engine: Engine) -> None:
    if engine.dialect.name == "postgresql":
        run(engine, "ALTER TABLE auth_users DROP CONSTRAINT auth_users_email_key")
        return
    # SQLite can't drop a constraint.
    with engine.connect() as connection:
        ddl = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE name = 'auth_users'"
        ).scalar_one()
    without = ddl.replace("UNIQUE (email)", "CHECK (id > 0)")
    assert without != ddl
    run(engine, "DROP TABLE auth_users", without)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (
            ["ALTER TABLE auth_users DROP COLUMN is_verified"],
            "auth_users.is_verified is missing, and it is required",
        ),
        (
            [
                "ALTER TABLE auth_login_throttle DROP COLUMN failures",
                "ALTER TABLE auth_login_throttle ADD COLUMN failures TEXT",
            ],
            "auth_login_throttle.failures has the type",
        ),
    ],
)
async def test_conflict_stops_the_upgrade_and_changes_nothing(
    engine: Engine, change: list[str], expected: str
) -> None:
    build_baseline(engine)
    run(engine, "DROP TABLE auth_password_history", *change)

    with pytest.raises(UserSchemaError, match=expected):
        await init_user_database()

    inspector = inspect(engine)
    assert not inspector.has_table(RECORD)
    assert not inspector.has_table("auth_password_history")


async def test_all_conflicts_are_listed_at_once(engine: Engine) -> None:
    build_baseline(engine)
    run(
        engine,
        "ALTER TABLE auth_users DROP COLUMN is_admin",
        "ALTER TABLE auth_users DROP COLUMN is_active",
    )

    with pytest.raises(UserSchemaError) as error:
        await init_user_database()

    assert "auth_users.is_admin" in str(error.value)
    assert "auth_users.is_active" in str(error.value)


async def test_required_time_is_added_where_the_database_can(engine: Engine) -> None:
    build_baseline(engine)
    run(engine, "ALTER TABLE auth_sessions DROP COLUMN updated")

    if engine.dialect.name == "sqlite":
        with pytest.raises(UserSchemaError, match="SQLite cannot add"):
            await init_user_database()
        return

    await init_user_database()
    columns = {c["name"]: c for c in inspect(engine).get_columns("auth_sessions")}
    assert columns["updated"]["default"] == "now()"
    assert not columns["updated"]["nullable"]


async def test_additions_and_other_names_are_ignored(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    build_baseline(engine)
    run(
        engine,
        "ALTER TABLE auth_users ADD COLUMN department VARCHAR(20)",
        "CREATE INDEX app_index ON auth_users (name)",
        "DROP INDEX ix_oauth_accounts_user_id",
        "CREATE INDEX another_name ON auth_oauth_accounts (user_id)",
        "CREATE TABLE auth_of_the_app (id INTEGER)",
    )

    with caplog.at_level(logging.WARNING):
        assert await init_user_database() == []

    assert caplog.text == ""
    assert not inspect(engine).has_index(
        "auth_oauth_accounts", "ix_oauth_accounts_user_id"
    )


async def test_tables_of_a_newer_version_are_refused(engine: Engine) -> None:
    await init_user_database()
    run(engine, "UPDATE auth_schema_version SET version_num = '9999'")

    with pytest.raises(UserSchemaError, match="9999"):
        await init_user_database()


# ============================================================================
# Later revisions
# ============================================================================

LATER_REVISION = """
import sqlalchemy as sa
from alembic import op

revision = "later_test"
down_revision = "__CURRENT_HEAD__"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_users", sa.Column("nickname", sa.String(50)))
"""


@pytest.fixture
def later_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A later appkit-user, which adds a column in the next revision."""
    scripts = tmp_path / "100% migrations"
    shutil.copytree(schema_migrations._SCRIPTS, scripts)
    file = scripts / "versions" / "rev_later_test_nickname.py"
    file.write_text(
        LATER_REVISION.replace("__CURRENT_HEAD__", schema_migrations.newest_revision())
    )
    monkeypatch.setattr(schema_migrations, "_SCRIPTS", scripts)
    schema_migrations._scripts.cache_clear()
    yield file
    schema_migrations._scripts.cache_clear()


@pytest.mark.parametrize("recorded", [False, True])
async def test_later_revisions_run_on_an_existing_database(
    engine: Engine, later_revision: Path, recorded: bool
) -> None:
    build_baseline(engine)
    if recorded:
        with engine.begin() as connection:
            schema_migrations.record_baseline(connection)
    add_user(engine)

    await init_user_database()

    assert revision(engine) == "later_test"
    assert "nickname" in {c["name"] for c in inspect(engine).get_columns("auth_users")}
    assert emails(engine) == ["a@example.com"]


async def test_no_revision_runs_on_a_new_database(
    engine: Engine, later_revision: Path
) -> None:
    await init_user_database()

    assert revision(engine) == "later_test"
    columns = {c["name"] for c in inspect(engine).get_columns("auth_users")}
    assert "nickname" not in columns


async def test_failing_revision_leaves_the_database_as_it_was(
    engine: Engine, later_revision: Path
) -> None:
    later_revision.write_text(
        later_revision.read_text() + "    raise ValueError('broken')\n"
    )
    build_baseline(engine)
    run(engine, "DROP TABLE auth_login_throttle")

    with pytest.raises(ValueError, match="broken"):
        await init_user_database()

    inspector = inspect(engine)
    assert not inspector.has_table(RECORD)
    assert not inspector.has_table("auth_login_throttle")
    assert "nickname" not in {c["name"] for c in inspector.get_columns("auth_users")}


# ============================================================================
# Databases built by the revisions that apps already have
# ============================================================================


async def test_database_of_an_existing_app_is_adopted(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    sources = sorted(LEGACY.glob(f"*_{engine.dialect.name}.sql"))
    assert sources
    for source in sources:
        run(engine, *_statements(source))
        add_user(engine)

        with caplog.at_level(logging.WARNING):
            await init_user_database()

        assert revision(engine) == schema_migrations.newest_revision(), source.name
        assert set(inspect(engine).get_table_names()) == {*TABLES, RECORD}
        assert emails(engine) == ["a@example.com"]
        assert "auth_users.last_login may be empty" in caplog.text
        with engine.begin() as connection:
            schema.drop_user_tables(connection)


def _statements(source: Path) -> list[str]:
    lines = source.read_text("utf-8").splitlines()
    code = "\n".join(line for line in lines if not line.startswith("--"))
    return [s for s in code.split(";") if s.strip()]


# ============================================================================
# Several processes, and the check without an upgrade
# ============================================================================


@pytest.mark.parametrize("existing", [False, True])
async def test_concurrent_starts_do_the_work_once(
    engine: Engine, existing: bool
) -> None:
    if existing:
        build_baseline(engine)
        run(engine, "DROP TABLE auth_login_throttle")

    results = await asyncio.gather(*(init_user_database() for _ in range(5)))

    assert sorted(map(len, results)) == [0, 0, 0, 0, 1 if existing else len(TABLES)]
    assert revision(engine) == schema_migrations.newest_revision()


async def test_check_refuses_databases_that_are_not_up_to_date(
    engine: Engine,
) -> None:
    with pytest.raises(UserSchemaError, match="init-db"):
        await check_user_database()
    build_baseline(engine)
    with pytest.raises(UserSchemaError, match="init-db"):
        await check_user_database()
    assert not inspect(engine).has_table(RECORD)

    await init_user_database()
    await check_user_database()


# ============================================================================
# Alembic in the app
# ============================================================================


def test_autogenerate_leaves_the_tables_alone(engine: Engine) -> None:
    from alembic.autogenerate import compare_metadata  # noqa: PLC0415
    from alembic.migration import MigrationContext  # noqa: PLC0415
    from sqlalchemy import MetaData  # noqa: PLC0415

    with engine.begin() as connection:
        create_user_tables(connection)
        connection.exec_driver_sql("CREATE TABLE app_table (id INTEGER)")
        context = MigrationContext.configure(
            connection, opts={"include_object": is_app_object}
        )
        changes = compare_metadata(context, MetaData())

    assert [(name, table.name) for name, table in changes] == [
        ("remove_table", "app_table")
    ]


@pytest.mark.parametrize("shared_metadata", [False, True])
def test_autogenerate_does_not_reflect_auth_tables(
    engine: Engine, shared_metadata: bool
) -> None:
    from alembic.autogenerate import compare_metadata  # noqa: PLC0415
    from alembic.migration import MigrationContext  # noqa: PLC0415
    from sqlalchemy import MetaData  # noqa: PLC0415

    reflected: set[str] = set()
    metadata = MetaData()
    if shared_metadata:
        for table in schema._user_tables():
            table.to_metadata(metadata)

    def record_reflection(_inspector: Any, table: Table, _column: Any) -> None:
        reflected.add(table.name)

    with engine.begin() as connection:
        create_user_tables(connection)
        connection.exec_driver_sql("CREATE TABLE app_table (id INTEGER)")
        context = MigrationContext.configure(
            connection,
            opts={"include_name": is_app_name, "include_object": is_app_object},
        )
        event.listen(Table, "column_reflect", record_reflection)
        try:
            changes = compare_metadata(context, metadata)
        finally:
            event.remove(Table, "column_reflect", record_reflection)

    assert reflected == {"app_table"}
    assert [(name, table.name) for name, table in changes] == [
        ("remove_table", "app_table")
    ]
