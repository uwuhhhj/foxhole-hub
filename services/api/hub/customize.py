"""物品自定义：军团内显示名和上传图标。图标经同源接口提供，符合站点 CSP。"""

import base64
import hashlib

from fastapi import APIRouter, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, Field

from .auth import User, admin
from .db import connect
from .inventory import Input, Text

router = APIRouter(prefix="/inventory", tags=["customize"])
PNG = b"\x89PNG\r\n\x1a\n"


class Custom(BaseModel):
    item: str
    original: str
    name: str
    icon: str | None
    at: AwareDatetime
    username: str | None


class CustomChange(Input):
    original: Text
    name: str = Field(default="", max_length=60)
    icon_png: str | None = Field(default=None, max_length=90000)
    clear_icon: bool = False


QUERY = """SELECT c.item,c.original,c.name,c.at,a.username,
 CASE WHEN c.icon IS NULL THEN NULL ELSE md5(c.icon) END AS digest
 FROM item_custom c LEFT JOIN accounts a ON a.id=c.actor"""


def shape(row):
    # 图标地址带内容摘要，内容变化后浏览器自动取新图。
    url = f"/api/v1/inventory/item-icons/{row['digest']}.png" if row["digest"] else None
    return {**{k: row[k] for k in ("item", "original", "name", "at", "username")}, "icon": url}


@router.get("/item-custom", response_model=list[Custom])
def customs(user: User):
    with connect() as db:
        return [shape(r) for r in db.execute(QUERY + " ORDER BY c.at DESC").fetchall()]


@router.put("/item-custom", response_model=Custom | None)
def customize(body: CustomChange, user: User):
    """显示名和图标都为空时删除该项。icon_png 为 72×72 左右的 PNG 的 base64，最大 64KB。"""
    admin(user)
    icon = None
    if body.icon_png:
        try:
            icon = base64.b64decode(body.icon_png, validate=True)
        except ValueError:
            raise HTTPException(422, "invalid_icon") from None
        if not icon.startswith(PNG) or len(icon) > 65536:
            raise HTTPException(422, "invalid_icon")
    with connect() as db:
        key = db.execute("SELECT item_key(%s) AS k", (body.original,)).fetchone()["k"]
        db.execute(
            """INSERT INTO item_custom(item,original,name,icon,actor) VALUES(%s,%s,%s,%s,%s)
               ON CONFLICT(item) DO UPDATE SET original=excluded.original,name=excluded.name,
               icon=CASE WHEN %s THEN NULL ELSE coalesce(excluded.icon,item_custom.icon) END,
               actor=excluded.actor,at=now()""",
            (key, body.original, body.name.strip(), icon, user["id"], body.clear_icon),
        )
        db.execute("DELETE FROM item_custom WHERE item=%s AND name='' AND icon IS NULL", (key,))
        row = db.execute(QUERY + " WHERE c.item=%s", (key,)).fetchone()
        return shape(row) if row else None


@router.get("/item-icons/{digest}.png")
def item_icon(digest: str):
    """img 标签无法携带登录令牌，图标按内容摘要公开读取，不含业务数据。"""
    if len(digest) != 32 or any(c not in "0123456789abcdef" for c in digest):
        raise HTTPException(404, "icon_missing")
    with connect() as db:
        row = db.execute(
            "SELECT icon FROM item_custom WHERE icon IS NOT NULL AND md5(icon)=%s LIMIT 1",
            (digest,),
        ).fetchone()
    if not row or hashlib.md5(bytes(row["icon"])).hexdigest() != digest:
        raise HTTPException(404, "icon_missing")
    return Response(
        bytes(row["icon"]),
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
