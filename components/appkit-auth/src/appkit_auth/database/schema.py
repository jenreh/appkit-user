"""Create, upgrade and drop the appkit-user database tables.

`init_user_database` is the one upgrade routine. The app start runs it, and so
does `appkit-auth init-db`. It creates the tables of a new database, and brings
an existing one to the newest revision.

An app that needs the tables in its own Alembic history can create them there:

    def upgrade() -> None:
        create_user_tables(op.get_bind())

    def downgrade() -> None:
        drop_user_tables(op.get_bind())
"""

import logging
from collections.abc import Callable, Mapping
from typing import Any, Final

from sqlalchemy import Connection, Table, func, inspect, select
from sqlalchemy.engine.mock import MockConnection

from appkit_auth.database import schema_migrations
from appkit_auth.database.entities import (
    AuthClientEntity,
    EmailLoginAttemptEntity,
    LoginThrottleEntity,
    OAuthAccountEntity,
    OAuthStateEntity,
    PasskeyChallengeEntity,
    PasskeyEntity,
    PasskeyUserEntity,
    PasswordHistoryEntity,
    PasswordResetRequestEntity,
    PasswordResetTokenEntity,
    UserEntity,
    UserSessionEntity,
)
from appkit_auth.database.schema_comparison import add_missing, compare_schema
from appkit_commons.database.entities import Base
from appkit_commons.database.session import get_asyncdb_session

logger = logging.getLogger(__name__)

_ENTITIES: tuple[type[Base], ...] = (
    UserEntity,
    UserSessionEntity,
    OAuthAccountEntity,
    OAuthStateEntity,
    PasswordResetTokenEntity,
    PasswordHistoryEntity,
    PasswordResetRequestEntity,
    EmailLoginAttemptEntity,
    LoginThrottleEntity,
    PasskeyUserEntity,
    PasskeyEntity,
    PasskeyChallengeEntity,
    AuthClientEntity,
)

# Any number works, as long as every process uses the same one.
_POSTGRES_LOCK_ID: Final = 7_164_903_218_556_371
_SQLITE_LOCK_TIMEOUT_MS: Final = 60_000


class UserSchemaError(RuntimeError):
    """The appkit-user tables can't be used with the installed version."""


def _user_tables() -> list[Table]:
    # `Base.metadata` also holds the tables of the app and of other packages.
    return [Base.metadata.tables[e.__tablename__] for e in _ENTITIES]


def _is_offline(connection: Connection) -> bool:
    """`alembic upgrade --sql` only writes SQL, so there is nothing to inspect."""
    return isinstance(connection, MockConnection)


def _missing_tables(connection: Connection) -> list[Table]:
    inspector = inspect(connection)
    return [t for t in _user_tables() if not inspector.has_table(t.name)]


def create_user_tables(connection: Connection) -> list[str]:
    """Create the missing appkit-user tables and return their names.

    Existing tables are not altered. When all tables are new, the newest
    revision is recorded, so that no revision runs on them later.

    Runs in the caller's transaction. In an Alembic migration, pass
    `op.get_bind()`. In offline mode the SQL for all tables is written.
    """
    offline = _is_offline(connection)
    tables = _user_tables() if offline else _missing_tables(connection)
    Base.metadata.create_all(connection, tables=tables, checkfirst=False)
    if len(tables) == len(_ENTITIES):
        schema_migrations.record_newest(connection, offline=offline)

    names = [t.name for t in tables]
    if names:
        logger.info("Created tables: %s", ", ".join(names))
    else:
        logger.info("All appkit-user tables exist, nothing to do")
    return names


def drop_user_tables(connection: Connection) -> None:
    """Drop all appkit-user tables **and their data**, for an Alembic downgrade.

    Fails if tables of the app still reference them: drop those first.
    """
    offline = _is_offline(connection)
    Base.metadata.drop_all(connection, tables=_user_tables(), checkfirst=not offline)
    schema_migrations.drop_record(connection, offline=offline)
    logger.info("Dropped the appkit-user tables")


def is_app_object(
    obj: Any,
    name: str | None,
    type_: str,
    reflected: bool,  # noqa: FBT001 - signature of Alembic's include_object
    compare_to: Any,
) -> bool:
    """Keeps the appkit-user tables out of `alembic revision --autogenerate`.

    Pass it as `include_object` to `context.configure` in the app's `env.py`,
    together with `include_name=is_app_name` to skip reflecting these tables.
    """
    return is_app_name(name, type_, {})


