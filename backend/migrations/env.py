from alembic import context
from sqlalchemy import text

from fleet import models  # noqa: F401  (registers the tables)
from fleet.db import Base, get_engine

with get_engine().connect() as connection:
    # Two starting containers must not upgrade at the same time.
    connection.execute(text("SELECT pg_advisory_lock(7777002)"))
    connection.commit()
    try:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    finally:
        connection.rollback()
        connection.execute(text("SELECT pg_advisory_unlock(7777002)"))
        connection.commit()
