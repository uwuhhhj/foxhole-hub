"""设施名改回游戏里的「储备站」，合并被误写成「仓库」后重复建出的地点。

保留最早有记录的地点及其仓库编号和历史；重复仓的库存较新时，按网页粘贴的规则并入后再移除。
"""

from alembic import op
from hub.regions import identity, place
from sqlalchemy import text

revision = "027"
down_revision = "026"


def upgrade():
    bind = op.get_bind()
    bind.execute(text("SELECT pg_advisory_xact_lock(4207003)"))
    groups = {}
    for row in bind.execute(
        text("SELECT id,region,town,structure FROM locations ORDER BY id FOR UPDATE")
    ).all():
        if place(*row[1:])[2] == "储备站":
            groups.setdefault(identity(*row[1:]), []).append(row)
    if any(len(rows) > 1 for rows in groups.values()):
        merge_locations([[r.id for r in rows] for rows in groups.values() if len(rows) > 1])
    for rows in groups.values():
        for lid, region, town, structure in rows:
            if structure != "储备站":
                bind.execute(
                    text("""UPDATE locations SET structure='储备站',version=version+1
                            WHERE id=:lid"""),
                    {"lid": lid},
                )


def merge_locations(groups):
    # 只有存在重复地点的旧库才会用到，新库升级不依赖这些接口代码。
    from hub.imports import merge, normalize_fort_parts
    from hub.inventory import Detail, get, record_totals
    from psycopg.rows import dict_row
    from psycopg.types.json import Jsonb

    db = op.get_bind().connection.driver_connection.cursor(row_factory=dict_row)
    for ids in groups:
        rows = db.execute(
            """SELECT id,location_id,lower(name) AS key,
               (SELECT coalesce(min(e.id),0) FROM events e WHERE e.warehouse_id=w.id) AS first
               FROM warehouses w WHERE location_id=ANY(%s) ORDER BY id FOR UPDATE""",
            (ids,),
        ).fetchall()
        # 旧站导入的仓库可能没有操作记录，按最早处理；没有仓库的地点排最后。
        first = {
            lid: min((r["first"] for r in rows if r["location_id"] == lid), default=float("inf"))
            for lid in ids
        }
        keep = min(ids, key=first.get)
        kept = {r["key"]: r["id"] for r in rows if r["location_id"] == keep}
        for row in rows:
            if row["location_id"] == keep:
                continue
            if row["key"] not in kept:
                db.execute(
                    "UPDATE warehouses SET location_id=%s,version=version+1 WHERE id=%s",
                    (keep, row["id"]),
                )
                kept[row["key"]] = row["id"]
                continue
            old, new = get(db, kept[row["key"]]), get(db, row["id"])
            if {old["status"], new["status"]} != {"active"} or old["access"] != new["access"]:
                raise RuntimeError(f"重复仓库 {old['id']} 与 {new['id']} 状态或类型不同，请先处理")
            if new["note"] and new["note"] != old["note"]:
                raise RuntimeError(f"重复仓库 {new['id']} 有单独的备注，请先处理")
            db.execute("DELETE FROM warehouses WHERE id=%s", (new["id"],))
            if new["observed_at"] <= old["observed_at"]:
                continue
            pasted = [s["rows"] for s in new["sections"]]
            normalize_fort_parts(pasted)
            sections = merge(pasted, old["sections"], old["access"])["sections"]
            db.execute(
                "UPDATE warehouses SET sections=%s,observed_at=%s,version=version+1 WHERE id=%s",
                (Jsonb(sections), new["observed_at"], old["id"]),
            )
            saved = get(db, old["id"]) | {"structure": "储备站"}
            # 登记人和时间取自重复仓的原始记录，这次库存确实由其提交。
            db.execute(
                """INSERT INTO events(actor,warehouse_id,action,version,at,snapshot)
                   SELECT actor,%s,'snapshot',%s,at,%s FROM events
                   WHERE warehouse_id=%s AND action IN ('create','snapshot','resync')
                   ORDER BY version DESC LIMIT 1""",
                (
                    saved["id"],
                    saved["version"],
                    Jsonb(Detail.model_validate(saved).model_dump(mode="json")),
                    new["id"],
                ),
            )
        db.execute("DELETE FROM locations WHERE id=ANY(%s) AND id<>%s", (ids, keep))
    record_totals(db)
    db.close()


def downgrade():
    # 旧版服务器同样接受「储备站」，合并前的记录可从备份或操作记录查到。
    pass
