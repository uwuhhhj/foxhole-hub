"""后勤看板：可叠加的需求模板、管理员发布的任务、60 分钟有效的领取和临时的完成标记。"""

import json
import logging
import os
import time
import urllib.request
from http.client import HTTPException as HTTPError
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field, model_validator

from .auth import User, admin
from .db import connect
from .inventory import Input, Position
from .logistics import PriorityEdit, write_priorities
from .maps import WAR_API

router = APIRouter(tags=["board"])
CLAIM_MINUTES = 60
# 单人同时有效的领取上限，防止误操作或脚本写满清单。
CLAIM_LIMIT = 100


class Demand(Input):
    """item 为游戏数据的物品 id，数据包未收录的物品用原名。叠加模板只写增加的量。"""

    item: str = Field(min_length=1, max_length=180)
    need: int = Field(ge=0, le=1_000_000)
    front: int = Field(default=0, ge=0, le=1_000_000)
    prio: int = Field(default=0, ge=0, le=3)

    @model_validator(mode="after")
    def front_within_need(self):
        if self.front > self.need:
            raise ValueError("front exceeds need")
        return self


class Schedule(Input):
    kind: Literal["temporary", "permanent", "war"] = "temporary"
    after_day: int | None = Field(None, ge=0, le=100000)
    before_day: int | None = Field(None, ge=2, le=100001)

    @model_validator(mode="after")
    def bounds(self):
        has_bounds = self.after_day is not None or self.before_day is not None
        if (self.kind == "war") != has_bounds:
            raise ValueError("only war templates require day bounds")
        if self.before_day and self.before_day <= (self.after_day or 0) + 1:
            raise ValueError("empty day range")
        return self


class LayerInput(Input):
    name: str = Field(min_length=1, max_length=20)
    items: list[Demand] = Field(default=[], max_length=1000)
    enabled: bool = False
    schedule: Schedule | None = None
    expires_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def tidy(self):
        if self.expires_at is not None:
            if not self.schedule or self.schedule.kind != "temporary":
                raise ValueError("expiry requires temporary schedule")
            if self.expires_at.timestamp() <= time.time():
                raise ValueError("expiry must be in the future")
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("blank name")
        if len({i.item for i in self.items}) != len(self.items):
            raise ValueError("duplicate item")
        return self


class LayerChange(LayerInput):
    version: int = Field(ge=1)
    priority_changes: list[PriorityEdit] = Field(
        default_factory=list,
        max_length=1000,
        description="仅基础模板。按物品名增量修改，0 取消，与需求同事务保存。",
    )


class Layer(BaseModel):
    id: str
    name: str
    items: list[Demand]
    schedule: Schedule | None
    expires_at: AwareDatetime | None
    expired: bool
    war_day: int | None
    base: bool
    enabled: bool
    version: int
    updated_at: AwareDatetime
    username: str | None


LAYERS = """SELECT d.id::text,d.name,d.items,d.base,d.enabled,d.version,d.updated_at,a.username,
 d.expires_at,d.after_day,d.before_day,coalesce(d.expires_at<=now(),false) AS expired
 FROM demand_layers d LEFT JOIN accounts a ON a.id=d.updated_by WHERE NOT d.deleted"""


ORDER = " ORDER BY d.base DESC,d.sort_index,d.created_at,d.id"
war_lock = Lock()
war_cache = {}


def war_day():
    base = os.getenv("HUB_WAR_API", WAR_API)
    with war_lock:
        until, start, valid_until = war_cache.get(base, (0, None, 0))
        if time.monotonic() >= until:
            # 短时断网时保留开战时间，仍按当前时钟跨天。明确结束时立即清除。
            for attempt in range(2):
                try:
                    with urllib.request.urlopen(base + "/worldconquest/war", timeout=6) as r:
                        data = json.load(r)
                    start = (
                        None
                        if data["conquestEndTime"] is not None
                        else int(data["conquestStartTime"])
                    )
                except (OSError, HTTPError, KeyError, TypeError, ValueError) as exc:
                    if not attempt and time.monotonic() >= valid_until:
                        continue
                    logging.getLogger(__name__).warning(
                        "War API unavailable: %s", type(exc).__name__
                    )
                    until = time.monotonic() + 15
                else:
                    until = time.monotonic() + 60
                    valid_until = time.monotonic() + 900
                break
            war_cache[base] = (until, start, valid_until)
        if time.monotonic() >= valid_until:
            return None
    now = int(time.time() * 1000)
    if start and 0 < start <= now:
        return (now - start) // 86400000 + 1
    return None


