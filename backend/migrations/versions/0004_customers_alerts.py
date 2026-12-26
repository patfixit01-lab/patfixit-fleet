"""Customers, actions on several servers, and alerts"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0004"
down_revision = "0003"

time = pg.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.add_column("hosts", sa.Column("customer", sa.String(60), nullable=False, server_default=""))
    op.add_column("operations", sa.Column("batch", sa.String(32), nullable=False, server_default=""))
    op.add_column("operations", sa.Column("place", sa.Integer, nullable=False, server_default="0"))
    op.create_index("ix_operations_batch", "operations", ["batch"])
    op.create_table(
        "alerts",
        sa.Column("host_id", sa.Integer, sa.ForeignKey("hosts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("key", sa.String(240), primary_key=True),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("text", sa.String(400), nullable=False),
        sa.Column("since", time, nullable=False),
        sa.Column("sent_at", time),
    )


def downgrade() -> None:
    op.drop_table("alerts")
    op.drop_index("ix_operations_batch", "operations")
    op.drop_column("operations", "place")
    op.drop_column("operations", "batch")
    op.drop_column("hosts", "customer")
