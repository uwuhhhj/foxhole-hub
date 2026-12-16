"""桌面同步客户端的设备令牌。只存 sha256 摘要，撤销后保留记录。"""

from alembic import op

revision = "005"
down_revision = "004"


def upgrade():
    op.execute("""
        CREATE TABLE devices(
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            account_id uuid NOT NULL REFERENCES accounts(id),
            name text NOT NULL CHECK(length(name) BETWEEN 1 AND 60),
            digest text NOT NULL UNIQUE,
            created_at timestamptz NOT NULL DEFAULT now(),
            last_used_at timestamptz,
            revoked_at timestamptz
        );
        CREATE INDEX devices_account ON devices(account_id) WHERE revoked_at IS NULL;
    """)


def downgrade():
    op.execute("DROP TABLE devices")
