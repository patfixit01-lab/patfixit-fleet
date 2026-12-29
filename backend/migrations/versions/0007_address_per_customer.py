"""The address of a server is unique for each customer, no longer for all of them"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.drop_constraint("hosts_address_key", "hosts")
    # "No customer" counts as one: without customers nothing changes.
    op.create_unique_constraint("uq_host_place", "hosts", ["customer_id", "address"],
                                postgresql_nulls_not_distinct=True)
    op.drop_constraint("uq_integration_place", "integrations")
    op.create_unique_constraint("uq_integration_place", "integrations", ["host_id", "address", "port"],
                                postgresql_nulls_not_distinct=True)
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
    op.drop_constraint("uq_integration_place", "integrations")
    op.create_unique_constraint("uq_integration_place", "integrations", ["address", "port"])
    op.drop_constraint("uq_host_place", "hosts")
    op.create_unique_constraint("hosts_address_key", "hosts", ["address"])
