"""解析游戏剪贴板文本或简表。预览不落库，保存仍逐仓走版本检查。"""

import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .auth import DeviceUser, admin
from .db import connect
from .inventory import Input, Position, Section, get, version
from .regions import match_location, place

router = APIRouter(prefix="/inventory", tags=["inventory"])
LABELS = {"Private": "私有", "Reserve": "储备", "Public": "公共"}
COORDS = re.compile(r"X:\s*(-?[\d.]+)\s+Y:\s*(-?[\d.]+)", re.IGNORECASE)
LINE = re.compile(r"(.+)[,，\t]\s*([0-9]{1,10})")


class Paste(Input):
    text: str = Field(min_length=1, max_length=1_000_000)
    access: Literal["Private", "Reserve", "Public"] = "Private"
    warehouse_id: str | None = None
    version: int | None = Field(default=None, ge=1)


class Header(BaseModel):
    region: str
    town: str
    structure: str
    name: str
    access: str | None
    local_time: str | None
    observed_at: datetime | None
    position: Position | None


class Preview(BaseModel):
    header: Header | None
    sections: list[Section]
    supplied: int
    retained: int
    added: int
    changed: int


def parse_position(match):
    """没有坐标时存档工具写 0，超出地图范围的也不采用。"""
    try:
        x, y = float(match[1]), float(match[2])
    except ValueError:
        return None
    return Position(x=x, y=y) if 0 < x <= 1 and 0 < y <= 1 else None


def parse_header(line, match):
    left = line[: match.start()].strip().removesuffix("-").strip()
    parts = re.split(r"\s+-\s+", left)
    rights = {key.lower(): key for key in LABELS}
    access = None
    if len(parts) >= 4 and parts[-1].lower() in rights:
        access = rights[parts.pop().lower()]
    if len(parts) < 3 or any(not p or len(p) > 180 for p in parts):
        raise HTTPException(422, "invalid_header")
    clock = line[match.end() :].strip().removeprefix(",").strip()
    try:
        observed = (
            datetime.strptime(clock.removesuffix("Z"), "%Y.%m.%d-%H.%M.%S") if clock else None
        )
    except ValueError:
        raise HTTPException(422, "invalid_header_time") from None
    region, town, structure = place(*parts[:3])
    return Header(
        region=region,
        town=town,
        structure=structure,
        name=" - ".join(parts[3:]) or structure,
        access=access,
        local_time=observed.isoformat() if observed else None,
        observed_at=observed.replace(tzinfo=UTC) if observed else None,
        position=parse_position(match),
    )


def segments(text):
    """按表头切段。第一个表头之前的行归入无表头段。"""
    parts, current = [], {"header": None, "lines": [], "start": 1}
    for i, line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        if COORDS.search(line):
            if current["header"] or any(x.strip() for x in current["lines"]):
                parts.append(current)
            current = {"header": line.strip(), "lines": [], "start": i + 1}
        else:
            current["lines"].append(line)
    parts.append(current)
    return parts


def parse_text(text):
    found = segments(text)
    if len(found) > 1:
        raise HTTPException(422, "one_warehouse_at_a_time")
    return parse_segment(found[0])


def parse_segment(part):
    groups, header, rows = [], None, None
    if part["header"]:
        header = parse_header(part["header"], COORDS.search(part["header"]))
    for i, line in enumerate(part["lines"], part["start"]):
        line = line.strip()
        if not line:
            rows = None
            continue
        match = LINE.fullmatch(line)
        if not match or not 1 <= len(match[1].strip()) <= 180 or int(match[2]) > 2147483647:
            raise HTTPException(422, f"invalid_row:{i}")
        if rows is None:
            rows = []
            groups.append(rows)
        rows.append({"name": match[1].strip(), "qty": int(match[2])})
        if len(groups) > 32 or len(rows) > 5000:
            raise HTTPException(422, "inventory_too_large")
    if not groups:
        raise HTTPException(422, "no_rows")
    normalize_fort_parts(groups)
    return header, groups


CRATE = re.compile(r"[（(](?:箱装|crate)[）)]$", re.IGNORECASE)
QUOTES = str.maketrans("“”‘’", "\"\"''")


def row_name(name):
    base = CRATE.sub("", name.strip()).strip().lower().translate(QUOTES)
    return base, bool(CRATE.search(name.strip()))


