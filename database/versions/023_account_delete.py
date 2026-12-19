"""删除已停用的账号：只做标记，账号仍被操作记录、任务等引用。删除的账号必须先停用。"""

from alembic import op

revision = "023"
down_revision = "022"


def upgrade():
    op.execute("""
        ALTER TABLE accounts ADD COLUMN deleted_at timestamptz,
            ADD CONSTRAINT accounts_deleted_disabled
                CHECK(deleted_at IS NULL OR disabled_at IS NOT NULL);
    """)


def downgrade():
    op.execute("ALTER TABLE accounts DROP COLUMN deleted_at")
