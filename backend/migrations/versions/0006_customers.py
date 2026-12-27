"""Customers of their own, and which user sees which"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(60), nullable=False, unique=True),
    )
    op.create_table(
        "memberships",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True),
    )
    # Accounts from before keep what they could see. New ones start with nothing.
    op.add_column("users", sa.Column("all_customers", sa.Boolean, nullable=False, server_default=sa.true()))
    op.alter_column("users", "all_customers", server_default=sa.false())
    op.add_column("hosts", sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id")))
    op.create_index("ix_hosts_customer_id", "hosts", ["customer_id"])
    op.execute("INSERT INTO customers (name) SELECT DISTINCT customer FROM hosts WHERE customer <> '' ORDER BY 1")
    op.execute("UPDATE hosts SET customer_id = c.id FROM customers c WHERE c.name = hosts.customer")
    op.drop_column("hosts", "customer")


def downgrade() -> None:
    """The names stay. Who may see which customer is lost: the older version shows everything to everyone."""
    op.add_column("hosts", sa.Column("customer", sa.String(60), nullable=False, server_default=""))
    op.execute("UPDATE hosts SET customer = c.name FROM customers c WHERE c.id = hosts.customer_id")
    op.drop_index("ix_hosts_customer_id", "hosts")
    op.drop_column("hosts", "customer_id")
    op.drop_column("users", "all_customers")
    op.drop_table("memberships")
    op.drop_table("customers")