def evaluate(rows):
    day = (
        war_day()
        if any(r["after_day"] is not None or r["before_day"] is not None for r in rows)
        else None
    )
    for row in rows:
        lo, hi = row.pop("after_day"), row.pop("before_day")
        row.update(schedule=None, war_day=day)
        if lo is not None or hi is not None:
            row["schedule"] = Schedule(kind="war", after_day=lo, before_day=hi)
            row["enabled"] = day is not None and day > (lo or 0) and (hi is None or day < hi)
        elif row["expires_at"]:
            row["schedule"] = Schedule()
            row["enabled"] = row["enabled"] and not row["expired"]
        elif not row["base"]:
            row["schedule"] = Schedule(kind="permanent")
    return rows


def locked(db, lid: UUID, version: int):
    row = db.execute(
        "SELECT version,base FROM demand_layers WHERE id=%s AND NOT deleted FOR UPDATE", (lid,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "layer_missing")
    if row["version"] != version:
        raise HTTPException(409, "version_conflict")
    return row


@router.get("/inventory/demand", response_model=list[Layer])
def layers(user: User):
    """基础固定首位。enabled 为计入合计的实际状态，战争天数从 1 开始。"""
    with connect() as db:
        rows = db.execute(LAYERS + ORDER).fetchall()
    return evaluate(rows)


def lock_layer_order(db):
    # Row locks alone cannot serialize an insert into an empty set of layers.
    db.execute("SELECT pg_advisory_xact_lock(4207002)")


class LayerRef(Input):
    id: UUID
    version: int = Field(ge=1)


@router.put("/inventory/demand/order", status_code=204)
def reorder_layers(body: list[LayerRef], user: User):
    """按新顺序提交全部非基础模板。"""
    admin(user)
    with connect() as db:
        lock_layer_order(db)
        rows = db.execute("""SELECT id,version,sort_index FROM demand_layers
            WHERE NOT base AND NOT deleted ORDER BY id FOR UPDATE""").fetchall()
        current = {r["id"]: r for r in rows}
        if len(rows) != len(body) or {r.id: r.version for r in body} != {
            r["id"]: r["version"] for r in rows
        }:
            raise HTTPException(409, "version_conflict")
        for index, ref in enumerate(body):
            if current[ref.id]["sort_index"] != index:
                db.execute(
                    """UPDATE demand_layers SET sort_index=%s,version=version+1,
                    updated_at=now(),updated_by=%s WHERE id=%s""",
                    (index, user["id"], ref.id),
                )


@router.post("/inventory/demand", response_model=Layer, status_code=201)
def create_layer(body: LayerInput, user: User):
    admin(user)
    rule = body.schedule or Schedule()
    with connect() as db:
        lock_layer_order(db)
        lid = db.execute(
            """INSERT INTO demand_layers(name,items,enabled,updated_by,expires_at,after_day,before_day,sort_index)
               VALUES(%s,%s,%s,%s,CASE WHEN %s THEN coalesce(%s::timestamptz,now()+interval '72 hours') END,%s,%s,
               (SELECT coalesce(max(sort_index),0)+1 FROM demand_layers WHERE NOT deleted)) RETURNING id""",
            (
                body.name,
                Jsonb([i.model_dump() for i in body.items]),
                body.enabled,
                user["id"],
                rule.kind == "temporary",
                body.expires_at,
                rule.after_day,
                rule.before_day,
            ),
        ).fetchone()["id"]
        row = db.execute(LAYERS + " AND d.id=%s", (lid,)).fetchone()
    return evaluate([row])[0]


@router.put("/inventory/demand/{lid}", response_model=Layer)
def update_layer(lid: UUID, body: LayerChange, user: User):
    admin(user)
    rule = body.schedule
    with connect() as db:
        base = locked(db, lid, body.version)["base"]
        if base and (not body.enabled or rule):
            raise HTTPException(409, "base_required")
        if body.priority_changes and not base:
            raise HTTPException(422, "base_only")
        if rule:
            db.execute(
                """UPDATE demand_layers SET after_day=%s,before_day=%s,
                expires_at=CASE WHEN %s THEN coalesce(%s::timestamptz,expires_at,now()+interval '72 hours') END
                WHERE id=%s""",
                (rule.after_day, rule.before_day, rule.kind == "temporary", body.expires_at, lid),
            )
        db.execute(
            """UPDATE demand_layers SET name=%s,items=%s,enabled=%s,updated_by=%s,updated_at=now(),
               version=version+1 WHERE id=%s""",
            (body.name, Jsonb([i.model_dump() for i in body.items]), body.enabled, user["id"], lid),
        )
        if body.priority_changes:
            write_priorities(db, body.priority_changes, user["id"])
        row = db.execute(LAYERS + " AND d.id=%s", (lid,)).fetchone()
    return evaluate([row])[0]


@router.delete("/inventory/demand/{lid}", status_code=204)
def delete_layer(lid: UUID, version: int, user: User):
    admin(user)
    with connect() as db:
        if locked(db, lid, version)["base"]:
            raise HTTPException(409, "base_required")
        db.execute(
            """UPDATE demand_layers SET deleted=true,enabled=false,updated_by=%s,updated_at=now(),
               version=version+1 WHERE id=%s""",
            (user["id"], lid),
        )


class Mark(Input):
    """地图标记：一张地区图和若干个点，次序就是显示的编号。label 为可选的简短说明。"""

    hex: str = Field(pattern=r"^[A-Za-z]{3,40}$")
    label: str = Field("", max_length=30)
    points: list[Position] = Field(min_length=1, max_length=20)


MAX_MARKS = 10
Marks = Field(default_factory=list, max_length=MAX_MARKS)


def marks_json(marks):
    """并列的多个地图标记，按提交次序保存；说明去掉首尾空白。"""
    return Jsonb([{**m.model_dump(), "label": m.label.strip()} for m in marks])


class TaskInput(Input):
    """text 为标题，body 为内容，可留空。"""

    text: str = Field(min_length=1, max_length=120)
    body: str = Field("", max_length=2000)
    level: int = Field(ge=1, le=3)
    marks: list[Mark] = Marks


class TaskChange(TaskInput):
    version: int = Field(ge=1)


class Task(BaseModel):
    id: int
    text: str
    body: str
    level: int
    marks: list[Mark]
    version: int
    author: str
    at: AwareDatetime


TASKS = """SELECT t.id,t.text,t.body,t.level,t.marks,t.version,a.game_name AS author,t.at
 FROM board_tasks t JOIN accounts a ON a.id=t.author WHERE NOT t.deleted"""


@router.get("/tasks", response_model=list[Task])
def tasks(user: User):
    with connect() as db:
        return db.execute(TASKS + " ORDER BY t.level,t.id").fetchall()


def task_values(body):
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "blank_task")
    return text, body.body.strip(), body.level, marks_json(body.marks)


