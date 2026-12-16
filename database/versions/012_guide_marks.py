"""固定说明可以附地图标记，并增加「其他来源」的说明。"""

from alembic import op

revision = "012"
down_revision = "011"


def upgrade():
    op.execute("""
        ALTER TABLE site_guides
            ADD COLUMN mark jsonb,
            DROP CONSTRAINT site_guides_key_check,
            ADD CONSTRAINT site_guides_key_check CHECK(key IN ('frontline','source'));
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping guide marks")
