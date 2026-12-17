"""Retain event identifiers independently of warehouse lifetime."""

from alembic import op

revision = "015"
down_revision = "014"


def upgrade():
    op.execute("ALTER TABLE events DROP CONSTRAINT events_warehouse_id_fkey")
    op.execute("DELETE FROM warehouses WHERE status='deleted'")


def downgrade():
    # Deleted warehouses cannot be reconstructed from the audit trail.
    op.execute("""ALTER TABLE events ADD CONSTRAINT events_warehouse_id_fkey
                 FOREIGN KEY (warehouse_id) REFERENCES warehouses(id) NOT VALID""")
