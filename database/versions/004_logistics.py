"""物资优先级、核对模板、库存趋势、公告、反馈与在线状态。从旧站原件回填优先级和公告。"""

from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    op.execute(r"""
        -- 与 packages/game-data/normalize.js 的 normItemName 一致：去掉一个箱装后缀、修剪、小写、折叠弯引号。
        CREATE FUNCTION item_key(name text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
            SELECT translate(lower(btrim(regexp_replace(name, '[（(](箱装|crate)[）)]\s*$', '', 'i'))),
                '“”‘’', '""''''')
        $$;
        CREATE TABLE item_priorities(
            item text PRIMARY KEY,
            level smallint NOT NULL CHECK(level BETWEEN 1 AND 3),
            at timestamptz NOT NULL DEFAULT now(),
            actor uuid REFERENCES accounts(id)
        );
        INSERT INTO item_priorities(item, level, at)
            SELECT p.key, (p.value->>'lv')::smallint,
                CASE WHEN p.value->>'at' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T'
                    THEN (p.value->>'at')::timestamptz ELSE now() END
            FROM legacy_imports, jsonb_each(coalesce(original #> '{data,prio}', '{}')) p
            WHERE p.value->>'lv' IN ('1', '2', '3')
            ON CONFLICT DO NOTHING;
        CREATE TABLE check_templates(
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            name text NOT NULL,
            items jsonb NOT NULL CHECK(jsonb_typeof(items) = 'array'),
            note text NOT NULL DEFAULT '',
            all_warehouses boolean NOT NULL DEFAULT true,
            warehouse_ids jsonb NOT NULL DEFAULT '[]' CHECK(jsonb_typeof(warehouse_ids) = 'array'),
            version bigint NOT NULL DEFAULT 1,
            deleted boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            created_by uuid REFERENCES accounts(id),
            updated_at timestamptz NOT NULL DEFAULT now(),
            updated_by uuid REFERENCES accounts(id)
        );
        CREATE TABLE stock_history(
            item text NOT NULL,
            at timestamptz NOT NULL,
            qty bigint NOT NULL,
            PRIMARY KEY(item, at)
        );
        INSERT INTO stock_history(item, at, qty)
            SELECT item_key(r->>'name'), now(), sum((r->>'qty')::bigint)
            FROM warehouses w, jsonb_array_elements(w.sections) s, jsonb_array_elements(s->'rows') r
            WHERE w.status IN ('active', 'paused')
            GROUP BY 1 HAVING sum((r->>'qty')::bigint) > 0;
        CREATE TABLE site_notice(
            id smallint PRIMARY KEY DEFAULT 1 CHECK(id = 1),
            text text NOT NULL,
            version bigint NOT NULL DEFAULT 1,
            at timestamptz NOT NULL DEFAULT now(),
            actor uuid REFERENCES accounts(id),
            legacy_by text
        );
        INSERT INTO site_notice(text, at, legacy_by)
            SELECT left(original #>> '{data,notice,text}', 4000),
                CASE WHEN original #>> '{data,notice,at}' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T'
                    THEN (original #>> '{data,notice,at}')::timestamptz ELSE now() END,
                original #>> '{data,notice,by}'
            FROM legacy_imports
            WHERE coalesce(original #>> '{data,notice,text}', '') <> ''
            LIMIT 1;
        CREATE TABLE feedback(
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            kind text NOT NULL CHECK(kind IN ('bug', 'idea', 'other')),
            text text NOT NULL,
            contact text NOT NULL DEFAULT '',
            author uuid NOT NULL REFERENCES accounts(id),
            status text NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'done')),
            deleted boolean NOT NULL DEFAULT false,
            at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE presence(
            account_id uuid PRIMARY KEY REFERENCES accounts(id),
            since timestamptz NOT NULL,
            seen timestamptz NOT NULL
        );
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping logistics data")