@router.post("/tasks", response_model=Task, status_code=201)
def post_task(body: TaskInput, user: User):
    admin(user)
    values = task_values(body)
    with connect() as db:
        tid = db.execute(
            """INSERT INTO board_tasks(text,body,level,marks,author)
               VALUES(%s,%s,%s,%s,%s) RETURNING id""",
            (*values, user["id"]),
        ).fetchone()["id"]
        return db.execute(TASKS + " AND t.id=%s", (tid,)).fetchone()


@router.put("/tasks/{tid}", response_model=Task)
def edit_task(tid: int, body: TaskChange, user: User):
    """修改任务，已有的领取不受影响。"""
    admin(user)
    values = task_values(body)
    with connect() as db:
        row = db.execute(TASKS + " AND t.id=%s FOR UPDATE OF t", (tid,)).fetchone()
        if not row:
            raise HTTPException(404, "task_missing")
        if row["version"] != body.version:
            raise HTTPException(409, "version_conflict")
        db.execute(
            "UPDATE board_tasks SET text=%s,body=%s,level=%s,marks=%s,version=version+1 WHERE id=%s",
            (*values, tid),
        )
        return db.execute(TASKS + " AND t.id=%s", (tid,)).fetchone()


@router.delete("/tasks/{tid}", status_code=204)
def drop_task(tid: int, user: User):
    admin(user)
    with connect() as db:
        if not db.execute(
            "UPDATE board_tasks SET deleted=true WHERE id=%s AND NOT deleted RETURNING id", (tid,)
        ).fetchone():
            raise HTTPException(404, "task_missing")
        db.execute("DELETE FROM task_claims WHERE key=%s", (f"order:{tid}",))


