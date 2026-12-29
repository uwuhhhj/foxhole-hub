"""Regenerate packages/game-data from the legacy logistics site.

Usage:
    python scripts/import_game_data.py <old_project_dir> [--date YYYY-MM-DD] [--allow-count-change]

Only standard library. Output is deterministic: sorted keys, UTF-8, LF, trailing newline.
Hand-written files in the package (README.md, normalize.js, normalize.py) are left untouched
but are included in the manifest content hash.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "packages" / "game-data"

# Exact counts of the legacy snapshot. A mismatch fails loudly (use --allow-count-change on purpose).
EXPECTED = {
    "ITEM_DATA": 696,
    "ITEM_ICONS": 526,
    "icon_files": 366,
    "VALID_ITEM_NAMES": 460,
    "CALC_ITEMS": 214,
    "CATS": 10,
    "COMBAT_VEHICLE_CODES": 85,
    "REGION_NAMES": 53,
    "calcicon_files": 23,
}
APPROX = {"ITEM_NAME": (370, 390), "EN_DICT": (850, 950)}

# foxholelogi-style recipe names that do not match any item alias (typos / older names) -> item id.
RECIPE_NAME_FIXES = {
    ".44": "RevolverAmmo",
    "No. 2B Hawthorne": "RifleShortW",
    '"The Pitch Gun" mc. V': "SMGC",
    "9mm SMG": "SMGAmmo",
    "135 Neville Anti-Tank Rifle": "ATRifleW",
    "Mortar Flare Shell": "MortarAmmoFL",
    "Mortar Shrapnel Shell": "MortarAmmoSH",
    "R.P.G Shell": "RpgAmmo",
    "Shatter Missle": "DemolitionRocketAmmo",
    "E6881-B Hullbreaker Mine": "SurfaceWaterMine",
    "Naval Bouy": "WaterWallMaterials",
    "Leary Snare Trap 127": "EmplacedInfantryW",
    "AA-2 Battering Ram": "FieldATC",
    'H5 "Hatchet"': "LightTankC",
    "BMS - Universal Assemly Rig": "Construction",
    'RR-3 "Stolon" Tanker.': "TruckLiquidC",
}

STRUCTURES = {
    "Seaport": "海港",
    "StorageFacility": "储备站",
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
    "StorageDepot": "储备站",
    "FortBaseT1": "堡垒基地",
    "FortBaseT2": "堡垒基地",
    "FortBaseT3": "堡垒基地",
}

GENERATED_FILES = [
    "items.json",
    "aliases.json",
    "categories.json",
    "classification.json",
    "regions.json",
    "recipes.json",
    "valid_names.json",
    "manifest.json",
]
GENERATED_DIRS = ["icons", "calcicons", "sync"]
# 旧数据没有图标、但 calcicons 里有对应图片的物品。86K-c「Ranseur」是同一底盘的双管型，没有单独图标，先用「Bardiche」的。
LOCAL_ITEM_ICONS = {
    "MediumTank2C": "calcicons/items/86K_a_Bardiche.png",
    "MediumTank2TwinC": "calcicons/items/86K_a_Bardiche.png",
}
HAND_WRITTEN = ["README.md", "normalize.js", "normalize.py"]


def die(msg: str) -> None:
    print("error: " + msg, file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------- JS literal parser
NUM_RE = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
IDENT_RE = re.compile(r"[A-Za-z_$][\w$]*")
KEY_RE = re.compile(r"[\w$]+")


class JSParser:
    """Parses JS object/array literals: quoted or bare keys, ' or " strings, trailing commas, comments."""

    def __init__(self, text: str, pos: int = 0):
        self.t = text
        self.i = pos
        self.dupes: list[str] = []

    def err(self, msg: str):
        line = self.t.count("\n", 0, self.i) + 1
        raise ValueError(f"{msg} at line {line}: {self.t[self.i : self.i + 40]!r}")

    def ws(self):
        t = self.t
        while self.i < len(t):
            c = t[self.i]
            if c in " \t\r\n﻿":
                self.i += 1
            elif t.startswith("//", self.i):
                j = t.find("\n", self.i)
                self.i = len(t) if j < 0 else j + 1
            elif t.startswith("/*", self.i):
                j = t.find("*/", self.i + 2)
                if j < 0:
                    self.err("unterminated comment")
                self.i = j + 2
            else:
                break

    def value(self):
        self.ws()
        c = self.t[self.i]
        if c == "{":
            return self.obj()
        if c == "[":
            return self.arr()
        if c in "\"'":
            return self.string()
        m = NUM_RE.match(self.t, self.i)
        if m:
            self.i = m.end()
            s = m.group()
            return float(s) if any(ch in s for ch in ".eE") else int(s)
        m = IDENT_RE.match(self.t, self.i)
        if m and m.group() in ("true", "false", "null"):
            self.i = m.end()
            return {"true": True, "false": False, "null": None}[m.group()]
        self.err("unexpected token")

    def string(self) -> str:
        t = self.t
        q = t[self.i]
        self.i += 1
        out = []
        simple = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
        while True:
            if self.i >= len(t):
                self.err("unterminated string")
            c = t[self.i]
            if c == q:
                self.i += 1
                return "".join(out)
            if c == "\n":
                self.err("newline in string")
            if c == "\\":
                e = t[self.i + 1]
                self.i += 2
                if e in simple:
                    out.append(simple[e])
                elif e == "x":
                    out.append(chr(int(t[self.i : self.i + 2], 16)))
                    self.i += 2
                elif e == "u":
                    if t[self.i] == "{":
                        j = t.index("}", self.i)
                        out.append(chr(int(t[self.i + 1 : j], 16)))
                        self.i = j + 1
                    else:
                        out.append(chr(int(t[self.i : self.i + 4], 16)))
                        self.i += 4
                elif e == "\n":
                    pass
                else:
                    out.append(e)
            else:
                out.append(c)
                self.i += 1

    def key(self) -> str:
        self.ws()
        if self.t[self.i] in "\"'":
            return self.string()
        m = KEY_RE.match(self.t, self.i)
        if not m:
            self.err("bad key")
        self.i = m.end()
        return m.group()

    def obj(self) -> dict:
        self.i += 1
        d: dict = {}
        while True:
            self.ws()
            if self.t[self.i] == "}":
                self.i += 1
                return d
            k = self.key()
            self.ws()
            if self.t[self.i] != ":":
                self.err("expected ':'")
            self.i += 1
            v = self.value()
            if k in d:
                self.dupes.append(k)
            d[k] = v
            self.ws()
            if self.t[self.i] == ",":
                self.i += 1
            elif self.t[self.i] != "}":
                self.err("expected ',' or '}'")

    def arr(self) -> list:
        self.i += 1
        a: list = []
        while True:
            self.ws()
            if self.t[self.i] == "]":
                self.i += 1
                return a
            a.append(self.value())
            self.ws()
            if self.t[self.i] == ",":
                self.i += 1
            elif self.t[self.i] != "]":
                self.err("expected ',' or ']'")


