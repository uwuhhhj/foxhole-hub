"""Expose only the original stock of migrated warehouses for first-write deltas."""

from alembic import op

revision = "016"
down_revision = "015"


def upgrade():
    op.execute("""
        CREATE TABLE legacy_stock_baselines (
            warehouse_id text PRIMARY KEY REFERENCES warehouses(id) ON DELETE CASCADE,
            sections jsonb NOT NULL CHECK(jsonb_typeof(sections)='array')
        );
        INSERT INTO legacy_stock_baselines(warehouse_id,sections)
        SELECT w.id,p->'sections'
        FROM legacy_imports i
        CROSS JOIN LATERAL jsonb_array_elements(i.original #> '{data,locations}') l
        CROSS JOIN LATERAL jsonb_array_elements(l->'piles') p
        JOIN warehouses w ON w.id=p->>'id' AND w.legacy IS NOT NULL
        WHERE p->'sections' IS NOT NULL AND p->>'status' IS DISTINCT FROM 'deleted'
          AND p->'deleted' IS DISTINCT FROM 'true'::jsonb;

        WITH current_stock AS (
            SELECT item_key(r->>'name') AS item,sum((r->>'qty')::bigint) AS qty
            FROM warehouses w,jsonb_array_elements(w.sections) s,jsonb_array_elements(s->'rows') r
            WHERE w.status IN ('active','paused') GROUP BY 1)
        INSERT INTO stock_history(item,at,qty)
        SELECT item,statement_timestamp(),qty FROM current_stock c WHERE qty>0
        AND NOT EXISTS (SELECT FROM stock_history h WHERE h.item=c.item);
    """)


def downgrade():
    op.execute("DROP TABLE legacy_stock_baselines")
