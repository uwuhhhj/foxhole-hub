"""后勤看板：需求模板、管理员任务与领取记录。"""

from alembic import op

revision = "007"
down_revision = "006"


def upgrade():
    op.execute("""
        CREATE TABLE demand_layers(
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL,
            items jsonb NOT NULL DEFAULT '[]',
            base boolean NOT NULL DEFAULT false,
            enabled boolean NOT NULL DEFAULT false,
            version integer NOT NULL DEFAULT 1,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            updated_by uuid REFERENCES accounts(id),
            deleted boolean NOT NULL DEFAULT false,
            CHECK(NOT base OR (enabled AND NOT deleted))
        );
        CREATE UNIQUE INDEX demand_base ON demand_layers(base) WHERE base;
        INSERT INTO demand_layers(name,base,enabled) VALUES('基础',true,true);
        CREATE TABLE board_tasks(
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            text text NOT NULL,
            level smallint NOT NULL CHECK(level BETWEEN 1 AND 3),
            author uuid NOT NULL REFERENCES accounts(id),
            at timestamptz NOT NULL DEFAULT now(),
            deleted boolean NOT NULL DEFAULT false
        );
        CREATE TABLE task_claims(
            key text NOT NULL,
            account_id uuid NOT NULL REFERENCES accounts(id),
            at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(key,account_id)
        );
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping demand plans")
