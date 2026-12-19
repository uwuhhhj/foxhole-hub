"""删除的账号释放用户名：用户名只在未删除的账号间唯一，旧记录仍保留原用户名供操作记录显示。"""

from alembic import op

revision = "024"
down_revision = "023"


def upgrade():
    op.execute("""
        ALTER TABLE accounts DROP CONSTRAINT accounts_username_key;
        CREATE UNIQUE INDEX accounts_username_live ON accounts(username) WHERE deleted_at IS NULL;
    """)


def downgrade():
    op.execute("""
        DROP INDEX accounts_username_live;
        ALTER TABLE accounts ADD CONSTRAINT accounts_username_key UNIQUE(username);
    """)