def template_names():
    """Only pair unique translations from the aligned export and save templates."""
    root = Path(__file__).resolve().parents[3] / "packages/game-data"
    names = json.loads((root / "valid_names.json").read_text("utf8"))
    template = json.loads((root / "sync/game_template.json").read_text("utf8"))
    pairs = defaultdict(set)
    codes = {}
    for name, entry in zip(names, template, strict=True):
        en = row_name(name)
        local = (row_name(entry["name"])[0], entry["crated"])
        if en[1] != local[1]:
            raise ValueError("Game templates disagree on packaging")
        if entry.get("code_source") == "wiki":
            codes[(entry["code"].lower(), en[1])] = (entry["seg"] - 1, en)
        pairs[en].add(local)
        pairs[local].add(en)
    names_by_key = {
        key: min(key, other)
        for key, values in pairs.items()
        if len(values) == 1
        for other in values
        if len(pairs[other]) == 1
    }

    return names_by_key, codes, max(row["seg"] for row in template), template


TRANSLATIONS, FORMER_EXTRAS, TEMPLATE_GROUPS, TEMPLATE = template_names()


def row_key(name):
    key = row_name(name)
    if key in FORMER_EXTRAS:
        key = FORMER_EXTRAS[key][1]
    return TRANSLATIONS.get(key, key)


def normalize_fort_parts(groups):
    """Resolve the two identical Chinese labels only in a verified game layout.

    储备站放不下大型载具和舰船，复制的文本会缺这些行。其他组允许缺行但顺序须与模板一致，
    「建筑部件」所在的组必须完整。
    """
    if len(groups) < TEMPLATE_GROUPS:
        return
    fixes = []
    for seg, rows in enumerate(groups[:TEMPLATE_GROUPS], 1):
        entries = [e for e in TEMPLATE if e["seg"] == seg]
        parts = {
            i: e["name"]
            for i, e in enumerate(entries)
            if e["code"] in ("FortConstructionPart", "FortStructurePart")
        }
        found = {i: name for i, name in parts.items() if rows[i:] and rows[i]["name"] == "建筑部件"}
        if parts and len(rows) != len(entries):
            return
        expected = iter(row_key(e["name"] + (" (Crate)" if e["crated"] else "")) for e in entries)
        if not all(
            row_key(found[i] if i in found else row["name"]) in expected
            for i, row in enumerate(rows)
        ):
            return
        fixes += [(rows[i], name) for i, name in found.items()]
    if len(fixes) == 2:
        for row, name in fixes:
            row["name"] = name


def reconcile_legacy_codes(groups, sections):
    """Only supersede a raw extra when its exact product + packaging was supplied."""
    if len(groups) < TEMPLATE_GROUPS:
        return
    supplied = {(j, row_key(r["name"])) for j, g in enumerate(groups[:TEMPLATE_GROUPS]) for r in g}

    def replaced(row):
        target = FORMER_EXTRAS.get(row_name(row["name"]))
        return target and (target[0], TRANSLATIONS.get(target[1], target[1])) in supplied

    if any(replaced(r) for g in groups[TEMPLATE_GROUPS:] for r in g):
        # Older clients supplied both a zero placeholder and a real quantity.
        raise HTTPException(422, "outdated_sync_template")
    for j in range(len(sections) - 1, TEMPLATE_GROUPS - 1, -1):
        rows = sections[j]["rows"]
        keep = [r for r in rows if not replaced(r)]
        if not keep:
            if j != len(sections) - 1:
                raise HTTPException(422, "ambiguous_rows")
            sections.pop()
        else:
            sections[j]["rows"] = keep


