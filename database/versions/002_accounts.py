"""账户变更记录与旧历史的只读视图。"""

from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.execute("""
        CREATE TABLE account_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            actor uuid NOT NULL REFERENCES accounts(id),
            target uuid NOT NULL REFERENCES accounts(id),
            action text NOT NULL,
            at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX sessions_by_account ON sessions(account_id);
        CREATE INDEX sessions_by_expiry ON sessions(expires);
        CREATE VIEW legacy_history AS
            SELECT original #> '{data,hist}' AS series, original #> '{data,log}' AS logs
            FROM legacy_imports;
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping account history")
