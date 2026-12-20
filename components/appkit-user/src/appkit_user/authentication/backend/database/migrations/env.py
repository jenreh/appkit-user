"""Alembic environment for the appkit-user tables.

Run by `schema_migrations`, which passes its open connection. There is no
`alembic.ini` and no offline mode: the app's own Alembic setup is separate.
"""

from alembic import context

context.configure(
    connection=context.config.attributes["connection"],
    version_table=context.config.attributes["version_table"],
)

with context.begin_transaction():
    context.run_migrations()
