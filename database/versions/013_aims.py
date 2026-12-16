"""炮击诸元：每人一条距离和方位角，其他成员可以关注。"""

from alembic import op

revision = "013"
down_revision = "012"


def upgrade():
    op.execute("""
        CREATE TABLE aims(
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            account_id uuid NOT NULL UNIQUE REFERENCES accounts(id),
            distance numeric(5,1) NOT NULL CHECK(distance BETWEEN 0 AND 5000),
            azimuth numeric(4,1) NOT NULL CHECK(azimuth >= 0 AND azimuth < 360),
            note text NOT NULL DEFAULT '',
            active boolean NOT NULL DEFAULT true,
            version bigint NOT NULL DEFAULT 1,
            at timestamptz NOT NULL DEFAULT now()
        );
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping aims")
