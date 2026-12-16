from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from .auth import User, admin
from .db import connect

router = APIRouter(prefix="/inventory", tags=["inventory"])
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
Status = Literal["active", "paused", "archived", "deleted"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Row(Input):
    name: Text
    qty: int = Field(strict=True, ge=0, le=2147483647)


class Section(Input):
    label: str = ""
    rows: list[Row] = Field(min_length=1, max_length=5000)


class Snapshot(Input):
    observed_at: AwareDatetime
    sections: list[Section] = Field(min_length=1, max_length=32)
    complete: Literal[True]
    confirm_empty: bool = False


class Create(Snapshot):
    region: Text
    town: Text
    structure: Text
    name: Text
    access: Literal["Reserve", "Private", "Public"]
    note: str = Field(default="", max_length=2000)


class Replace(Snapshot):
    version: int = Field(ge=1)


class Change(Input):
    version: int = Field(ge=1)
    action: Literal["pause", "resume", "archive", "delete", "restore"]


class Note(Input):
    version: int = Field(ge=1)
    note: str = Field(max_length=2000)


class Summary(BaseModel):
    id: str
    location_id: str
    region: str
    town: str
    structure: str
    name: str
    access: str
    note: str
    status: Status
    version: int
    observed_at: AwareDatetime | None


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


QUERY = """SELECT w.id,w.location_id,l.region,l.town,l.structure,w.name,w.access,w.note,
 w.status,w.version,w.observed_at,w.sections FROM warehouses w JOIN locations l ON l.id=w.location_id """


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


def log(db, user, wid, action):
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


def validate(body):
    if body.observed_at > datetime.now(UTC) + timedelta(minutes=2):
        raise HTTPException(422, "future_observation")
    if not body.confirm_empty and not any(r.qty for s in body.sections for r in s.rows):
        raise HTTPException(422, "confirm_zero_inventory")
    return body.model_dump()["sections"]


@router.get("/warehouses", response_model=list[Summary])
def warehouses(user: User, include_inactive: bool = False):
    if include_inactive:
        admin(user)
    with connect() as db:
        return db.execute(
            QUERY.replace(",w.sections", "")
            + ("" if include_inactive else " WHERE w.status IN ('active','paused')")
            + " ORDER BY w.id"
        ).fetchall()


@router.get("/warehouses/{wid}", response_model=Detail)
def detail(wid: str, user: User):
    with connect() as db:
        w = get(db, wid)
        if w["status"] in ("archived", "deleted"):
            admin(user)
        return w


@router.post("/warehouses", response_model=Detail, status_code=201)
def create(body: Create, user: User):
    if body.access == "Public":
        admin(user)
    sections = validate(body)
    try:
        with connect() as db:
            args = (body.region, body.town, body.structure)
            db.execute(
                "INSERT INTO locations(id,region,town,structure) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (str(uuid4()), *args),
            )
            loc = db.execute(
                "SELECT id FROM locations WHERE lower(region)=lower(%s) AND lower(town)=lower(%s) AND lower(structure)=lower(%s)",
                args,
            ).fetchone()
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


@router.post("/warehouses/{wid}/actions", response_model=Detail)
def change(wid: str, body: Change, user: User):
    admin(user)
    transitions = {
        "active": {"pause": "paused", "archive": "archived", "delete": "deleted"},
        "paused": {"resume": "active", "archive": "archived", "delete": "deleted"},
        "archived": {"restore": "paused", "delete": "deleted"},
        "deleted": {"restore": "paused"},
    }
    with connect() as db:
        w = get(db, wid, True)
        version(w, body.version)
        target = transitions[w["status"]].get(body.action)
        if not target:
            raise HTTPException(409, "invalid_transition")
        db.execute("UPDATE warehouses SET status=%s,version=version+1 WHERE id=%s", (target, wid))
        return log(db, user, wid, body.action)


@router.put("/warehouses/{wid}/snapshot", response_model=Detail)
def replace(wid: str, body: Replace, user: User):
    return write(wid, body, user, False)


@router.post("/warehouses/{wid}/resync", response_model=Detail)
def resync(wid: str, body: Replace, user: User):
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
        if w["observed_at"] and body.observed_at <= w["observed_at"]:
            raise HTTPException(409, "stale_snapshot")
        db.execute(
            "UPDATE warehouses SET sections=%s,observed_at=%s,version=version+1 WHERE id=%s",
            (Jsonb(sections), body.observed_at, wid),
        )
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