DUPES: dict[str, list[str]] = {}


def js_const(text: str, name: str, prefix: str = ""):
    m = re.search(
        r"\b(?:const|let|var)\s+" + re.escape(name) + r"\s*=\s*" + re.escape(prefix), text
    )
    if not m:
        die(f"declaration {name} not found")
    p = JSParser(text, m.end())
    v = p.value()
    if p.dupes:
        DUPES[name] = p.dupes
    return v


def js_key_order(d: dict) -> list[str]:
    """Order of Object.keys(): integer-like keys ascending first, then insertion order."""
    ints = sorted(
        (k for k in d if re.fullmatch(r"0|[1-9]\d{0,9}", k) and int(k) < 2**32 - 1), key=int
    )
    return ints + [k for k in d if k not in ints]


# ---------------------------------------------------------------- legacy normalization (exact port)
SUFFIX_RE = re.compile(r"[（(](?:箱装|crate)[）)]\s*$", re.IGNORECASE)
CJK_RE = re.compile(r"[一-龥]")


def fold(s: str) -> str:
    return s.lower().replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")


def norm_item_name(name) -> str:
    return fold(SUFFIX_RE.sub("", str(name or ""), count=1).strip())


def region_loose(s) -> str:
    t = "".join(ch for ch in unicodedata.normalize("NFD", str(s)) if not 0x300 <= ord(ch) <= 0x36F)
    t = re.sub(r"[\s'’\-–—]", "", t.lower())
    return re.sub(r"^the", "", t)