def merge(groups, sections, access):
    reconcile_legacy_codes(groups, sections)
    # 空行表示分组。无分组的简表只对全仓唯一的名称做匹配。
    supplied = sum(map(len, groups))
    existing = sum(len(s["rows"]) for s in sections)
    added = changed = 0
    grouped = len(groups) > 1
    targets, sources = defaultdict(list), defaultdict(list)
    for index, section in enumerate(sections):
        for row in section["rows"]:
            targets[(index if grouped else 0, row_key(row["name"]))].append(row)
    for index, group in enumerate(groups):
        if index >= len(sections):
            label = LABELS[access] + (f" {index + 1}" if index else "")
            sections.append({"label": label, "rows": []})
        for row in group:
            sources[(index, row_key(row["name"]))].append(row)
    # Old exports used one Chinese name for two different internal codes.
    parts = {row_key("Construction Parts"), row_key("Structure Parts")}
    old = row_key("建筑部件")
    if (
        any(name in parts for _, name in sources)
        and any(r["qty"] for (_, name), rows in targets.items() if name == old for r in rows)
    ) or (any(name == old for _, name in sources) and any(name in parts for _, name in targets)):
        raise HTTPException(422, "ambiguous_fort_parts")
    for key, entries in sources.items():
        matches = targets.get(key)
        if matches and len(matches) != len(entries):
            raise HTTPException(422, "ambiguous_rows")
    # 漏掉前面的分组时，同一名称可能被错当作另一组的新增行。
    if grouped:
        missing = {name for _, name in targets.keys() - sources.keys()}
        if any(name in missing for _, name in sources.keys() - targets.keys()):
            raise HTTPException(422, "ambiguous_rows")
    for index, group in enumerate(groups):
        for row in group:
            key = (index, row_key(row["name"]))
            matches = targets.get(key)
            if matches:
                target = matches.pop(0)
                changed += target["qty"] != row["qty"]
                target["qty"] = row["qty"]
            else:
                sections[index]["rows"].append(row)
                added += 1
                if len(sections[index]["rows"]) > 5000:
                    raise HTTPException(422, "inventory_too_large")
    return {
        "sections": sections,
        "supplied": supplied,
        "retained": existing - supplied + added,
        "added": added,
        "changed": changed,
    }


@router.post("/parse", response_model=Preview)
def preview(body: Paste, user: DeviceUser):
    header, groups = parse_text(body.text)
    access = header.access if header and header.access else body.access
    sections = []
    if body.warehouse_id is not None:
        with connect() as db:
            w = get(db, body.warehouse_id)
        if w["status"] == "paused" or w["access"] == "Public":
            admin(user)
        if w["status"] not in ("active", "paused"):
            raise HTTPException(409, "warehouse_inactive")
        version(w, body.version)
        if header and header.access == "Public" and w["access"] != "Public":
            raise HTTPException(422, "access_mismatch")
        sections, access = w["sections"], w["access"]
    if access == "Public":
        admin(user)
    return {"header": header, **merge(groups, sections, access)}


class BatchPaste(Input):
    text: str = Field(min_length=1, max_length=1_000_000)


class BatchItem(BaseModel):
    header: Header | None
    warehouse_id: str | None
    version: int | None
    status: str | None
    access: str | None
    error: str | None
    preview: Preview | None


@router.post("/parse/batch", response_model=list[BatchItem])
def batch(body: BatchPaste, user: DeviceUser):
    """多仓文本逐段解析并匹配现有仓库。单段失败不影响其他段，提交时仍逐仓保存。"""
    found = segments(body.text)
    if len(found) > 40:
        raise HTTPException(422, "too_many_warehouses")
    items = []
    with connect() as db:
        for part in found:
            item = {"header": None, "warehouse_id": None, "version": None, "status": None}
            item |= {"access": None, "error": None, "preview": None}
            items.append(item)
            try:
                if part["header"]:
                    # 先解析表头，行有误时预览仍能指明是哪个仓库。
                    item["header"] = parse_header(part["header"], COORDS.search(part["header"]))
                header, groups = parse_segment(part)
                item["header"] = header
                if not header:
                    raise HTTPException(422, "missing_header")
                loc = match_location(db, header.region, header.town, header.structure)
                w = (
                    db.execute(
                        """SELECT id,version,status,access,sections FROM warehouses
                       WHERE location_id=%s AND lower(name)=lower(%s)""",
                        (loc["id"], header.name),
                    ).fetchone()
                    if loc
                    else None
                )
                access = header.access or "Private"
                sections = []
                if w:
                    item |= {k: w[k] for k in ("version", "status", "access")}
                    item["warehouse_id"] = w["id"]
                    if w["status"] not in ("active", "paused"):
                        raise HTTPException(409, "warehouse_inactive")
                    if w["status"] == "paused" or w["access"] == "Public":
                        admin(user)
                    if header.access == "Public" and w["access"] != "Public":
                        raise HTTPException(422, "access_mismatch")
                    sections, access = w["sections"], w["access"]
                item["access"] = access
                if not w or access == "Public":
                    admin(user)
                item["preview"] = {"header": header, **merge(groups, sections, access)}
            except HTTPException as e:
                item["error"] = e.detail
    return items