def is_app_name(
    name: str | None,
    type_: str,
    parent_names: Mapping[str, str | None],
) -> bool:
    """Skip reflecting appkit-user tables during Alembic autogenerate.

    Pass it as `include_name` to `context.configure` in the app's `env.py`,
    together with `include_object=is_app_object` for tables in the app's metadata.
    This avoids PostgreSQL SERIAL sequence messages for excluded tables.
    """
    user_tables = {schema_migrations.VERSION_TABLE, *(t.name for t in _user_tables())}
    return type_ != "table" or name not in user_tables


async def init_user_database() -> list[str]:
    """Create or upgrade the appkit-user tables and return the new tables.

    Needs a registered `DatabaseConfig`. Safe to run repeatedly and from several
    processes at once. Everything happens in one transaction, so a failed
    upgrade changes nothing.

    Raises:
        UserSchemaError: If the tables differ in a way that only a person can
            resolve, or were upgraded by a newer appkit-user.
    """
    return await _in_transaction(_upgrade)


async def check_user_database() -> None:
    """Raise `UserSchemaError` unless the tables are up to date. Changes nothing."""
    if not await _in_transaction(_is_up_to_date):
        raise UserSchemaError(
            "The appkit-user tables are missing or out of date. "
            "Run `appkit-auth init-db`, or turn on `authentication.auto_migrate`."
        )


async def _in_transaction[T](work: Callable[[Connection], T]) -> T:
    async with get_asyncdb_session() as session:
        connection = await session.connection()
        return await connection.run_sync(work)


def _is_up_to_date(connection: Connection) -> bool:
    revision = schema_migrations.current_revision(connection)
    if revision is None:
        return False
    if not schema_migrations.is_known_revision(revision):
        raise UserSchemaError(
            f"The appkit-user tables have the revision {revision}, which the "
            "installed appkit-user does not know. Install the newer version again."
        )
    return revision == schema_migrations.newest_revision() and _has_tables(connection)


def _has_tables(connection: Connection) -> bool:
    return len(_missing_tables(connection)) < len(_ENTITIES)


def _upgrade(connection: Connection) -> list[str]:
    # Most starts end here, without waiting for the lock or needing more rights
    # than the app itself.
    if _is_up_to_date(connection):
        return []
    _lock(connection)
    # Another process may have done the work while this one waited.
    if _is_up_to_date(connection):
        return []
    if not _has_tables(connection):
        return create_user_tables(connection)

    added: list[str] = []
    if schema_migrations.current_revision(connection) is None:
        added = _adopt(connection)
    schema_migrations.run_upgrade(connection)
    logger.info(
        "The appkit-user tables are at revision %s",
        schema_migrations.newest_revision(),
    )
    return added


def _lock(connection: Connection) -> None:
    """Let only one process upgrade, until the transaction ends."""
    if connection.dialect.name == "postgresql":
        connection.execute(select(func.pg_advisory_xact_lock(_POSTGRES_LOCK_ID)))
    elif connection.dialect.name == "sqlite":
        timeout = connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one()
        connection.exec_driver_sql(f"PRAGMA busy_timeout = {_SQLITE_LOCK_TIMEOUT_MS}")
        try:
            # The driver would begin with the first INSERT, after the DDL.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        finally:
            connection.exec_driver_sql(f"PRAGMA busy_timeout = {int(timeout)}")


def _adopt(connection: Connection) -> list[str]:
    """Bring tables without a record to revision 1 and record it."""
    differences = compare_schema(connection, schema_migrations.baseline_metadata())
    if differences.conflicts:
        raise UserSchemaError(
            "The appkit-user tables can't be upgraded automatically, nothing was "
            "changed. Resolve these differences first:\n- "
            + "\n- ".join(differences.conflicts)
        )
    for difference in differences.harmless:
        logger.warning("Tables differ from appkit-user: %s", difference)
    for missing in differences.describe_missing():
        logger.warning("Adding the missing %s", missing)
    add_missing(connection, differences)
    schema_migrations.record_baseline(connection)
    return [t.name for t in differences.tables]