# ---------------------------------------------------------------- output helpers
def compact(v) -> str:
    return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def render(v, depth: int, indent: int = 0) -> str:
    """Expand containers up to `depth` levels (one entry per line); deeper values compact."""
    pad = " " * (indent + 1)
    if depth <= 0 or not isinstance(v, (dict, list)) or not v:
        return compact(v)
    if isinstance(v, dict):
        rows = [
            pad + json.dumps(k, ensure_ascii=False) + ":" + render(v[k], depth - 1, indent + 1)
            for k in sorted(v)
        ]
        return "{\n" + ",\n".join(rows) + "\n" + " " * indent + "}"
    rows = [pad + render(x, depth - 1, indent + 1) for x in v]
    return "[\n" + ",\n".join(rows) + "\n" + " " * indent + "]"


def write_json(rel: str, v, depth: int = 1) -> None:
    path = OUT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((render(v, depth) + "\n").encode("utf-8"))


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def dir_digest(entries: dict, prefix: str) -> str:
    rows = "".join(
        f"{k}\t{v['sha256']}\n" for k, v in sorted(entries.items()) if k.startswith(prefix)
    )
    return hashlib.sha256(rows.encode()).hexdigest()


# ---------------------------------------------------------------- main
def split_fort_parts(items, aliases, display, template, item_map):
    # The legacy Chinese label has two meanings. Keep it unresolved in old records.
    legacy = items["建筑部件"]
    legacy["aliases"] = ["建筑部件"]
    for code in ("FortConstructionPart", "FortStructurePart"):
        name = item_map[code]["en"]
        key = norm_item_name(name)
        aliases[key] = code
        display[key] = name
        items[code] = {
            **legacy,
            "id": code,
            "code": code,
            "code_source": "game_template",
            "aliases": [key],
            "names": {"display": name, "en": name},
        }
        item_map[code]["zh"] = None
        for row in template:
            if row["code"] == code:
                row["name"] = name


# Official Foxhole Wiki, Codenames. Preserve old public IDs used by demand layers.
WIKI_CODES = {
    'The P-A-C "Bastard" Burst Launcher': "ATRPGUtilityW",
    "White Arrow": "ATRocketAmmo",
    "Manticore Mortar": "MortarAT",
    "White Ember Bomblet": "MortarAmmoAT",
    "Bolt of Zeus": "ATRPGShortC",
    "Cloud Tooth Rocket": "AircraftRocketAmmo",
    "921 Ogre Rocket": "BattleTankAAAmmo",
    "Medicus Apron": "ArmourMedicUniformC",
    "Physic’s Cuirass": "ArmourMedicUniformW",
    "BMS - Stone Camel": "FlatbedTruckConcrete",
    "Type F - “Abyss Trawler”": "LightBoatSonarC",
    "Rinnspeir Reefward Patrol Boat": "LightBoatSonarW",
    "Kb-12 “Oracle”": "Motorcycle2IntelC",
    "Faden & Co. Augur Relay Bike": "Motorcycle2IntelW",
    "AF-e “Palaemon”": "SubmarineLightC",
    "Hodari": "SubmarineLightW",
    "Tulka S2 Wyvern": "AircraftRocketW",
    "Daimon eO-1 “Siren”": "AircraftTorpedoC",
}


