"""Empty databases for tests that run on SQLite and on PostgreSQL."""

import os
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url

POSTGRES_URL_VARIABLE = "TEST_POSTGRES_URL"
DIALECTS = ("sqlite", "postgresql")


@contextmanager
def empty_database(dialect: str, folder: Path) -> Iterator[str]:
    """The synchronous URL of a new database.

    PostgreSQL needs a server on which databases can be created. Its address is
    in `TEST_POSTGRES_URL`. Without it the test is skipped.
    """
    if dialect == "sqlite":
        yield f"sqlite:///{folder / 'test.db'}"
        return

    server = os.environ.get(POSTGRES_URL_VARIABLE)
    if not server:
        pytest.skip(f"{POSTGRES_URL_VARIABLE} is not set")
    name = f"test_{secrets.token_hex(8)}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.exec_driver_sql(f"CREATE DATABASE {name}")
    try:
        yield make_url(server).set(database=name).render_as_string(False)
    finally:
        with admin.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")
        admin.dispose()


def async_url(url: str) -> str:
    """The URL for an asynchronous engine. psycopg serves both kinds."""
    return url.replace("sqlite:", "sqlite+aiosqlite:")
