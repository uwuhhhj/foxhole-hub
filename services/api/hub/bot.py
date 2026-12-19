"""群聊机器人：只读的后勤摘要和管理员签发的机器人令牌。

摘要的算法与网页 apps/inventory/board-data.js 的 load() 和 recalc() 一致：
已启用模板的需求合计，减去前线、中转、后勤仓库的库存得出缺货；
前线需求减去前线库存得出前线缺口，先从中转补，再从后勤补。
「其他」仓库不抵扣缺口。网页里个人取消勾选的仓库只影响本人页面，这里全部计入。
"""

import hashlib
import importlib.util
import json
import re
import secrets
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, BaseModel, StringConstraints

from .auth import User, admin, current, digest, principal
from .board import LAYERS, ORDER, evaluate
from .db import connect
from .inventory import Input
from .logistics import PRIORITIES

router = APIRouter(prefix="/bot", tags=["bot"])
BOT_PREFIX = "fhb_"
LIMIT = 10
GAME = Path(__file__).resolve().parents[3] / "packages/game-data"


@cache
def game():
    """物品归一化、物品表、工厂配方和生产路线。只在第一次请求时读取。"""
    spec = importlib.util.spec_from_file_location("hub_game_normalize", GAME / "normalize.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    read = lambda name: json.loads((GAME / name).read_text("utf8"))
    recipes = read("recipes.json")["items"]
    return {
        "norm": module,
        "items": module.ItemNormalizer(read("aliases.json")),
        "table": read("items.json"),
        "recipes": {r["item_id"]: r for r in recipes},
        "routes": read("production.json").get("routes", {}),
    }


ZONES = {"前线": "front", "中转": "transit", "后勤": "rear"}
CATS = {
    "Resource", "SmallArms", "Uniforms", "HeavyArms", "HeavyAmmo", "FieldGun", "Packed",
    "PackedStructures", "Utility", "Medical", "Vehicles", "Modified", "Structures", "Aircraft",
    "Other",
}  # fmt: skip
BULKY = {"FieldGun", "Vehicles", "Modified", "Structures", "Aircraft"}
REFINED = {"Cloth", "Wood", "Explosive", "HeavyExplosive"}
# 与网页 baseOf 的型号表相同。空字符串表示改装载具但没有底车，None 表示不是改装载具。
BASES = [
    (r"^ArmoredCar", "ArmoredCarC"), (r"^HalfTrack", "HalfTrackC"),
    (r"^LightTank(Flame|Mobility|Offensive)C", "LightTankC"), (r"^MediumTank2TwinC", "MediumTank2C"),
    (r"^MediumTank(Large|Offensive)C", "MediumTankC"), (r"^Motorcycle", "MotorcycleC"),
    (r"^ScoutVehicle", "ScoutVehicleMobilityC"), (r"^Tankette", "TanketteC"),
    (r"^Truck(Mobility|Multi|Offensive)C", "TruckC"), (r"^AmbulanceFlameC", "AmbulanceC"),
    (r"^LandingCraftOffensiveC", "LandingCraftC"), (r"^MortarTankC", ""),
]  # fmt: skip
# 与网页 iconOf 相同：迫击炮弹用本地图标，其余取物品表的图标。路径相对站点根目录。
LOCAL_ICONS = {"MortarAmmo": "Mortar_Shell", "MortarAmmoFL": "Mortar_Shell_Flare",
               "MortarAmmoSH": "Mortar_Shell_Shrapnel"}  # fmt: skip
CRATE = re.compile(r"[（(](?:箱装|crate)[）)]\s*$", re.IGNORECASE)


def base_of(g, iid):
    if iid in g["recipes"]:
        return None
    routes = g["routes"].get(iid)
    if isinstance(routes, list):
        found = next((v for r in routes for v in r["inputs"] if v.get("base")), None)
        return found and found.get("item_id")
    return next((b for pattern, b in BASES if re.search(pattern, iid)), None)


def category(g, iid):
    info = g["table"].get(iid)
    if info:
        c = info["category"]
    elif re.search("uniform", iid, re.IGNORECASE):
        c = "Uniforms"
    elif re.search(r"boat|submarine|tank|truck|car\b|vehicle", iid, re.IGNORECASE):
        c = "Vehicles"
    else:
        c = "Other"
    if re.search(r"^(Large)?Field|^Emplaced", iid):
        c = "FieldGun"
    elif re.search(r"^Aircraft(?!Ammo)|^Tulka", iid):
        c = "Aircraft"
    elif base_of(g, iid) is not None:
        c = "Modified"
    return c if c in CATS else "Other"


def source(g, iid):
    if base_of(g, iid) is not None:
        return "改装"
    if iid in REFINED:
        return "精炼厂"
    recipe = g["recipes"].get(iid)
    if not recipe:
        return "其他来源"
    return "大工厂" if "mpf" in recipe["craftLocation"] else "普通工厂"


def key_of(g, name):
    """网页 keyOf：已知物品用 id，否则用去掉箱装后缀的规范名。"""
    iid = g["items"].item_id(name)
    if iid:
        return iid
    return CRATE.sub("", g["items"].canon_item_name(str(name or "").strip())).strip()


class Shortage(BaseModel):
    item: str
    name: str
    icon: str | None
    unit: Literal["箱", "件"]
    prio: int
    source: str
    need: int
    have: int
    short: int


class Haul(BaseModel):
    item: str
    name: str
    icon: str | None
    unit: Literal["箱", "件"]
    prio: int
    front_need: int
    front: int
    ship: int
    from_transit: int
    from_rear: int
    missing: int


class Logistics(BaseModel):
    generated_at: AwareDatetime
    war_day: int | None
    templates: list[str]
    make: list[Shortage]
    ship: list[Haul]
    digest: str


def compute():
    g = game()
    with connect() as db:
        houses = db.execute(
            """SELECT w.id,l.tier FROM warehouses w JOIN locations l ON l.id=w.location_id
               WHERE w.status IN ('active','paused')"""
        ).fetchall()
        stock = db.execute(
            """SELECT w.id AS warehouse_id,r->>'name' AS name,(r->>'qty')::bigint AS qty
               FROM warehouses w,jsonb_array_elements(w.sections) s,jsonb_array_elements(s->'rows') r
               WHERE w.status IN ('active','paused') AND (r->>'qty')::bigint>0"""
        ).fetchall()
        levels = db.execute(PRIORITIES).fetchall()
        layers = evaluate(db.execute(LAYERS + ORDER).fetchall())
        custom = db.execute(
            """SELECT item,original,name,CASE WHEN icon IS NULL THEN NULL ELSE md5(icon) END AS digest
               FROM item_custom"""
        ).fetchall()
    zone = {w["id"]: ZONES.get(w["tier"], "other") for w in houses}

    # 每个物品在各区的箱装和散装数。
    crates, loose = {}, {}
    for r in stock:
        iid = key_of(g, r["name"])
        bucket = crates if g["norm"].is_crate_name(r["name"]) else loose
        z = bucket.setdefault(iid, {})
        z[zone[r["warehouse_id"]]] = z.get(zone[r["warehouse_id"]], 0) + r["qty"]

    priority = {}
    for p in levels:
        iid = key_of(g, p["item"])
        priority[iid] = min(priority.get(iid, 9), p["level"])
    on = [x for x in layers if x["enabled"]]
    need = {}
    for layer in on:
        values = {
            v["item"]: (
                v["need"],
                v["front"],
                priority.get(v["item"], 0) if layer["base"] else v["prio"],
            )
            for v in layer["items"]
        }
        if layer["base"]:
            for iid, level in priority.items():
                values.setdefault(iid, (0, 0, level))
        for iid, (n, f, level) in values.items():
            s = need.get(iid, (0, 0, 0))
            need[iid] = (s[0] + n, s[1] + f, min(s[2] or 9, level or 9) % 9)

    names, icons = {}, {}
    for c in custom:
        key = key_of(g, c["original"] or c["item"])
        if c["name"]:
            names[key] = c["name"]
        if c["digest"]:
            icons[key] = f"/api/v1/inventory/item-icons/{c['digest']}.png"

    make, ship = [], []
    for iid, (total_need, front_need, level) in need.items():
        cat = category(g, iid)
        big = cat in BULKY
        per = (g["recipes"].get(iid) or {}).get("numberProduced") or 3

        def count(z, iid=iid, cat=cat, big=big, per=per):
            c, u = crates.get(iid, {}).get(z, 0), loose.get(iid, {}).get(z, 0)
            return c * per + u if big else c + u if cat == "Other" else c

        front, transit, rear = count("front"), count("transit"), count("rear")
        have = front + transit + rear
        info = g["table"].get(iid)
        name = names.get(iid) or (info["names"]["display"] if info else iid)
        unit = "件" if big or cat == "Other" else "箱"
        icon = icons.get(iid) or (
            f"/game/calcicons/items/{LOCAL_ICONS[iid]}.png" if iid in LOCAL_ICONS
            else "/game/" + info["icon"] if info and info.get("icon") else None
        )  # fmt: skip
        if total_need and have < total_need:
            make.append(
                {"item": iid, "name": name, "icon": icon, "unit": unit, "prio": level, "source": source(g, iid),
                 "need": total_need, "have": have, "short": total_need - have}
            )  # fmt: skip
        gap = max(0, front_need - front)
        if gap:
            moved = min(gap, transit + rear)
            near = min(moved, transit)
            ship.append(
                {"item": iid, "name": name, "icon": icon, "unit": unit, "prio": level, "front_need": front_need,
                 "front": front, "ship": moved, "from_transit": near, "from_rear": moved - near,
                 "missing": gap - moved}
            )  # fmt: skip
    # 一级最先，普通在最后；同级缺得多的在前。
    rank = lambda x: x["prio"] or 9
    make.sort(key=lambda x: (rank(x), -x["short"], x["name"]))
    ship.sort(key=lambda x: (rank(x), -x["ship"], -x["missing"], x["name"]))
    signature = json.dumps(
        [
            [(x["item"], x["short"]) for x in make],
            [(x["item"], x["ship"], x["missing"]) for x in ship],
        ]
    )
    return {
        "generated_at": datetime.now(UTC),
        "war_day": next((x["war_day"] for x in layers if x["war_day"] is not None), None),
        "templates": [x["name"] for x in on],
        "make": make,
        "ship": ship,
        "digest": hashlib.sha256(signature.encode()).hexdigest()[:16],
    }


def reader(auth: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]):
    """机器人令牌只能读取后勤摘要；网页会话也可以读取，便于核对。"""
    if not auth.credentials.startswith(BOT_PREFIX):
        return current(principal(auth))
    with connect() as db:
        row = db.execute(
            "SELECT id FROM bot_tokens WHERE digest=%s AND revoked_at IS NULL",
            (digest(auth.credentials),),
        ).fetchone()
        if not row:
            raise HTTPException(401, "bot_token_invalid")
        db.execute(
            """UPDATE bot_tokens SET last_used_at=now() WHERE id=%s
   AND (last_used_at IS NULL OR last_used_at<now()-interval '1 minute')""",
            (row["id"],),
        )
    return None


