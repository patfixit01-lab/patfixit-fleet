"""Actions on servers, API tokens and a fresh one-time code for risky actions"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0003"
down_revision = "0002"

time = pg.TIMESTAMP(timezone=True)


def upgrade() -> None:
    op.add_column("hosts", sa.Column("control", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("sessions", sa.Column("code_at", time))
    op.create_table(
        "operations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("host_id", sa.Integer, sa.ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("host_name", sa.String(64), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("target", sa.String(128), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", time, nullable=False, index=True),
        sa.Column("finished_at", time),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("note", sa.String(300), nullable=False),
        sa.Column("exit_code", sa.Integer),
        sa.Column("output", sa.Text, nullable=False),
        sa.Column("offset", sa.BigInteger, nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'unknown')",
                           name="operations_status"),
    )
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", time, nullable=False),
        sa.Column("expires_at", time, nullable=False),
        sa.Column("used_at", time),
        sa.CheckConstraint("scope IN ('read', 'control')", name="api_tokens_scope"),
    )


def downgrade() -> None:
    op.drop_table("api_tokens")
    op.drop_table("operations")
    op.drop_column("sessions", "code_at")
    op.drop_column("hosts", "control")
