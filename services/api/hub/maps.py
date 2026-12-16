"""地区图上的建筑位置。数据来自官方 War API，存库缓存，接口不可用时返回上次的数据。"""

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Literal

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel

from .auth import User
from .db import connect

router = APIRouter(prefix="/maps", tags=["maps"])
WAR_API = "https://war-service-live.foxholeservices.com/api"
KINDS = {17: "refinery", 33: "depot", 34: "factory", 51: "mpf", 52: "seaport"}
FRESH_SECONDS = 600
RETRY_SECONDS = 60
# 读取失败后一段时间内直接用缓存，避免每次打开都等到超时。
failed: dict[str, float] = {}


class Structure(BaseModel):
    kind: Literal["refinery", "depot", "factory", "mpf", "seaport"]
    team: Literal["NONE", "WARDENS", "COLONIALS"]
    x: float
    y: float


class Structures(BaseModel):
    hex: str
    at: AwareDatetime
    stale: bool
    items: list[Structure]


def fetch(hex_id):
    base = os.getenv("HUB_WAR_API", WAR_API)
    with urllib.request.urlopen(
        f"{base}/worldconquest/maps/{hex_id}/dynamic/public", timeout=6
    ) as r:
        found = json.load(r)["mapItems"]
    return [
        Structure(kind=KINDS[i["iconType"]], team=i["teamId"], x=i["x"], y=i["y"]).model_dump()
        for i in found
        if i["iconType"] in KINDS
    ]


@router.get("/{hex_id}/structures", response_model=Structures)
def structures(hex_id: str, user: User):
    """hex_id 为官方地区代号，例如 TerminusHex。坐标为 0 到 1，原点在左上角。"""
    if not re.fullmatch(r"[A-Za-z]{3,40}", hex_id):
        raise HTTPException(404, "map_missing")
    query = """SELECT hex,items,at,at<now()-make_interval(secs=>%s) AS stale
               FROM map_structures WHERE hex=%s"""
    with connect() as db:
        saved = db.execute(query, (FRESH_SECONDS, hex_id)).fetchone()
    if saved and not saved["stale"]:
        return saved
    if time.monotonic() < failed.get(hex_id, 0):
        found = None
    else:
        try:
            # 读取外部接口时不占用数据库连接。
            found = fetch(hex_id)
            failed.pop(hex_id, None)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise HTTPException(404, "map_missing") from None
            found = None
        except (OSError, ValueError, KeyError, TypeError):
            found = None
        if found is None:
            failed[hex_id] = time.monotonic() + RETRY_SECONDS
    if found is None:
        if saved:
            return saved
        raise HTTPException(503, "map_unavailable")
    with connect() as db:
        db.execute(
            """INSERT INTO map_structures(hex,items) VALUES(%s,%s)
               ON CONFLICT(hex) DO UPDATE SET items=excluded.items,at=now()""",
            (hex_id, Jsonb(found)),
        )
        return db.execute(query, (FRESH_SECONDS, hex_id)).fetchone()
