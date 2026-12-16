"""固定位置的说明文字，目前只有前线厂。"""

from alembic import op

revision = "008"
down_revision = "007"


def upgrade():
    op.execute("""
        CREATE TABLE site_guides(
            key text PRIMARY KEY CHECK(key IN ('frontline')),
            text text NOT NULL,
            version bigint NOT NULL DEFAULT 1,
            at timestamptz NOT NULL DEFAULT now(),
            actor uuid NOT NULL REFERENCES accounts(id)
        );
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping guides")
