"""领取的完成状态。items 为相关物品的 item_key，用来在库存变化后清掉完成标记。"""

from alembic import op

revision = "010"
down_revision = "009"


def upgrade():
    op.execute("""
        ALTER TABLE task_claims
            ADD COLUMN done_at timestamptz,
            ADD COLUMN items text[] NOT NULL DEFAULT '{}';
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping claim data")
