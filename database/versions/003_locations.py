"""地点标签、备注和版本，地图备注与地点操作记录。从旧站原始数据回填。"""

from alembic import op

revision = "003"
down_revision = "002"


def stamp(value):
    # 旧站时间可能是 ISO 字符串或毫秒数，无法识别时留空。
    return f"""CASE jsonb_typeof({value})
        WHEN 'number' THEN to_timestamp(({value})::text::numeric / 1000)
        WHEN 'string' THEN CASE WHEN {value} #>> '{{}}' ~ '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}T'
            THEN ({value} #>> '{{}}')::timestamptz END END"""


def upgrade():
    op.execute(f"""
        ALTER TABLE locations
            ADD COLUMN tier text NOT NULL DEFAULT '临时',
            ADD COLUMN note text NOT NULL DEFAULT '',
            ADD COLUMN note_at timestamptz,
            ADD COLUMN version bigint NOT NULL DEFAULT 1;
        UPDATE locations SET
            tier = CASE legacy->>'tier' WHEN '后方' THEN '后勤' WHEN '中线' THEN '中转'
                ELSE coalesce(nullif(left(btrim(legacy->>'tier'), 20), ''), '临时') END,
            note = left(coalesce(legacy->>'note', ''), 2000),
            note_at = {stamp("legacy->'noteAt'")}
            WHERE legacy IS NOT NULL;
        CREATE TABLE map_notes(
            region text PRIMARY KEY,
            note text NOT NULL,
            version bigint NOT NULL DEFAULT 1,
            at timestamptz NOT NULL DEFAULT now(),
            actor uuid REFERENCES accounts(id)
        );
        INSERT INTO map_notes(region, note, at)
            SELECT n.key, left(n.value->>'text', 2000), coalesce({stamp("n.value->'at'")}, now())
            FROM legacy_imports, jsonb_each(coalesce(original #> '{{data,mapNotes}}', '{{}}')) n
            WHERE jsonb_typeof(n.value) = 'object' AND coalesce(n.value->>'text', '') <> ''
                AND n.value->'deleted' IS DISTINCT FROM 'true'::jsonb
            ON CONFLICT DO NOTHING;
        CREATE TABLE location_events(
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            actor uuid NOT NULL REFERENCES accounts(id),
            location_id text NOT NULL,
            action text NOT NULL,
            at timestamptz NOT NULL DEFAULT now(),
            snapshot jsonb NOT NULL
        );
        CREATE INDEX events_by_time ON events(at DESC);
        CREATE INDEX location_events_by_time ON location_events(at DESC);
    """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping location data")