def complete_inventory(items, aliases, display, icons, valid, template, item_map):
    labels = json.loads(Path(__file__).with_name("item_labels_zh.json").read_text("utf8"))
    for row in template:
        if row["name"] in WIKI_CODES:
            code = WIKI_CODES[row["name"]]
            if row["code"] not in (None, code):
                raise ValueError(f"Conflicting game code for {row['name']}")
            row["code"] = code
            row["code_source"] = "wiki"
    for iid, item in items.items():
        names = item["names"]
        raw = names.get("stock", names["display"])
        if iid in ("FortConstructionPart", "FortStructurePart"):
            item["category"] = "Structures"
        if iid in WIKI_CODES:
            code = WIKI_CODES[iid]
            item.update(code=code, code_source="wiki")
            names["en"] = raw
            item_map[code] = {
                "code": code,
                "en": raw,
                "all": [raw],
                "cat": item["category"],
                "cratable": item["cratable"],
                "large": item["large"],
                "from_catalog": False,
            }
        chinese = labels.get(iid) or names.get("zh") or raw
        if not re.search("[一-龥]", chinese):
            raise ValueError(f"Missing Chinese label: {iid}")
        names["zh"] = chinese
        if not re.search("[一-龥]", raw):
            names["stock"] = raw
            names["display"] = chinese if raw.lower() in chinese.lower() else f"{raw} {chinese}"
        for alias in [names["display"], *([item["code"]] if iid in WIKI_CODES else [])]:
            key = norm_item_name(alias)
            if aliases.setdefault(key, iid) != iid:
                raise ValueError(f"Conflicting display alias: {key}")
            if key not in item["aliases"]:
                item["aliases"].append(key)
                item["aliases"].sort()
            if alias != raw:
                display[key] = raw
            if item["icon"]:
                icons.setdefault(key, item["icon"])
    for name in valid:
        if SUFFIX_RE.search(name):
            iid = aliases.get(norm_item_name(name))
            if iid in items:
                items[iid]["cratable"] = True


