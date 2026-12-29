import os
from pathlib import Path

from alembic import context
from sqlalchemy import text

from fleet import db_role, models  # noqa: F401  (registers the tables)
from fleet.db import Base, get_engine

with get_engine().connect() as connection:
    # Two starting containers must not upgrade at the same time.
    connection.execute(text("SELECT pg_advisory_lock(7777002)"))
    connection.commit()
    try:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
        if path := os.environ.get("FLEET_APP_DB_PASSWORD_FILE"):
            connection.commit()
            db_role.setup(connection, Path(path).read_text(encoding="utf-8").strip())
    finally:
        connection.rollback()
        connection.execute(text("SELECT pg_advisory_unlock(7777002)"))
        connection.commit()
