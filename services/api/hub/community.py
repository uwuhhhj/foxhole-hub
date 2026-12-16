"""公告、BUG 与意见反馈、在线成员。"""

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, Field

from .auth import User, admin
from .db import connect
from .inventory import Input

router = APIRouter(tags=["community"])
ONLINE_SECONDS = 75


class Notice(BaseModel):
    text: str
    version: int
    at: AwareDatetime
    author: str | None


class NoticeChange(Input):
    text: str = Field(max_length=4000)
    version: int = Field(ge=0)


NOTICE = """SELECT n.text,n.version,n.at,coalesce(a.game_name,n.legacy_by) AS author
 FROM site_notice n LEFT JOIN accounts a ON a.id=n.actor"""


@router.get("/notice", response_model=Notice | None)
def notice(user: User):
    with connect() as db:
        return db.execute(NOTICE).fetchone()


@router.put("/notice", response_model=Notice | None)
def set_notice(body: NoticeChange, user: User):
    """version 为 0 表示当前没有公告。内容留空即撤下公告。"""
    admin(user)
    with connect() as db:
        db.execute("LOCK TABLE site_notice IN EXCLUSIVE MODE")
        row = db.execute("SELECT version FROM site_notice").fetchone()
        if (row["version"] if row else 0) != body.version:
            raise HTTPException(409, "version_conflict")
        if not body.text.strip():
            db.execute("DELETE FROM site_notice")
            return None
        if row:
            db.execute(
                """UPDATE site_notice SET text=%s,actor=%s,at=now(),legacy_by=NULL,
                   version=version+1""",
                (body.text, user["id"]),
            )
        else:
            db.execute("INSERT INTO site_notice(text,actor) VALUES(%s,%s)", (body.text, user["id"]))
        return db.execute(NOTICE).fetchone()


# 前线厂说明：告诉成员改装载具去哪里、怎么做。
Guide = Literal["frontline"]
GUIDE = """SELECT g.text,g.version,g.at,a.game_name AS author
 FROM site_guides g JOIN accounts a ON a.id=g.actor WHERE g.key=%s"""


@router.get("/guides/{key}", response_model=Notice | None)
def guide(key: Guide, user: User):
    with connect() as db:
        return db.execute(GUIDE, (key,)).fetchone()


@router.put("/guides/{key}", response_model=Notice | None)
def set_guide(key: Guide, body: NoticeChange, user: User):
    """version 为 0 表示当前没有说明。内容留空即撤下。"""
    admin(user)
    with connect() as db:
        db.execute("LOCK TABLE site_guides IN EXCLUSIVE MODE")
        row = db.execute("SELECT version FROM site_guides WHERE key=%s", (key,)).fetchone()
        if (row["version"] if row else 0) != body.version:
            raise HTTPException(409, "version_conflict")
        if not body.text.strip():
            db.execute("DELETE FROM site_guides WHERE key=%s", (key,))
            return None
        db.execute(
            """INSERT INTO site_guides(key,text,actor) VALUES(%s,%s,%s)
               ON CONFLICT(key) DO UPDATE SET text=excluded.text,actor=excluded.actor,at=now(),
               version=site_guides.version+1""",
            (key, body.text, user["id"]),
        )
        return db.execute(GUIDE, (key,)).fetchone()


Kind = Literal["bug", "idea", "other"]


class FeedbackInput(Input):
    kind: Kind
    text: str = Field(min_length=1, max_length=2000)
    contact: str = Field(default="", max_length=100)


class FeedbackChange(Input):
    status: Literal["open", "done"]


class Feedback(BaseModel):
    id: int
    kind: Kind
    text: str
    contact: str
    author: str
    mine: bool
    status: Literal["open", "done"]
    at: AwareDatetime
    updated_at: AwareDatetime


FEEDBACK = """SELECT f.id,f.kind,f.text,f.contact,a.game_name||' ('||a.username||')' AS author,
 f.author=%s AS mine,f.status,f.at,f.updated_at FROM feedback f JOIN accounts a ON a.id=f.author
 WHERE NOT f.deleted"""


@router.get("/feedback", response_model=list[Feedback])
def feedback(user: User):
    with connect() as db:
        return db.execute(FEEDBACK + " ORDER BY f.status,f.at DESC", (user["id"],)).fetchall()


@router.post("/feedback", response_model=Feedback, status_code=201)
def submit(body: FeedbackInput, user: User):
    with connect() as db:
        fid = db.execute(
            "INSERT INTO feedback(kind,text,contact,author) VALUES(%s,%s,%s,%s) RETURNING id",
            (body.kind, body.text.strip(), body.contact.strip(), user["id"]),
        ).fetchone()["id"]
        return db.execute(FEEDBACK + " AND f.id=%s", (user["id"], fid)).fetchone()


def entry(db, fid):
    row = db.execute(
        "SELECT author FROM feedback WHERE id=%s AND NOT deleted FOR UPDATE", (fid,)
    ).fetchone()
    if not row:
        raise HTTPException(404, "feedback_missing")
    return row


@router.patch("/feedback/{fid}", response_model=Feedback)
def resolve(fid: int, body: FeedbackChange, user: User):
    admin(user)
    with connect() as db:
        entry(db, fid)
        db.execute("UPDATE feedback SET status=%s,updated_at=now() WHERE id=%s", (body.status, fid))
        return db.execute(FEEDBACK + " AND f.id=%s", (user["id"], fid)).fetchone()


@router.delete("/feedback/{fid}", status_code=204)
def withdraw(fid: int, user: User):
    """管理员或提交者本人可删除，软删除保留记录。"""
    with connect() as db:
        if entry(db, fid)["author"] != user["id"]:
            admin(user)
        db.execute("UPDATE feedback SET deleted=true,updated_at=now() WHERE id=%s", (fid,))


class Online(BaseModel):
    game_name: str
    role: str
    since: AwareDatetime


@router.post("/presence", response_model=list[Online])
def presence(user: User):
    """前台页面约每 30 秒调用一次。间隔超过在线窗口后重新计时。"""
    with connect() as db:
        db.execute(
            """INSERT INTO presence(account_id,since,seen) VALUES(%s,now(),now())
               ON CONFLICT(account_id) DO UPDATE SET seen=now(),
               since=CASE WHEN presence.seen>now()-make_interval(secs=>%s)
                 THEN presence.since ELSE now() END""",
            (user["id"], ONLINE_SECONDS),
        )
        return db.execute(
            """SELECT a.game_name,a.role,p.since FROM presence p JOIN accounts a ON a.id=p.account_id
               WHERE p.seen>now()-make_interval(secs=>%s) ORDER BY p.since""",
            (ONLINE_SECONDS,),
        ).fetchall()
