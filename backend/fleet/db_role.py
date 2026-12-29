"""The database user of the app. It may read and write the data, but not change the tables or the audit log.

The owner of the database, which runs the migrations, sets it up after every one of them. So it is right also after
a restore, on a new machine and for tables that a later version adds.
"""
from psycopg import sql
from sqlalchemy import Connection

ROLE = "fleet_app"

GRANTS = """
    GRANT USAGE ON SCHEMA public TO fleet_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO fleet_app;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO fleet_app;
"""
# Only where the table exists: after going back to the first migration there is none.
ONLY_ADD = {"audit_log": "UPDATE, DELETE, TRUNCATE", "alembic_version": "INSERT, UPDATE, DELETE"}


def setup(connection: Connection, password: str) -> None:
    """Make the user, or set its password and rights again. The server never sees the password itself."""
    raw = connection.connection.driver_connection
    assert raw is not None  # noqa: S101  (for the type checker)
    hashed = raw.pgconn.encrypt_password(password.encode(), ROLE.encode(), b"scram-sha-256").decode()
    with connection.begin(), raw.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (ROLE,))
        verb = sql.SQL("ALTER" if cursor.fetchone() else "CREATE")
        cursor.execute(sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}").format(
            verb, sql.Identifier(ROLE), sql.Literal(hashed)))
        cursor.execute(GRANTS)
        for table, rights in ONLY_ADD.items():
            cursor.execute("SELECT to_regclass(%s)", (f"public.{table}",))
            row = cursor.fetchone()
            if row and row[0]:
                cursor.execute(sql.SQL("REVOKE {} ON {} FROM {}").format(
                    sql.SQL(rights), sql.Identifier(table), sql.Identifier(ROLE)))
