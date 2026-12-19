"""群聊机器人的只读令牌。只存 sha256 摘要，撤销后保留记录，不关联账号权限。"""

from alembic import op

revision = "019"
down_revision = "018"


def upgrade():
    op.execute("""
        CREATE TABLE bot_tokens(
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL CHECK(length(name) BETWEEN 1 AND 60),
            digest text NOT NULL UNIQUE,
            created_by uuid NOT NULL REFERENCES accounts(id),
            created_at timestamptz NOT NULL DEFAULT now(),
            last_used_at timestamptz,
            revoked_at timestamptz
        );
    """)


def downgrade():
    op.execute("DROP TABLE bot_tokens")
