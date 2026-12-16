"""发布的任务增加内容、地图标记和版本号。"""

from alembic import op

revision = "011"
down_revision = "010"


def upgrade():
    op.execute("""
        ALTER TABLE board_tasks
            ADD COLUMN body text NOT NULL DEFAULT '',
            ADD COLUMN mark jsonb,
            ADD COLUMN version integer NOT NULL DEFAULT 1;
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping task details")
