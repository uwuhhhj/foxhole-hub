"""地点标签只留四种：前线、中转、后勤、其他。旧站带来的「临时」和自定义标签本来就按其他统计，统一改名为「其他」。"""

from alembic import op

revision = "025"
down_revision = "024"


def upgrade():
    op.execute("""
        UPDATE locations SET tier='其他', version=version+1 WHERE tier NOT IN ('前线','中转','后勤','其他');
        ALTER TABLE locations ALTER COLUMN tier SET DEFAULT '其他';
        ALTER TABLE locations ADD CONSTRAINT locations_tier_check CHECK (tier IN ('前线','中转','后勤','其他'));
    """)


def downgrade():
    op.execute("""
        ALTER TABLE locations DROP CONSTRAINT locations_tier_check;
        ALTER TABLE locations ALTER COLUMN tier SET DEFAULT '临时';
    """)
