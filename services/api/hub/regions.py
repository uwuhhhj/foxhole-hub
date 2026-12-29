"""Match known game Hex IDs and their historical display names; leave custom regions alone."""

import json
import re
import unicodedata
from pathlib import Path

from fastapi import HTTPException

DATA = json.loads(
    (Path(__file__).resolve().parents[3] / "packages/game-data/regions.json").read_text("utf8")
)


def compact(name):
    key = "".join(c for c in unicodedata.normalize("NFD", name) if not unicodedata.combining(c))
    return re.sub(r"[\s'’–—-]", "", key.lower())


def canonical(name):
    key = compact(name).removeprefix("the")
    return DATA["loose"].get(key, name)


def town_index():
    towns = json.loads(
        (Path(__file__).resolve().parents[3] / "packages/game-data/sync/map_towns.json").read_text(
            "utf8"
        )
    )
    result = {}
    for code, region in DATA["names"].items():
        for item in towns[code]["towns"]:
            name = item["text"]
            key = region, compact(name)
            if result.setdefault(key, name) != name:
                result[key] = None
    return result


TOWNS = town_index()
BUILDINGS = {compact(k): v for k, v in DATA["structures"].items()}
# 游戏中文界面叫「储备站」。1.2.2 及更早的同步工具把它误写成「仓库」，继续兼容。
BUILDINGS["仓库"] = BUILDINGS["storagefacility"]


def place(region, town, structure):
    region = canonical(region)
    return (
        region,
        TOWNS.get((region, compact(town))) or town,
        BUILDINGS.get(compact(structure), structure),
    )


def identity(region, town, structure):
    return tuple(field.lower() for field in place(region, town, structure))


def match_location(db, region, town, structure, *, lock=False, exclude=None):
    # Serialize the lookup and insert even when the location does not exist yet.
    if lock:
        db.execute("SELECT pg_advisory_xact_lock(4207003)")
    target = identity(region, town, structure)
    rows = db.execute("SELECT id,region,town,structure FROM locations").fetchall()
    matches = [
        r
        for r in rows
        if r["id"] != exclude and identity(r["region"], r["town"], r["structure"]) == target
    ]
    if len(matches) > 1:
        raise HTTPException(409, "ambiguous_location")
    if matches and lock:
        return db.execute(
            "SELECT id FROM locations WHERE id=%s FOR UPDATE", (matches[0]["id"],)
        ).fetchone()
    return matches[0] if matches else None
