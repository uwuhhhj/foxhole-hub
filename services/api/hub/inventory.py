from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from .auth import DeviceUser, User, admin
from .db import connect

router = APIRouter(prefix="/inventory", tags=["inventory"])
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Tier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
Status = Literal["active", "paused", "archived", "deleted"]
Access = Literal["Reserve", "Private", "Public"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Row(Input):
    name: Text
    qty: int = Field(strict=True, ge=0, le=2147483647)


class Section(Input):
    label: str = ""
    rows: list[Row] = Field(min_length=1, max_length=5000)


class Position(Input):
    """地区图上的坐标，0 到 1，原点在左上角。"""

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class Snapshot(Input):
    observed_at: AwareDatetime
    sections: list[Section] = Field(min_length=1, max_length=32)
    complete: Literal[True]
    confirm_empty: bool = False
    # 来自表头，只更新地点位置，不影响库存和版本。
    position: Position | None = None


class Create(Snapshot):
    region: Text
    town: Text
    structure: Text
    name: Text
    access: Access
    note: str = Field(default="", max_length=2000)
    tier: Tier = "临时"


class Replace(Snapshot):
    version: int = Field(ge=1)


class Change(Input):
    version: int = Field(ge=1)
    action: Literal["pause", "resume", "archive", "delete", "restore"]


class Attributes(Input):
    version: int = Field(ge=1)
    name: Text
    access: Access
    location_id: str


class Note(Input):
    version: int = Field(ge=1)
    note: str = Field(max_length=2000)


class Summary(BaseModel):
    id: str
    location_id: str
    region: str
    town: str
    structure: str
    tier: str
    name: str
    access: str
    note: str
    status: Status
    version: int
    observed_at: AwareDatetime | None
    x: float | None = None
    y: float | None = None


class Detail(Summary):
    sections: list[Section]


class Event(BaseModel):
    version: int
    action: str
    at: AwareDatetime
    username: str


class LegacySeries(BaseModel):
    n: str
    p: list[tuple[int, int, int]]


class LegacyLog(BaseModel):
    t: str
    op: str
    action: str
    detail: str


class Archive(BaseModel):
    series: dict[str, LegacySeries]
    logs: list[LegacyLog]


QUERY = """SELECT w.id,w.location_id,l.region,l.town,l.structure,l.tier,w.name,w.access,w.note,
 w.status,w.version,w.observed_at,l.x,l.y,w.sections FROM warehouses w JOIN locations l ON l.id=w.location_id """


def get(db, wid, lock=False):
    w = db.execute(
        QUERY + " WHERE w.id=%s" + (" FOR UPDATE OF w" if lock else ""), (wid,)
    ).fetchone()
    if not w:
        raise HTTPException(404, "warehouse_missing")
    return w


def version(w, expected):
    if w["version"] != expected:
        raise HTTPException(409, "version_conflict")


def record_totals(db):
    """全团物品总量变化时追加趋势点。箱装与散装按 item_key 合并，与旧站曲线口径一致。"""
    # now() is the transaction start, which can precede a writer that held the lock.
    # Timestamp the following statement only after obtaining the global totals lock.
    db.execute("SELECT pg_advisory_xact_lock(4207001)")
    db.execute(
        """WITH cur AS (
             SELECT item_key(r->>'name') AS item,sum((r->>'qty')::bigint) AS qty
             FROM warehouses w,jsonb_array_elements(w.sections) s,jsonb_array_elements(s->'rows') r
             WHERE w.status IN ('active','paused') GROUP BY 1),
           last AS (SELECT DISTINCT ON (item) item,qty FROM stock_history ORDER BY item,at DESC)
           INSERT INTO stock_history(item,at,qty)
           SELECT item,statement_timestamp(),coalesce(cur.qty,0) FROM cur FULL JOIN last USING(item)
           WHERE coalesce(cur.qty,0)<>coalesce(last.qty,0)
           ON CONFLICT(item,at) DO UPDATE SET qty=excluded.qty"""
    )


def log(db, user, wid, action):
    if action != "note":
        record_totals(db)
    w = get(db, wid)
    db.execute(
        "INSERT INTO events(actor,warehouse_id,action,version,snapshot) VALUES(%s,%s,%s,%s,%s)",
        (
            user["id"],
            wid,
            action,
            w["version"],
            Jsonb(Detail.model_validate(w).model_dump(mode="json")),
        ),
    )
    return w


def place(db, lid, position):
    if position:
        db.execute("UPDATE locations SET x=%s,y=%s WHERE id=%s", (position.x, position.y, lid))


def validate(body):
    if body.observed_at > datetime.now(UTC) + timedelta(minutes=2):
        raise HTTPException(422, "future_observation")
    if not body.confirm_empty and not any(r.qty for s in body.sections for r in s.rows):
        raise HTTPException(422, "confirm_zero_inventory")
    return body.model_dump()["sections"]


@router.get("/warehouses", response_model=list[Summary])
def warehouses(user: DeviceUser, include_inactive: bool = False):
    if include_inactive:
        admin(user)
    with connect() as db:
        return db.execute(
            QUERY.replace(",w.sections", "")
            + ("" if include_inactive else " WHERE w.status IN ('active','paused')")
            + " ORDER BY w.id"
        ).fetchall()


@router.get("/warehouses/{wid}", response_model=Detail)
def detail(wid: str, user: DeviceUser):
    with connect() as db:
        w = get(db, wid)
        if w["status"] in ("archived", "deleted"):
            admin(user)
        return w


@router.post("/warehouses", response_model=Detail, status_code=201)
def create(body: Create, user: DeviceUser):
    admin(user)
    sections = validate(body)
    try:
        with connect() as db:
            args = (body.region, body.town, body.structure)
            # 已有地点保留原标签。
            db.execute(
                """INSERT INTO locations(id,region,town,structure,tier) VALUES(%s,%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING""",
                (str(uuid4()), *args, body.tier),
            )
            loc = db.execute(
                """SELECT id FROM locations WHERE lower(region)=lower(%s) AND lower(town)=lower(%s)
                   AND lower(structure)=lower(%s) FOR UPDATE""",
                args,
            ).fetchone()
            if not loc:
                raise HTTPException(409, "location_missing")
            place(db, loc["id"], body.position)
            wid = str(uuid4())
            db.execute(
                """INSERT INTO warehouses(id,location_id,name,access,observed_at,sections,note)
    VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                (
                    wid,
                    loc["id"],
                    body.name,
                    body.access,
                    body.observed_at,
                    Jsonb(sections),
                    body.note,
                ),
            )
            return log(db, user, wid, "create")
    except UniqueViolation:
        raise HTTPException(409, "warehouse_identity_reserved") from None


@router.patch("/warehouses/{wid}/note", response_model=Detail)
def note(wid: str, body: Note, user: User):
    with connect() as db:
        w = get(db, wid, True)
        if w["access"] == "Public" or w["status"] == "paused":
            admin(user)
        if w["status"] not in ("active", "paused"):
            raise HTTPException(409, "warehouse_inactive")
        version(w, body.version)
        if w["note"] == body.note:
            return w
        db.execute("UPDATE warehouses SET note=%s,version=version+1 WHERE id=%s", (body.note, wid))
        return log(db, user, wid, "note")


@router.patch("/warehouses/{wid}", response_model=Detail)
def attributes(wid: str, body: Attributes, user: User):
    """管理员修改仓库名称、类型或所属地点。库存与采集时间不变。"""
    admin(user)
    try:
        with connect() as db:
            w = get(db, wid, True)
            version(w, body.version)
            if (w["name"], w["access"], w["location_id"]) == (
                body.name,
                body.access,
                body.location_id,
            ):
                return w
            if not db.execute(
                "SELECT 1 FROM locations WHERE id=%s FOR KEY SHARE", (body.location_id,)
            ).fetchone():
                raise HTTPException(422, "location_missing")
            db.execute(
                """UPDATE warehouses SET name=%s,access=%s,location_id=%s,version=version+1
                   WHERE id=%s""",
                (body.name, body.access, body.location_id, wid),
            )
            return log(db, user, wid, "edit")
    except UniqueViolation:
        raise HTTPException(409, "warehouse_identity_reserved") from None


@router.post("/warehouses/{wid}/actions", response_model=Detail)
def change(wid: str, body: Change, user: User):
    admin(user)
    transitions = {
        "active": {"pause": "paused", "archive": "archived", "delete": "deleted"},
        "paused": {"resume": "active", "archive": "archived", "delete": "deleted"},
        "archived": {"restore": "paused", "delete": "deleted"},
        "deleted": {},
    }
    with connect() as db:
        w = get(db, wid, True)
        version(w, body.version)
        target = transitions[w["status"]].get(body.action)
        if not target:
            raise HTTPException(409, "invalid_transition")
        db.execute("UPDATE warehouses SET status=%s,version=version+1 WHERE id=%s", (target, wid))
        result = log(db, user, wid, body.action)
        if body.action == "delete":
            db.execute("DELETE FROM warehouses WHERE id=%s", (wid,))
        return result


@router.put("/warehouses/{wid}/snapshot", response_model=Detail)
def replace(wid: str, body: Replace, user: DeviceUser):
    return write(wid, body, user, False)


@router.post("/warehouses/{wid}/resync", response_model=Detail)
def resync(wid: str, body: Replace, user: DeviceUser):
    admin(user)
    return write(wid, body, user, True)


def write(wid, body, user, manual):
    with connect() as db:
        w = get(db, wid, True)
        if w["access"] == "Public":
            admin(user)
        if w["status"] != "active" and not (manual and w["status"] == "paused"):
            raise HTTPException(409, "warehouse_inactive")
        sections = validate(body)
        if w["observed_at"] == body.observed_at and w["sections"] == sections:
            return w
        version(w, body.version)
        if w["observed_at"] == body.observed_at:
            raise HTTPException(409, "snapshot_time_conflict")
        if w["observed_at"] and body.observed_at < w["observed_at"]:
            raise HTTPException(409, "stale_snapshot")
        db.execute(
            "UPDATE warehouses SET sections=%s,observed_at=%s,version=version+1 WHERE id=%s",
            (Jsonb(sections), body.observed_at, wid),
        )
        place(db, w["location_id"], body.position)
        return log(db, user, wid, "resync" if manual else "snapshot")


@router.get("/warehouses/{wid}/history", response_model=list[Event])
def history(wid: str, user: User):
    admin(user)
    with connect() as db:
        return db.execute(
            """SELECT version,action,at,username FROM events JOIN accounts ON actor=accounts.id
   WHERE warehouse_id=%s ORDER BY version DESC LIMIT 100""",
            (wid,),
        ).fetchall()


class Total(BaseModel):
    name: str
    label: str
    qty: int


@router.get("/archive", response_model=Archive)
def archive(user: User):
    admin(user)
    with connect() as db:
        return db.execute(
            "SELECT coalesce(series,'{}') AS series,coalesce(logs,'[]') AS logs FROM legacy_history"
        ).fetchone() or {
            "series": {},
            "logs": [],
        }


@router.get("/summary", response_model=list[Total])
def totals(user: User):
    with connect() as db:
        return db.execute("""SELECT r->>'name' AS name,coalesce(s->>'label','') AS label,sum((r->>'qty')::bigint)::bigint AS qty
   FROM warehouses w,jsonb_array_elements(w.sections) s,jsonb_array_elements(s->'rows') r
   WHERE status IN ('active','paused') GROUP BY 1,2 ORDER BY 1,2""").fetchall()


class Stock(BaseModel):
    warehouse_id: str
    section: int
    label: str
    row: int
    name: str
    qty: int


@router.get("/stock", response_model=list[Stock])
def stock(user: User, include_zero: bool = False):
    """正常和暂停仓库的逐行库存，用于全库搜索、导出与分析。"""
    with connect() as db:
        return db.execute(
            """SELECT w.id AS warehouse_id,(s.i-1)::int AS section,coalesce(s.v->>'label','') AS label,
               (r.j-1)::int AS row,r.v->>'name' AS name,(r.v->>'qty')::bigint AS qty
               FROM warehouses w,
               jsonb_array_elements(w.sections) WITH ORDINALITY s(v,i),
               jsonb_array_elements(s.v->'rows') WITH ORDINALITY r(v,j)
               WHERE w.status IN ('active','paused') AND (%s OR (r.v->>'qty')::bigint>0)
               ORDER BY w.id,s.i,r.j""",
            (include_zero,),
        ).fetchall()


class Activity(BaseModel):
    kind: Literal["warehouse", "location"]
    target_id: str
    target: str
    action: str
    version: int | None
    at: AwareDatetime
    username: str


@router.get("/events", response_model=list[Activity])
def events(user: User, limit: Annotated[int, Query(ge=1, le=1000)] = 200):
    """全站最近的仓库与地点操作，新的在前。所有成员可见，与旧站操作记录一致。"""
    with connect() as db:
        return db.execute(
            """(SELECT 'warehouse' AS kind,e.warehouse_id AS target_id,
                 concat_ws(' / ',e.snapshot->>'region',e.snapshot->>'town',e.snapshot->>'structure',
                   e.snapshot->>'name') AS target,e.action,e.version,e.at,a.username
               FROM events e JOIN accounts a ON a.id=e.actor ORDER BY e.at DESC LIMIT %s)
               UNION ALL
               (SELECT 'location',e.location_id,
                 concat_ws(' / ',e.snapshot->>'region',e.snapshot->>'town',e.snapshot->>'structure'),
                 e.action,(e.snapshot->>'version')::bigint,e.at,a.username
               FROM location_events e JOIN accounts a ON a.id=e.actor ORDER BY e.at DESC LIMIT %s)
               ORDER BY at DESC LIMIT %s""",
            (limit, limit, limit),
        ).fetchall()


class Delta(BaseModel):
    name: str
    delta: int


class Changes(BaseModel):
    at: AwareDatetime | None
    username: str | None
    action: str | None
    deltas: list[Delta]


@router.get("/warehouses/{wid}/changes", response_model=Changes)
def changes(wid: str, user: User):
    """最近一次库存写入的登记人和数量变化（按 item_key 合并箱装与散装前的原名比较）。"""
    with connect() as db:
        w = get(db, wid)
        if w["status"] in ("archived", "deleted"):
            admin(user)
        rows = db.execute(
            """SELECT e.at,e.action,a.username,e.snapshot->'sections' AS sections FROM events e
               JOIN accounts a ON a.id=e.actor WHERE e.warehouse_id=%s
               AND e.action IN ('create','snapshot','resync') ORDER BY e.version DESC LIMIT 2""",
            (wid,),
        ).fetchall()
        if len(rows) == 1 and rows[0]["action"] != "create":
            baseline = db.execute(
                "SELECT sections FROM legacy_stock_baselines WHERE warehouse_id=%s", (wid,)
            ).fetchone()
            if baseline:
                rows.append(baseline)
    if not rows:
        return {"at": None, "username": None, "action": None, "deltas": []}

    def totals(sections):
        out = {}
        for section in sections or []:
            for row in section["rows"]:
                out[row["name"]] = out.get(row["name"], 0) + row["qty"]
        return out

    new = totals(rows[0]["sections"])
    old = totals(rows[1]["sections"]) if len(rows) > 1 else {}
    deltas = [
        {"name": name, "delta": new.get(name, 0) - old.get(name, 0)}
        for name in dict.fromkeys([*new, *old])
        if new.get(name, 0) != old.get(name, 0)
    ]
    deltas.sort(key=lambda d: -abs(d["delta"]))
    return {**{k: rows[0][k] for k in ("at", "username", "action")}, "deltas": deltas}
