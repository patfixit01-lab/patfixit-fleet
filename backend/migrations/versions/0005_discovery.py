"""Discovery: what exists, what changed, and what an admin approved to be checked"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0005"
down_revision = "0004"

time = pg.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.create_table(
        "inventory",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("host_id", sa.Integer, sa.ForeignKey("hosts.id", ondelete="CASCADE")),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("data", pg.JSONB, nullable=False),
        sa.Column("first_seen", time, nullable=False),
        sa.Column("last_seen", time, nullable=False),
        sa.Column("gone_at", time),
        sa.Column("ignored", sa.Boolean, nullable=False),
    )
    op.create_index("uq_inventory", "inventory", ["host_id", "kind", "name"], unique=True)
    op.create_index(
        "uq_inventory_devices", "inventory", ["kind", "name"], unique=True, postgresql_where=sa.text("host_id IS NULL")
    )
    op.create_table(
        "discovery_events",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("at", time, nullable=False),
        sa.Column("host_id", sa.Integer, sa.ForeignKey("hosts.id", ondelete="SET NULL")),
        sa.Column("host_name", sa.String(64), nullable=False),
        sa.Column("change", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("detail", sa.String(300), nullable=False),
        sa.Column("reviewed_by", sa.String(64), nullable=False),
    )
    op.create_index("ix_discovery_events_at", "discovery_events", ["at"])
    op.create_table(
        "integrations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "item_id", sa.Integer, sa.ForeignKey("inventory.id", ondelete="CASCADE"), nullable=False, unique=True
        ),
        sa.Column("host_id", sa.Integer, sa.ForeignKey("hosts.id", ondelete="CASCADE")),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("address", sa.String(45), nullable=False),
        sa.Column("port", sa.Integer, nullable=False),
        sa.Column("way", sa.String(8), nullable=False),
        sa.Column("path", sa.String(100), nullable=False),
        sa.Column("approved_by", sa.String(64), nullable=False),
        sa.Column("approved_at", time, nullable=False),
        sa.Column("health", sa.String(8), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
        sa.Column("checked_at", time),
        sa.Column("failures", sa.Integer, nullable=False),
        sa.UniqueConstraint("address", "port", name="uq_integration_place"),
    )
    op.create_index("ix_integrations_host_id", "integrations", ["host_id"])


def downgrade() -> None:
    op.drop_table("integrations")
    op.drop_table("discovery_events")
    op.drop_table("inventory")
