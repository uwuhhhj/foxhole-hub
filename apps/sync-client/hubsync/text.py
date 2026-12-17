"""存档仓库到「游戏原样」库存文本的转换。移植自旧版 stock_text.py 与 game_format.py。

物品映射、城镇坐标和游戏模板来自 packages/game-data/sync，打包时一并带上。
"""

import hashlib
import json
import os
import sys
from datetime import UTC, datetime, timedelta, timezone
from functools import cache
from pathlib import Path

CRATE = " (箱装)"
# 存档里的建筑类型代码到游戏中文名。与旧工具一致，保证仓库身份不变。
TYPE_ZH = {
    "Seaport": "海港",
    "StorageFacility": "仓库",
    "TownBase": "城镇中心",
    "GarrisonStation": "要塞",
    "Keep": "城堡",
    "RelicBase": "遗迹基地",
    "FortBase": "堡垒基地",
    "ForwardBase1": "前线基地",
    "BorderBase": "边境基地",
    "Hospital": "医院",
    "Refinery": "精炼厂",
    "MaintenanceTunnel": "维护隧道",
    "FacilityFactorySmallArms": "轻武器工厂",
    "FacilityModificationCenter": "改装中心",
    "FacilityTransfer": "转运设施",
    "FacilityVehicleFactory": "载具工厂",
    "AircraftDepot": "飞机库",
}


def data_dir() -> Path:
    """游戏数据目录：环境变量覆盖 > PyInstaller 解压目录 > 仓库内 packages/game-data。"""
    if os.environ.get("HUBSYNC_DATA"):
        return Path(os.environ["HUBSYNC_DATA"])
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle) / "game-data"
    return Path(__file__).resolve().parents[3] / "packages" / "game-data"


def _load(name):
    return json.loads((data_dir() / "sync" / name).read_text("utf-8"))


@cache
def item_map() -> dict:
    return _load("item_map.json")


@cache
def template() -> list:
    return _load("game_template.json")


@cache
def towns() -> list:
    out = []
    for hexname, value in _load("map_towns.json").items():
        for t in value.get("towns") or []:
            if t.get("x") is not None and t.get("y") is not None:
                out.append((hexname, t["text"], float(t["x"]), float(t["y"])))
    return out


def nearest_town(hexname, x, y):
    """同区域内曼哈顿距离最近的城镇标签；区域对不上时放宽到全图。"""
    if x is None or y is None:
        return None
    candidates = [t for t in towns() if t[0] == hexname] or towns()
    if not candidates:
        return None
    return min(candidates, key=lambda t: abs(t[2] - x) + abs(t[3] - y))[1]


def is_public(sp) -> bool:
    """公共仓库 = 存档里没有命名的库存。"""
    return not (sp.get("name") or "").strip()


def observed_at(sp) -> datetime | None:
    """存档记录的采集时间（UTC）。没有时返回 None，绝不以当前时间代替。"""
    raw = sp.get("timestamp")
    if not raw:
        return None
    try:
        value = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _coord(v):
    return (f"{v:.7f}").rstrip("0").rstrip(".") if v is not None else "0"


def access_of(sp) -> str:
    # 存档只能读出是否储备库存。带名字的非储备库存无法区分私有与公共。
    if sp.get("is_reserve"):
        return "Reserve"
    return "Public" if is_public(sp) else "Private"


def identity(sp) -> dict:
    hexname = sp.get("hex") or ""
    region = hexname.removesuffix("Hex") if hexname.endswith("Hex") else hexname
    coords = sp.get("coords") or {}
    x, y = coords.get("x"), coords.get("y")
    stype = sp.get("type") or ""
    structure = TYPE_ZH.get(stype, stype) or "仓库"
    name = (sp.get("name") or "").strip()
    town = nearest_town(hexname, x, y)
    return {
        "region": region or "未知地区",
        "town": town or name or region or "未知据点",
        "town_unknown": town is None,
        "structure": structure,
        "name": name,
        "access": access_of(sp),
        "x": x,
        "y": y,
    }


def header(sp, local_tz=None) -> str:
    """游戏原样表头，附权限段：区域 - 城镇 - 建筑[ - 库存名] - 权限 - X: .. Y: ..,GMT+1 时间。"""
    ident = identity(sp)
    seg = ident["structure"] + (" - " + ident["name"] if ident["name"] else "")
    when = observed_at(sp)
    clock = (
        when.astimezone(local_tz or timezone(timedelta(hours=1))).strftime(",%Y.%m.%d-%H.%M.%S")
        if when
        else ""
    )
    return "{} - {} - {} - {} - X: {} Y: {}{}".format(
        ident["region"],
        ident["town"],
        seg,
        ident["access"],
        _coord(ident["x"]),
        _coord(ident["y"]),
        clock,
    )


def _quantities(sp):
    have = {}
    for it in sp.get("items") or []:
        qty = int(it.get("quantity") or 0)
        if qty < 0:
            continue
        key = (it.get("code") or "", bool(it.get("crated")))
        have[key] = have.get(key, 0) + qty
    return have


def display_name(code, crated):
    info = item_map().get(code) or {}
    name = info.get("zh") or info.get("catalog_zh") or info.get("en") or code
    if code in ("FortConstructionPart", "FortStructurePart"):
        name = info.get("en") or code
    return name + (CRATE if crated else "")


def body(sp) -> tuple[list[list[tuple[str, int]]], list[str]]:
    """按模板输出全部物品（含 0），分段与游戏一致；模板未覆盖的有货物品补一段。

    返回 (分段行列表, 模板未覆盖的物品代码)。
    """
    have = _quantities(sp)
    groups, last = [], None
    covered = set()
    for entry in template():
        if entry["seg"] != last:
            groups.append([])
            last = entry["seg"]
        code = entry.get("code")
        if code:
            covered.add((code, bool(entry["crated"])))
        qty = have.get((code, bool(entry["crated"])), 0) if code else 0
        groups[-1].append((entry["name"] + (CRATE if entry["crated"] else ""), qty))
    extra = [(k, q) for k, q in have.items() if q > 0 and k not in covered]
    if extra:
        groups.append([(display_name(code, crated), q) for (code, crated), q in extra])
    return groups, sorted({code for (code, _), _ in extra})


def game_text(sp, local_tz=None) -> str:
    groups, _ = body(sp)
    lines = [header(sp, local_tz)]
    for i, rows in enumerate(groups):
        if i:
            lines.append("")
        lines.extend(f"{name},{qty}" for name, qty in rows)
    return "\n".join(lines)


def total(sp) -> int:
    return sum(q for q in _quantities(sp).values())


def pile_key(sp) -> str:
    """与 fs_sav.stockpile_key 相同口径：类型:区域:坐标:名称。"""
    coords = sp.get("coords") or {}
    x, y = coords.get("x"), coords.get("y")
    pos = f"{x:.4f},{y:.4f}" if x is not None and y is not None else "0,0"
    return "{}:{}:{}:{}".format(
        sp.get("type") or "Undefined",
        sp.get("hex") or "",
        pos,
        sp.get("name") or "",
    )


def signature(sp) -> str:
    """仓库内容指纹：采集时间 + 全部数量。用于判断是否需要再次上传。"""
    data = json.dumps(
        [sp.get("timestamp"), sorted((c, cr, q) for (c, cr), q in _quantities(sp).items())],
        ensure_ascii=False,
    )
    return hashlib.sha256(data.encode()).hexdigest()


def label(sp) -> str:
    ident = identity(sp)
    name = ident["name"] or "公共库存"
    return "{} / {} · {} · {}".format(ident["region"], ident["town"], ident["structure"], name)