@router.get("/logistics", response_model=Logistics)
def logistics(_: Annotated[dict | None, Depends(reader)]):
    """缺货（make）和待运前线（ship）。普通物品按箱计，大件和未收录物品按件计。
    digest 只随缺货和待运数量变化，可用于判断是否需要推送。"""
    return compute()


class TokenName(Input):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class BotToken(BaseModel):
    id: str
    name: str
    username: str | None
    created_at: AwareDatetime
    last_used_at: AwareDatetime | None


class NewBotToken(BotToken):
    token: str


QUERY = """SELECT t.id::text AS id,t.name,a.username,t.created_at,t.last_used_at FROM bot_tokens t
 LEFT JOIN accounts a ON a.id=t.created_by WHERE t.revoked_at IS NULL """


@router.post("/tokens", response_model=NewBotToken, status_code=201)
def create(body: TokenName, user: User, response: Response):
    admin(user)
    token = BOT_PREFIX + secrets.token_urlsafe(32)
    with connect() as db:
        # 应用角色没有锁表权限，用事务级咨询锁串行化，避免并发创建越过上限。
        db.execute("SELECT pg_advisory_xact_lock(4207019)")
        live = "SELECT count(*) AS n FROM bot_tokens WHERE revoked_at IS NULL"
        if db.execute(live).fetchone()["n"] >= LIMIT:
            raise HTTPException(409, "too_many_bot_tokens")
        new_id = db.execute(
            "INSERT INTO bot_tokens(name,digest,created_by) VALUES(%s,%s,%s) RETURNING id",
            (body.name, digest(token), user["id"]),
        ).fetchone()["id"]
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'bot:create')",
            (user["id"], user["id"]),
        )
        row = db.execute(QUERY + "AND t.id=%s", (new_id,)).fetchone()
    response.headers["Cache-Control"] = "no-store"
    return {**row, "token": token}


@router.get("/tokens", response_model=list[BotToken])
def tokens(user: User):
    admin(user)
    with connect() as db:
        return db.execute(QUERY + "ORDER BY t.created_at").fetchall()


@router.delete("/tokens/{token_id}", status_code=204)
def revoke(token_id: str, user: User):
    admin(user)
    with connect() as db:
        if not db.execute(
            "UPDATE bot_tokens SET revoked_at=now() WHERE id::text=%s AND revoked_at IS NULL",
            (token_id,),
        ).rowcount:
            raise HTTPException(404, "bot_token_missing")
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'bot:revoke')",
            (user["id"], user["id"]),
        )
