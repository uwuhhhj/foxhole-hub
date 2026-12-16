"""物品自定义显示名与图标；账号停用。"""

from alembic import op

revision = "006"
down_revision = "005"


def upgrade():
    op.execute("""
        CREATE TABLE item_custom(
            item text PRIMARY KEY,
            original text NOT NULL,
            name text NOT NULL DEFAULT '',
            icon bytea,
            at timestamptz NOT NULL DEFAULT now(),
            actor uuid REFERENCES accounts(id),
            CHECK(icon IS NULL OR octet_length(icon) <= 65536)
        );
        ALTER TABLE accounts ADD COLUMN disabled_at timestamptz;
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping customizations")
