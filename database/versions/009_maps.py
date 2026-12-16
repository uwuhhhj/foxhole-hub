"""地点在地区图上的坐标，以及官方接口建筑数据的缓存。"""

from alembic import op

revision = "009"
down_revision = "008"


def upgrade():
    op.execute("""
        ALTER TABLE locations
            ADD COLUMN x double precision CHECK(x BETWEEN 0 AND 1),
            ADD COLUMN y double precision CHECK(y BETWEEN 0 AND 1);
        CREATE TABLE map_structures(
            hex text PRIMARY KEY,
            items jsonb NOT NULL,
            at timestamptz NOT NULL DEFAULT now()
        );
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping map data")
