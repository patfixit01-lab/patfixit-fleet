"""Servers, join codes and 24 hours of metrics"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002"
down_revision = "0001"

time = pg.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "join_codes",
        sa.Column("code_hash", sa.String(64), primary_key=True),
        sa.Column("created_by", sa.String(32), nullable=False),
        sa.Column("expires_at", time, nullable=False),
    )
    op.create_table(
        "hosts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("address", sa.String(45), nullable=False, unique=True),
        sa.Column("port", sa.Integer, nullable=False),
        sa.Column("host_key", sa.Text, nullable=False),
        sa.Column("private_key", sa.LargeBinary, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", time, nullable=False),
        sa.Column("seen_at", time),
        sa.Column("error", sa.String(300), nullable=False),
        sa.Column("system", pg.JSONB),
        sa.Column("containers", pg.JSONB),
        sa.Column("containers_at", time),
        sa.CheckConstraint("status IN ('waiting', 'active', 'blocked')", name="hosts_status"),
    )
    op.create_table(
        "host_metrics",
        sa.Column("host_id", sa.Integer, sa.ForeignKey("hosts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("at", time, primary_key=True),
        sa.Column("cpu", sa.Float),
        sa.Column("memory", sa.Float),
        sa.Column("disk", sa.Float),
        sa.Column("temperature", sa.Float),
    )


def downgrade() -> None:
    for table in ("host_metrics", "hosts", "join_codes"):
        op.drop_table(table)
