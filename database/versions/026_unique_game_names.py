"""游戏名在未删除的账号间唯一，忽略大小写和首尾空格。已有重名时升级会停止，须先由管理员处理。"""

from alembic import op

revision = "026"
down_revision = "025"


def upgrade():
    op.execute("""
        CREATE UNIQUE INDEX accounts_game_name_live ON accounts(lower(btrim(game_name)))
        WHERE deleted_at IS NULL;
    """)


def downgrade():
    op.execute("DROP INDEX accounts_game_name_live;")
