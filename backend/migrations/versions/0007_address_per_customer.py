"""The address of a server is unique for each customer, no longer for all of them"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.drop_constraint("hosts_address_key", "hosts")
    op.create_unique_constraint("uq_host_place", "hosts", ["customer_id", "address"])
    # "No customer" counts as one, and so does a device without a server. A second index says it, because
    # NULLS NOT DISTINCT needs PostgreSQL 15.
    op.create_index("uq_host_place_loose", "hosts", ["address"], unique=True,
                    postgresql_where=sa.text("customer_id IS NULL"))
    op.drop_constraint("uq_integration_place", "integrations")
    op.create_unique_constraint("uq_integration_place", "integrations", ["host_id", "address", "port"])
    op.create_index("uq_integration_place_device", "integrations", ["address", "port"], unique=True,
                    postgresql_where=sa.text("host_id IS NULL"))
    op.add_column("join_codes", sa.Column("customer_id", sa.Integer,
                                          sa.ForeignKey("customers.id", ondelete="CASCADE")))


def downgrade() -> None:
    """The older version knows each address once. Rather than lose a server, this stops."""
    twice = op.get_bind().execute(sa.text(
        "SELECT address FROM hosts GROUP BY address HAVING count(*) > 1 UNION "
        "SELECT address FROM integrations GROUP BY address, port HAVING count(*) > 1")).scalars().all()
    if twice:
        raise RuntimeError(f"Two customers have the same address ({', '.join(twice)}). Remove one in Fleet first.")
    op.drop_column("join_codes", "customer_id")
    op.drop_index("uq_integration_place_device", "integrations")
    op.drop_index("uq_host_place_loose", "hosts")
    op.drop_constraint("uq_integration_place", "integrations")
    op.create_unique_constraint("uq_integration_place", "integrations", ["address", "port"])
    op.drop_constraint("uq_host_place", "hosts")
    op.create_unique_constraint("hosts_address_key", "hosts", ["address"])