class ClaimChange(Input):
    """key 由网页按「来源:物品:份数序号」「kit:名称:序号」或「order:任务编号」生成。
    items 是这一份涉及的物品名，领取时提交；done 为直接标记完成。"""

    key: str = Field(min_length=1, max_length=240)
    claimed: bool
    done: bool = False
    items: list[Annotated[str, Field(min_length=1, max_length=180)]] = Field([], max_length=40)


class Claim(BaseModel):
    """seconds 是当前阶段（领取中或已完成）的剩余秒数，keeps 是完成标记总共保留的秒数。"""

    key: str
    game_name: str
    mine: bool
    done: bool
    seconds: int
    keeps: int


# 领取到时没有取消，就算完成。完成标记只是临时展示：大工厂保留 24 小时，其余 60 分钟，
# 相关物品的库存总量一变就作废，以库存为准。精炼是大家一起做，没有份数，到时直接结束、不留标记。
FINISH = f"coalesce(c.done_at,c.at+make_interval(mins=>{CLAIM_MINUTES}))"
KEEP = """make_interval(hours=>CASE WHEN starts_with(c.key,'大工厂:') THEN 24
 WHEN starts_with(c.key,'精炼厂:') THEN 0 ELSE 1 END)"""
LIVE = f"""({FINISH}>now() OR {FINISH}+{KEEP}>now() AND NOT EXISTS(
 SELECT FROM stock_history h WHERE h.item=ANY(c.items) AND h.at>{FINISH}))"""


def active(db, user):
    return db.execute(
        f"""SELECT c.key,a.game_name,c.account_id=%s AS mine,{FINISH}<=now() AS done,
           ceil(extract(epoch FROM {FINISH}-now()
             +CASE WHEN {FINISH}<=now() THEN {KEEP} ELSE interval '0' END))::int AS seconds,
           extract(epoch FROM {KEEP})::int AS keeps
           FROM task_claims c JOIN accounts a ON a.id=c.account_id WHERE {LIVE} ORDER BY c.at""",
        (user["id"],),
    ).fetchall()


@router.get("/tasks/claims", response_model=list[Claim])
def claims(user: User):
    """剩余秒数由服务器计算，不受客户端时钟影响。"""
    with connect() as db:
        return active(db, user)


@router.post("/tasks/claims", response_model=list[Claim])
def claim(body: ClaimChange, user: User):
    """领取、标记完成或取消，同一份可多人领取。重复领取不会延长时间。返回全部有效领取。"""
    if body.done and not body.claimed:
        raise HTTPException(422, "done_needs_claim")
    with connect() as db:
        if body.claimed:
            db.execute("SELECT 1 FROM accounts WHERE id=%s FOR UPDATE", (user["id"],))
            if (
                body.key.startswith("order:")
                and not db.execute(
                    "SELECT 1 FROM board_tasks WHERE id::text=%s AND NOT deleted FOR SHARE",
                    (body.key.removeprefix("order:"),),
                ).fetchone()
            ):
                raise HTTPException(404, "task_missing")
        db.execute(f"DELETE FROM task_claims c WHERE NOT {LIVE}")
        if body.done:
            if not db.execute(
                f"""UPDATE task_claims c SET done_at=least(now(),{FINISH})
                   WHERE c.key=%s AND c.account_id=%s RETURNING c.key""",
                (body.key, user["id"]),
            ).fetchone():
                raise HTTPException(404, "claim_missing")
        elif body.claimed:
            held = db.execute(
                "SELECT count(*) AS n FROM task_claims WHERE account_id=%s AND key<>%s",
                (user["id"], body.key),
            ).fetchone()["n"]
            if held >= CLAIM_LIMIT:
                raise HTTPException(409, "too_many_claims")
            db.execute(
                """INSERT INTO task_claims(key,account_id,items)
                   VALUES(%s,%s,(SELECT coalesce(array_agg(DISTINCT item_key(n)),'{}')
                                 FROM unnest(%s::text[]) n)) ON CONFLICT DO NOTHING""",
                (body.key, user["id"], body.items),
            )
        else:
            # 管理员可以撤销别人误标的完成，不能取消别人进行中的领取。
            db.execute(
                f"""DELETE FROM task_claims c WHERE c.key=%s
                   AND (c.account_id=%s OR %s AND {FINISH}<=now())""",
                (body.key, user["id"], user["role"] in ("admin", "super_admin")),
            )
        return active(db, user)
