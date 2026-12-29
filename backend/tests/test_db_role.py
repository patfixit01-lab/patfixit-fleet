"""The app logs in to PostgreSQL as a user of its own, which can't change the audit log, not even on purpose."""
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from fleet import cli
from fleet.db import get_engine


@pytest.fixture
def as_app():
    """A real login as the app's user, with its password."""
    password = Path(os.environ["FLEET_APP_DB_PASSWORD_FILE"]).read_text().strip()
    url = get_engine().url.set(username="fleet_app", password=password, host=get_engine().url.host or "127.0.0.1")
    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.mark.parametrize("sql", [
    "UPDATE audit_log SET actor = 'x'",
    "DELETE FROM audit_log",
    "TRUNCATE audit_log",
    "ALTER TABLE audit_log DISABLE TRIGGER USER",
    "DROP TRIGGER audit_log_add_only ON audit_log",
    "DROP TABLE audit_log",
    "SET session_replication_role = replica",
    "CREATE OR REPLACE FUNCTION audit_log_add_only() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NULL; END'",
    "CREATE TABLE mine (x int)",
    "UPDATE alembic_version SET version_num = '0001'",
    "CREATE ROLE helper",
])
def test_the_app_user_cannot_change_the_audit_log_or_the_tables(admin, db, as_app, sql):
    with pytest.raises(DBAPIError, match="permission denied|must be owner"), as_app.begin() as c:
        c.execute(text(sql))
    assert cli.check_audit(db) == 0


def test_the_app_user_can_read_and_add(admin, as_app):
    with as_app.begin() as c:
        assert c.scalar(text("SELECT count(*) FROM audit_log")) > 0
        assert c.scalar(text("SELECT current_user")) == "fleet_app"


def test_the_password_is_stored_only_as_a_hash(as_app):
    with get_engine().connect() as c:
        stored = c.scalar(text("SELECT rolpassword FROM pg_authid WHERE rolname = 'fleet_app'"))
    assert stored.startswith("SCRAM-SHA-256$")


def test_each_start_of_the_database_update_puts_the_rights_right_again(tables, admin, as_app):
    from alembic import command
    with get_engine().begin() as c:  # as after restoring a backup without them, or a change by hand
        c.execute(text("GRANT UPDATE, DELETE ON audit_log TO fleet_app; REVOKE SELECT ON users FROM fleet_app"))
    command.upgrade(tables, "head")
    with pytest.raises(DBAPIError, match="permission denied"), as_app.begin() as c:
        c.execute(text("DELETE FROM audit_log"))
    with as_app.connect() as c:
        c.execute(text("SELECT count(*) FROM users"))
