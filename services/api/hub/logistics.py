"""物资优先级、核对模板与库存趋势。物品键与 packages/game-data 的 normItemName 一致。"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field

from .auth import User, admin, mask_qq
from .db import connect
from .inventory import Input, Text

router = APIRouter(prefix="/inventory", tags=["logistics"])


class Priority(BaseModel):
    item: str
    level: int
    at: AwareDatetime
    username: str | None


class PriorityChange(Input):
    level: int = Field(ge=0, le=3)


PRIORITIES = """SELECT item,level,at,username FROM item_priorities
 LEFT JOIN accounts ON accounts.id=actor"""


@router.get("/priorities", response_model=list[Priority])
def priorities(user: User):
    with connect() as db:
        return db.execute(PRIORITIES + " ORDER BY level,item").fetchall()


class PriorityEdit(PriorityChange):
    item: Text


def write_priorities(db, edits: list[PriorityEdit], actor):
    keys = db.execute(
        "SELECT item_key(name) AS k FROM unnest(%s::text[]) AS names(name)",
        ([e.item for e in edits],),
    ).fetchall()
    changes = {row["k"]: e.level for row, e in zip(keys, edits, strict=True)}
    if "" in changes or len(changes) != len(edits):
        raise HTTPException(422, "invalid_item")
    remove = [k for k, level in changes.items() if not level]
    if remove:
        db.execute("DELETE FROM item_priorities WHERE item=ANY(%s)", (remove,))
    updates = [(k, level, actor) for k, level in changes.items() if level]
    if updates:
        with db.cursor() as cur:
            cur.executemany(
                """INSERT INTO item_priorities(item,level,actor) VALUES(%s,%s,%s)
                   ON CONFLICT(item) DO UPDATE SET level=excluded.level,actor=excluded.actor,at=now()""",
                updates,
            )
    return list(changes)


@router.put("/priorities/{item:path}", response_model=Priority | None)
def set_priority(item: str, body: PriorityChange, user: User):
    """level 为 0 时取消优先级。物品名可含斜杠和箱装后缀，按统一键保存。"""
    admin(user)
    if not 1 <= len(item.strip()) <= 180:
        raise HTTPException(422, "invalid_item")
    with connect() as db:
        edit = PriorityEdit(item=item, level=body.level)
        # 旧客户端仍逐项写入。让已打开的基础模板能检测到这些变更。
        db.execute(
            """UPDATE demand_layers SET version=version+1,updated_at=now(),updated_by=%s
               WHERE base AND NOT deleted""",
            (user["id"],),
        )
        [key] = write_priorities(db, [edit], user["id"])
        if not body.level:
            return None
        return db.execute(PRIORITIES + " WHERE item=%s", (key,)).fetchone()


class Need(Input):
    name: Text
    qty: int = Field(default=0, ge=0, le=2147483647)


class TemplateInput(Input):
    name: Text
    items: list[Need] = Field(min_length=1, max_length=300)
    note: str = Field(default="", max_length=2000)
    all_warehouses: bool = True
    warehouse_ids: list[str] = Field(default=[], max_length=500)


class TemplateChange(TemplateInput):
    version: int = Field(ge=1)


class Template(BaseModel):
    id: str
    name: str
    items: list[Need]
    note: str
    all_warehouses: bool
    warehouse_ids: list[str]
    version: int
    updated_at: AwareDatetime
    username: str | None


TEMPLATES = """SELECT t.id::text,t.name,t.items,t.note,t.all_warehouses,t.warehouse_ids,t.version,
 t.updated_at,a.username FROM check_templates t LEFT JOIN accounts a ON a.id=t.updated_by
 WHERE NOT t.deleted"""


def template(db, tid, lock=False):
    try:
        UUID(tid)
    except ValueError:
        raise HTTPException(404, "template_missing") from None
    row = db.execute(
        "SELECT version FROM check_templates WHERE id=%s::uuid AND NOT deleted"
        + (" FOR UPDATE" if lock else ""),
        (tid,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "template_missing")
    return row


@router.get("/templates", response_model=list[Template])
def templates(user: User):
    with connect() as db:
        return db.execute(TEMPLATES + " ORDER BY t.name").fetchall()


@router.post("/templates", response_model=Template, status_code=201)
def create_template(body: TemplateInput, user: User):
    admin(user)
    data = body.model_dump()
    with connect() as db:
        tid = db.execute(
            """INSERT INTO check_templates(name,items,note,all_warehouses,warehouse_ids,
               created_by,updated_by) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id::text""",
            (
                body.name,
                Jsonb(data["items"]),
                body.note,
                body.all_warehouses,
                Jsonb(body.warehouse_ids),
                user["id"],
                user["id"],
            ),
        ).fetchone()["id"]
        return db.execute(TEMPLATES + " AND t.id=%s::uuid", (tid,)).fetchone()


@router.put("/templates/{tid}", response_model=Template)
def update_template(tid: str, body: TemplateChange, user: User):
    admin(user)
    data = body.model_dump()
    with connect() as db:
        if template(db, tid, True)["version"] != body.version:
            raise HTTPException(409, "version_conflict")
        db.execute(
            """UPDATE check_templates SET name=%s,items=%s,note=%s,all_warehouses=%s,
               warehouse_ids=%s,updated_by=%s,updated_at=now(),version=version+1 WHERE id=%s::uuid""",
            (
                body.name,
                Jsonb(data["items"]),
                body.note,
                body.all_warehouses,
                Jsonb(body.warehouse_ids),
                user["id"],
                tid,
            ),
        )
        return db.execute(TEMPLATES + " AND t.id=%s::uuid", (tid,)).fetchone()


@router.delete("/templates/{tid}", status_code=204)
def delete_template(tid: str, version: int, user: User):
    admin(user)
    with connect() as db:
        if template(db, tid, True)["version"] != version:
            raise HTTPException(409, "version_conflict")
        db.execute(
            """UPDATE check_templates SET deleted=true,updated_by=%s,updated_at=now(),
               version=version+1 WHERE id=%s::uuid""",
            (user["id"], tid),
        )


class Trend(BaseModel):
    item: str
    points: list[tuple[datetime, int]]
    legacy: list[tuple[int, int]]


@router.get("/trends", response_model=Trend)
def trend(user: User, item: Annotated[str, Query(min_length=1, max_length=180)], days: int = 30):
    """新版全团总量曲线；legacy 为旧站同一物品的历史点（毫秒时间戳、数量），两者口径不同，分开展示。"""
    days = min(max(days, 1), 3650)
    with connect() as db:
        key = db.execute("SELECT item_key(%s) AS k", (item,)).fetchone()["k"]
        points = db.execute(
            """SELECT at,qty FROM stock_history WHERE item=%s
               AND at>=now()-make_interval(days=>%s) ORDER BY at""",
            (key, days),
        ).fetchall()
        before = db.execute(
            """SELECT at,qty FROM stock_history WHERE item=%s
               AND at<now()-make_interval(days=>%s) ORDER BY at DESC LIMIT 1""",
            (key, days),
        ).fetchone()
        series = db.execute("SELECT series->%s->'p' AS p FROM legacy_history", (key,)).fetchone()
    legacy = [(int(p[0]), int(p[1])) for p in ((series or {}).get("p") or []) if len(p) >= 2]
    rows = ([before] if before else []) + points
    return {"item": key, "points": [(r["at"], r["qty"]) for r in rows], "legacy": legacy}


@router.get("/export")
def export(user: User) -> dict:
    """业务导出。管理员只导出普通成员账号，超级管理员可导出全部账号。不含凭据与会话。"""
    admin(user)
    queries = {
        "locations": "SELECT id,region,town,structure,tier,note,note_at,version,x,y FROM locations",
        "warehouses": """SELECT id,location_id,name,access,note,status,version,observed_at,sections
                         FROM warehouses""",
        "map_notes": "SELECT region,note,version,at FROM map_notes",
        "priorities": "SELECT item,level,at FROM item_priorities",
        "templates": """SELECT id::text,name,items,note,all_warehouses,warehouse_ids,version,updated_at
                        FROM check_templates WHERE NOT deleted""",
        "demand": """SELECT id::text,name,items,base,enabled,version,updated_at,
                     expires_at,after_day,before_day,sort_index
                     FROM demand_layers WHERE NOT deleted""",
        "tasks": """SELECT t.id,t.text,t.body,t.level,t.marks,t.at,
            a.game_name AS author FROM board_tasks t
                    JOIN accounts a ON a.id=t.author WHERE NOT t.deleted""",
        "notice": "SELECT text,version,at FROM site_notice",
        "guides": "SELECT key,text,marks,version,at FROM site_guides",
        "feedback": """SELECT f.id,f.kind,f.text,f.status,f.at,a.game_name AS author FROM feedback f
                       JOIN accounts a ON a.id=f.author WHERE NOT f.deleted""",
        "members": "SELECT id,name FROM members",
        "accounts": """SELECT username,game_name,role,member_id,qq,created_at,last_login
                       FROM accounts WHERE deleted_at IS NULL""",
    }
    with connect() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        if user["role"] != "super_admin":
            queries["accounts"] += " AND role IN ('guest','member')"
        data = {key: db.execute(sql + " ORDER BY 1").fetchall() for key, sql in queries.items()}
        if user["role"] != "super_admin":
            data["accounts"] = [{**a, "qq": mask_qq(a["qq"])} for a in data["accounts"]]
        data["exported_at"] = db.execute("SELECT now() AS t").fetchone()["t"]
    return data