def main(prev: dict) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("old_project_dir")
    ap.add_argument(
        "--date", help="manifest date; default keeps previous date if content unchanged, else today"
    )
    ap.add_argument("--allow-count-change", action="store_true")
    args = ap.parse_args()
    src = Path(args.old_project_dir).resolve()
    data_dir = src / "assets" / "js" / "data"
    sync_dir = src / "tools" / "sync"
    if not data_dir.is_dir():
        die(f"{data_dir} not found")

    def read(p: Path) -> str:
        return p.read_text(encoding="utf-8")

    items_js, cats_js, regions_js = (
        read(data_dir / n) for n in ("items.js", "cats.js", "regions.js")
    )
    icons_js, valid_js, calc_js, i18n_js = (
        read(data_dir / n) for n in ("icons.js", "valid_items.js", "calc.js", "i18n.js")
    )
    app_js = read(src / "assets" / "js" / "app.js")  # CALC_CATS / CALC_RES_ICON live here

    ITEM_DATA = js_const(items_js, "ITEM_DATA")
    ITEM_NAME = js_const(items_js, "ITEM_NAME")
    CAT = js_const(cats_js, "CAT")
    CATS = js_const(cats_js, "CATS")
    CAT_LEGACY = js_const(cats_js, "CAT_LEGACY")
    m = re.search(
        r"COMBAT_VEHICLE_CODES\s*=\s*new Set\(\s*\"([^\"]*)\"\.split\(\s*\",\"\s*\)\s*\)", cats_js
    )
    if not m:
        die("COMBAT_VEHICLE_CODES not found")
    COMBAT_CODES = m.group(1).split(",")
    COMBAT_NAMES = js_const(cats_js, "COMBAT_VEHICLE_NAMES", "new Set(")
    FACTION_OVERRIDE = js_const(cats_js, "FACTION_OVERRIDE")
    REGION_NAMES = js_const(regions_js, "REGION_NAMES")
    ITEM_ICONS = js_const(icons_js, "ITEM_ICONS")
    VALID = js_const(valid_js, "VALID_ITEM_NAMES")
    CALC_ITEMS = js_const(calc_js, "CALC_ITEMS")
    CALC_CATS = js_const(app_js, "CALC_CATS")
    CALC_RES_ICON = js_const(app_js, "CALC_RES_ICON")
    EN_DICT = js_const(i18n_js, "EN_DICT")
    item_map = json.loads(read(sync_dir / "item_map.json"))
    map_towns = json.loads(read(sync_dir / "map_towns.json"))
    catalog = json.loads(read(sync_dir / "catalog.json"))
    template = json.loads(read(sync_dir / "game_template.json"))

    icon_src = src / "assets" / "icons"
    calcicon_src = src / "assets" / "calcicons"
    icon_files = sorted(p.name for p in icon_src.iterdir() if p.is_file())
    calcicon_files = sorted(
        p.relative_to(calcicon_src).as_posix() for p in calcicon_src.rglob("*") if p.is_file()
    )
    icon_set = set(icon_files)
    calc_set = set(calcicon_files)

    counts = {
        "ITEM_DATA": len(ITEM_DATA),
        "ITEM_NAME": len(ITEM_NAME),
        "ITEM_ICONS": len(ITEM_ICONS),
        "icon_files": len(icon_files),
        "VALID_ITEM_NAMES": len(VALID),
        "CALC_ITEMS": len(CALC_ITEMS),
        "CATS": len(CATS),
        "COMBAT_VEHICLE_CODES": len(COMBAT_CODES),
        "REGION_NAMES": len(REGION_NAMES),
        "calcicon_files": len(calcicon_files),
        "EN_DICT": len(EN_DICT),
    }
    bad = [f"{k}={counts[k]} (expected {v})" for k, v in EXPECTED.items() if counts[k] != v]
    bad += [
        f"{k}={counts[k]} (expected {lo}..{hi})"
        for k, (lo, hi) in APPROX.items()
        if not lo <= counts[k] <= hi
    ]
    if bad and not args.allow_count_change:
        die("source counts changed: " + "; ".join(bad))
    if set(CATS) != set(CAT):
        die("CATS and CAT disagree")

    report: dict[str, list] = {}

    def note(kind: str, v) -> None:
        report.setdefault(kind, []).append(v)

    for name, d in DUPES.items():
        note("duplicate_js_keys", f"{name}: {len(d)}")

    # ---- game client codes: game_template.json rows are index-aligned with VALID_ITEM_NAMES
    # (Chinese client name <-> English client name, same crate flag). The game export is authoritative
    # for codes; ITEM_DATA codes that disagree are corrected (reported), missing ones are filled in.
    if len(template) != len(VALID) or any(
        bool(r.get("crated")) != bool(SUFFIX_RE.search(v)) for r, v in zip(template, VALID)
    ):
        die("game_template.json is not aligned with VALID_ITEM_NAMES")
    tpl_codes: dict[str, set] = {}
    for r, v in zip(template, VALID):
        for n in (r.get("name"), v):
            if r.get("code"):
                tpl_codes.setdefault(norm_item_name(n), set()).add(r["code"])
    eff_code: dict[str, str | None] = {}
    for k, d in ITEM_DATA.items():
        c = d.get("code")
        tc = tpl_codes.get(fold(k), set())
        if len(tc) == 1:
            (t,) = tc
            if c and c != t:
                note("code_corrected_from_game_template", f"{k!r}: {c} -> {t}")
            elif not c:
                note("code_filled_from_game_template", f"{k!r}: {t}")
            c = t
        elif len(tc) > 1:
            note("ambiguous_template_codes", f"{k!r}: {sorted(tc)}")
        eff_code[k] = c or None

    # ---- canonItemName port
    code_names: dict[str, list[str]] = {}

    # Uses the corrected codes (eff_code) so that e.g. "Incendiary Mortar Shell" no longer
    # canonicalises to the plain mortar shell; see README "与旧站的差异".
    def code_of(key):
        if key in ITEM_DATA:
            return eff_code[key]
        return None

    for k in js_key_order(ITEM_NAME):
        c = code_of(k) or code_of(k.strip().lower())
        if c and ITEM_NAME[k] not in code_names.setdefault(c, []):
            code_names[c].append(ITEM_NAME[k])

    def canon_out(key: str, base: str):
        out = ITEM_NAME.get(key) or None
        if not out:
            c = code_of(key) if key in ITEM_DATA else code_of(base)
            names = code_names.get(c) if c else None
            if names:
                out = next((x for x in names if CJK_RE.search(x)), names[0])
        return out

    def canon(raw) -> str:
        raw = str(raw).strip()
        if not raw:
            return raw
        m2 = SUFFIX_RE.search(raw)
        base = SUFFIX_RE.sub("", raw, count=1).strip() if m2 else raw
        return (canon_out(fold(base), base) or base) + ("（箱装）" if m2 else "")

    if any(not v for v in ITEM_NAME.values()):
        die("empty ITEM_NAME value; port assumes truthy values")
    odd_keys = [k for k in ITEM_DATA if SUFFIX_RE.search(k) or k != k.strip()]
    if odd_keys:
        die(f"ITEM_DATA keys with crate suffix/whitespace, port would be inexact: {odd_keys[:5]}")
    if any(fold(k) != k for k in ITEM_NAME):
        die("ITEM_NAME keys not normalized")

    # display: folded key -> name (ITEM_NAME[key] or ITEM_DATA[key].code lookup).
    # display_exact: ITEM_DATA keys that are not folded (e.g. "Colonial士兵制服") are only reachable
    # by canonItemName through the exact, unfolded base (ITEM_DATA[base]).
    display: dict[str, str] = {}
    display_exact: dict[str, str] = {}
    for k in list(ITEM_DATA) + list(ITEM_NAME):
        key = fold(k)
        out = canon_out(key, key)
        if out:
            display[key] = out
    for k in ITEM_DATA:
        key = fold(k)
        if key != k and key not in display:
            out = canon_out(key, k)
            if out:
                display_exact[k] = out

    # ---- group ITEM_DATA into canonical items: id = game code, else canonItemName(key)
    members: dict[str, list[str]] = {}
    for k in ITEM_DATA:
        members.setdefault(eff_code[k] or canon(k), []).append(k)

    def rel_icon(p):
        if not p:
            return None
        if not p.startswith("assets/icons/"):
            die(f"unexpected icon path {p}")
        return "icons/" + p[len("assets/icons/") :]

    aliases: dict[str, str] = {}

    def add_alias(name, iid, source):
        n = norm_item_name(name) if name else ""
        if not n:
            return
        prev_id = aliases.get(n)
        if prev_id is None:
            aliases[n] = iid
        elif prev_id != iid:
            note("alias_conflicts", f"{n!r}: kept {prev_id}, {source} says {iid}")

    for iid, keys in members.items():
        for k in keys:
            add_alias(k, iid, "ITEM_DATA")

    def resolve(name):
        n = norm_item_name(name)
        if n in aliases:
            return aliases[n]
        d = ITEM_DATA.get(n) or ITEM_DATA.get(str(name).strip().lower())
        if d:
            return d.get("code") or canon(n)
        return None

    for k in js_key_order(ITEM_NAME):
        iid = resolve(k)
        if iid:
            add_alias(ITEM_NAME[k], iid, "ITEM_NAME")
        else:
            note("ITEM_NAME_unresolved", k)
    for code in sorted(item_map):
        e = item_map[code]
        if code not in members:
            note("item_map_codes_not_in_ITEM_DATA", code)
            continue
        for n in [
            e.get("en"),
            e.get("zh"),
            e.get("catalog_en"),
            e.get("catalog_zh"),
            *(e.get("all") or []),
        ]:
            add_alias(n, code, "item_map")
    for row, en in zip(template, VALID):
        iid = row.get("code") if row.get("code") in members else resolve(row["name"])
        if iid:
            add_alias(row["name"], iid, "game_template")
            add_alias(en, iid, "valid_names")
        else:
            note("game_template_unresolved", row.get("name"))
    for n in VALID:
        if not resolve(n):
            note("valid_names_unresolved", n)
    for n in ITEM_ICONS:
        if not resolve(n):
            note("ITEM_ICONS_keys_unresolved", n)

    # ---- build items
    combat = set(COMBAT_CODES)
    combat_names = set(COMBAT_NAMES)
    items: dict[str, dict] = {}
    referenced_icons: set[str] = set()
    for iid, keys in members.items():
        recs = [ITEM_DATA[k] for k in keys]
        code = eff_code[keys[0]]
        disp = canon(keys[0])
        primary = next((k for k in keys if fold(k) == fold(disp)), keys[0])
        p = ITEM_DATA[primary]
        for f in ("cat", "cratable", "large", "icon", "verified"):
            vals = sorted({json.dumps(r.get(f), ensure_ascii=False) for r in recs})
            if len(vals) > 1:
                note("member_field_conflicts", f"{iid}.{f}: {', '.join(vals)}")
        als = sorted(a for a, v in aliases.items() if v == iid)
        # Icons of records whose legacy code was corrected belonged to the wrong item: ignore them.
        ok = [r for r in ([p] + recs) if not r.get("code") or r.get("code") == code]
        icon = next((r["icon"] for r in ok if r.get("icon")), None)
        if not icon:
            icon = next((ITEM_ICONS[a] for a in als if a in ITEM_ICONS), None)
        icon = rel_icon(icon) or LOCAL_ITEM_ICONS.get(iid)
        if not icon:
            note("items_without_icon", iid)
        faction = None
        if code:
            faction = FACTION_OVERRIDE.get(code) or (
                "W" if code.endswith("W") else "C" if code.endswith("C") else None
            )
        im = item_map.get(code) if code else None
        names = {"display": disp}
        if im and im.get("catalog_en"):
            names["en"] = im["catalog_en"]
        if im and im.get("zh"):
            names["zh"] = im["zh"]
        # isCombatVehicle(name): code in set, or normItem(name) in names (normItem = folded canonical name)
        is_combat = bool(code and code in combat) or any(
            norm_item_name(canon(a)) in combat_names for a in als
        )
        items[iid] = {
            "id": iid,
            "code": code,
            "code_source": None
            if not code
            else ("legacy" if any(r.get("code") == code for r in recs) else "game_template"),
            "names": names,
            "aliases": als,
            "category": p.get("cat"),
            "cratable": bool(p.get("cratable")),
            "large": bool(p.get("large")),
            "icon": icon,
            "verified": bool(p.get("verified")),
            "faction": faction,
            "combat_vehicle": is_combat,
        }
        if p.get("cat") not in CAT:
            note("unknown_category", f"{iid}: {p.get('cat')}")
    for c in COMBAT_CODES:
        if c not in members:
            note("combat_codes_not_in_items", c)

    # icon map by alias (legacy itemIcon(name) semantics; covers names that are not ITEM_DATA keys)
    icon_by_alias = {fold(k): rel_icon(v) for k, v in ITEM_ICONS.items()}
    referenced_icons |= set(icon_by_alias.values())
    referenced_icons |= {rel_icon(d["icon"]) for d in ITEM_DATA.values() if d.get("icon")}
    missing_icons = sorted(i for i in referenced_icons if i[len("icons/") :] not in icon_set)
    if missing_icons:
        die(f"referenced icons missing: {missing_icons[:5]}")
    unreferenced = sorted(icon_set - {i[len("icons/") :] for i in referenced_icons})

    # ---- recipes
    recipes = []
    for x in CALC_ITEMS:
        r = dict(x)
        img = x.get("imgName")
        r["icon"] = ("calcicons/items/" + img) if img and ("items/" + img) in calc_set else None
        r["item_id"] = resolve(x.get("itemName", "")) or RECIPE_NAME_FIXES.get(x.get("itemName"))
        if r["item_id"] and r["item_id"] not in items:
            die(f"recipe fix points to unknown item {r['item_id']}")
        if not r["item_id"]:
            note("recipes_unresolved_item", x.get("itemName"))
        recipes.append(r)
    res_icons = {}
    for k, v in CALC_RES_ICON.items():
        if not v.startswith("assets/calcicons/") or v[len("assets/calcicons/") :] not in calc_set:
            die(f"bad calc resource icon {v}")
        res_icons[k] = "calcicons/" + v[len("assets/calcicons/") :]

    # ---- regions
    loose = {}
    for rid in js_key_order(REGION_NAMES):
        disp = REGION_NAMES[rid]
        for k in (rid, re.sub(r"Hex$", "", rid), disp):
            loose[region_loose(k)] = disp
    for rid in REGION_NAMES:
        if rid not in map_towns:
            note("regions_without_towns", rid)
    for rid in map_towns:
        if rid not in REGION_NAMES:
            note("towns_region_not_in_REGION_NAMES", rid)

    # ---- write
    OUT.mkdir(parents=True, exist_ok=True)
    for d in GENERATED_DIRS:
        shutil.rmtree(OUT / d, ignore_errors=True)
    for f in GENERATED_FILES:
        (OUT / f).unlink(missing_ok=True)
    (OUT / "icons").mkdir()
    for n in icon_files:
        (OUT / "icons" / n).write_bytes((icon_src / n).read_bytes())
    for n in calcicon_files:
        dst = OUT / "calcicons" / n
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes((calcicon_src / n).read_bytes())

    split_fort_parts(items, aliases, display, template, item_map)
    complete_inventory(items, aliases, display, icon_by_alias, VALID, template, item_map)
    write_json("items.json", items, 1)
    write_json(
        "aliases.json",
        {
            "aliases": aliases,
            "display": display,
            "display_exact": display_exact,
            "icons": icon_by_alias,
        },
        2,
    )
    write_json(
        "categories.json",
        {
            "order": CATS,
            "categories": {
                k: {"zh": v.get("n"), "color": v.get("c"), "symbol": v.get("i")}
                for k, v in CAT.items()
            },
            "legacy": CAT_LEGACY,
            "calc_categories": CALC_CATS,
        },
        2,
    )
    write_json(
        "classification.json",
        {
            "combat_vehicle_codes": sorted(COMBAT_CODES),
            "combat_vehicle_names": sorted(COMBAT_NAMES),
            "faction_override": FACTION_OVERRIDE,
            "faction_rule": "override[code] ?? (code ends with 'W' -> 'W', ends with 'C' -> 'C', else null); no code -> null",
        },
        2,
    )
    write_json("regions.json", {"names": REGION_NAMES, "loose": loose, "structures": STRUCTURES}, 2)
    write_json(
        "recipes.json", {"categories": CALC_CATS, "resource_icons": res_icons, "items": recipes}, 2
    )
    write_json("valid_names.json", VALID, 1)
    write_json("sync/item_map.json", item_map, 1)
    write_json("sync/map_towns.json", map_towns, 1)
    write_json("sync/catalog.json", catalog, 1)
    write_json("sync/game_template.json", template, 1)

    # ---- manifest
    for h in HAND_WRITTEN:
        if not (OUT / h).is_file():
            note("hand_written_missing", h)
    files = sorted(
        p
        for p in OUT.rglob("*")
        if p.is_file() and p.name != "manifest.json" and not {"__pycache__", "maps"} & set(p.parts)
    )
    entries = {
        p.relative_to(OUT).as_posix(): {"bytes": p.stat().st_size, "sha256": sha256(p)}
        for p in files
    }
    content = dir_digest(entries, "")
    date = args.date
    if not date:
        # Keep the previous date when nothing changed, so reruns are byte-identical.
        date = _dt.date.today().isoformat()
        if prev.get("content_sha256") == content and prev.get("date"):
            date = prev["date"]
    manifest = {
        "name": "foxhole-hub-game-data",
        "version": f"{date}+{content[:12]}",
        "date": date,
        "content_sha256": content,
        "source": "extracted from the legacy logistics site",
        "counts": {
            "items": len(items),
            "production_routes": sum(
                map(len, json.loads((OUT / "production.json").read_text("utf8"))["routes"].values())
            ),
            "aliases": len(aliases),
            "display_names": len(display),
            "display_exact": len(display_exact),
            "icon_aliases": len(icon_by_alias),
            "categories": len(CATS),
            "regions": len(REGION_NAMES),
            "region_loose_keys": len(loose),
            "recipes": len(recipes),
            "valid_names": len(VALID),
            "icons": len(icon_files),
            "icons_unreferenced": len(unreferenced),
            "calcicons": len(calcicon_files),
            "combat_vehicle_codes": len(COMBAT_CODES),
            "sync_item_map": len(item_map),
            "sync_map_towns": len(map_towns),
            "sync_catalog": len(catalog),
            "sync_game_template": len(template),
        },
        "files": {k: v for k, v in entries.items() if not k.startswith(("icons/", "calcicons/"))},
        "asset_dirs": {
            d: {
                "files": sum(1 for k in entries if k.startswith(d + "/")),
                "bytes": sum(v["bytes"] for k, v in entries.items() if k.startswith(d + "/")),
                "sha256": dir_digest(entries, d + "/"),
            }
            for d in ("icons", "calcicons")
        },
    }
    write_json("manifest.json", manifest, 2)

    print(f"wrote {OUT} version {manifest['version']}")
    for k, v in manifest["counts"].items():
        print(f"  {k}: {v}")
    for kind in sorted(report):
        vals = report[kind]
        print(f"[{kind}] {len(vals)}")
        for v in vals[:15]:
            print("   ", v)


if __name__ == "__main__":
    try:
        _prev = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    except OSError, ValueError:
        _prev = {}
    main(_prev)
