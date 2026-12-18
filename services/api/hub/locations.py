"""地点、地点备注与地图备注。地点改名和删除仅限管理员，备注所有成员可写。"""

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field

from .auth import User, admin
from .db import connect
from .inventory import Input, Text, Tier, record_totals
from .regions import identity, match_location, place

router = APIRouter(prefix="/inventory", tags=["locations"])


class Location(BaseModel):
    id: str
    region: str
    town: str
    structure: str
    tier: str
    note: str
    note_at: AwareDatetime | None
    version: int
    warehouses: int
    open_warehouses: int


class LocationChange(Input):
    version: int = Field(ge=1)
    region: Text
    town: Text
    structure: Text
    tier: Tier


class NoteChange(Input):
    version: int = Field(ge=0)
    note: str = Field(max_length=2000)


class MapNote(BaseModel):
    region: str
    note: str
    version: int
    at: AwareDatetime
    username: str | None


QUERY = """SELECT l.id,l.region,l.town,l.structure,l.tier,l.note,l.note_at,l.version,
 count(w.id)::int AS warehouses,
 count(w.id) FILTER (WHERE w.status IN ('active','paused'))::int AS open_warehouses
 FROM locations l LEFT JOIN warehouses w ON w.location_id=l.id """


def fetch(db, lid, lock=False):
    if lock and not db.execute("SELECT 1 FROM locations WHERE id=%s FOR UPDATE", (lid,)).fetchone():
        raise HTTPException(404, "location_missing")
    row = db.execute(QUERY + "WHERE l.id=%s GROUP BY l.id", (lid,)).fetchone()
    if not row:
        raise HTTPException(404, "location_missing")
    return row


def record(db, user, row, action):
    db.execute(
        "INSERT INTO location_events(actor,location_id,action,snapshot) VALUES(%s,%s,%s,%s)",
        (
            user["id"],
            row["id"],
            action,
            Jsonb(Location.model_validate(row).model_dump(mode="json")),
        ),
    )
    return row


def check(row, expected):
    if row["version"] != expected:
        raise HTTPException(409, "version_conflict")


@router.get("/locations", response_model=list[Location])
def locations(user: User):
    with connect() as db:
        return db.execute(QUERY + "GROUP BY l.id ORDER BY l.region,l.town,l.structure").fetchall()


@router.put("/locations/{lid}", response_model=Location)
def edit(lid: str, body: LocationChange, user: User):
    admin(user)
    try:
        with connect() as db:
            if match_location(db, body.region, body.town, body.structure, lock=True, exclude=lid):
                raise HTTPException(409, "location_identity_reserved")
            row = fetch(db, lid, True)
            check(row, body.version)
            values = (*place(body.region, body.town, body.structure), body.tier)
            if (row["region"], row["town"], row["structure"], row["tier"]) == values:
                return row
            same = identity(row["region"],row["town"],row["structure"]) == identity(*values[:3])
            db.execute(
                # 改成另一个地点后，原来的地图坐标作废。
                """UPDATE locations SET
                   x=CASE WHEN %s THEN x END,
                   y=CASE WHEN %s THEN y END,
                   region=%s,town=%s,structure=%s,tier=%s,version=version+1 WHERE id=%s""",
                (same,same, *values, lid),
            )
            if row["tier"] != body.tier:
                record_totals(db)
            return record(db, user, fetch(db, lid), "edit")
    except UniqueViolation:
        raise HTTPException(409, "location_identity_reserved") from None


@router.patch("/locations/{lid}/note", response_model=Location)
def note(lid: str, body: NoteChange, user: User):
    with connect() as db:
        row = fetch(db, lid, True)
        check(row, body.version)
        if row["note"] == body.note:
            return row
        db.execute(
            "UPDATE locations SET note=%s,note_at=now(),version=version+1 WHERE id=%s",
            (body.note, lid),
        )
        return record(db, user, fetch(db, lid), "note")


@router.delete("/locations/{lid}", status_code=204)
def remove(lid: str, version: int, user: User):
    """只删除没有任何仓库记录的地点。仓库需先迁走，已删除仓库仍保留以便恢复。"""
    admin(user)
    with connect() as db:
        row = fetch(db, lid, True)
        check(row, version)
        if row["warehouses"]:
            raise HTTPException(409, "location_in_use")
        record(db, user, row, "delete")
        db.execute("DELETE FROM locations WHERE id=%s", (lid,))


@router.get("/map-notes", response_model=list[MapNote])
def map_notes(user: User):
    with connect() as db:
        return db.execute(
            """SELECT region,note,version,at,username FROM map_notes
               LEFT JOIN accounts ON accounts.id=actor ORDER BY region"""
        ).fetchall()


@router.put("/map-notes/{region}", response_model=MapNote | None)
def map_note(region: str, body: NoteChange, user: User):
    """version 为 0 表示新建。备注留空即删除，返回 null。"""
    region = region.strip()
    if not 1 <= len(region) <= 180:
        raise HTTPException(422, "invalid_region")
    with connect() as db:
        row = db.execute(
            "SELECT version FROM map_notes WHERE region=%s FOR UPDATE", (region,)
        ).fetchone()
        if (row["version"] if row else 0) != body.version:
            raise HTTPException(409, "version_conflict")
        if not body.note.strip():
            db.execute("DELETE FROM map_notes WHERE region=%s", (region,))
            return None
        if row:
            db.execute(
                "UPDATE map_notes SET note=%s,actor=%s,at=now(),version=version+1 WHERE region=%s",
                (body.note, user["id"], region),
            )
        else:
            # 两人同时新建时，后提交者收到冲突，而不是覆盖前者。
            inserted = db.execute(
                """INSERT INTO map_notes(region,note,actor) VALUES(%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING 1""",
                (region, body.note, user["id"]),
            ).fetchone()
            if not inserted:
                raise HTTPException(409, "version_conflict")
        return db.execute(
            """SELECT region,note,version,at,username FROM map_notes
               LEFT JOIN accounts ON accounts.id=actor WHERE region=%s""",
            (region,),
        ).fetchone()
