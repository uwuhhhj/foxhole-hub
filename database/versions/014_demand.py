"""需求模板生效规则与排序。"""

from alembic import op

revision = "014"
down_revision = "013"


def upgrade():
    op.execute("""
        ALTER TABLE demand_layers
            ADD COLUMN expires_at timestamptz,
            ADD COLUMN after_day integer CHECK(after_day >= 0),
            ADD COLUMN before_day integer CHECK(before_day >= 2),
            ADD COLUMN sort_index integer NOT NULL DEFAULT 0,
            ADD CHECK (after_day < before_day - 1),
            ADD CHECK (expires_at IS NULL OR (after_day IS NULL AND before_day IS NULL)),
            ADD CHECK (NOT base OR (expires_at IS NULL AND after_day IS NULL AND before_day IS NULL));
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping demand rules")
