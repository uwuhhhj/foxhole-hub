"""解析单仓游戏剪贴板文本或简表。预览不落库，保存仍走仓库版本检查。"""

import re
from collections import defaultdict
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .auth import User, admin
from .db import connect
from .inventory import Input, Section, get, version

router = APIRouter(prefix="/inventory", tags=["inventory"])
LABELS = {"Private": "私有", "Reserve": "储备", "Public": "公共"}
COORDS = re.compile(r"X:\s*-?[\d.]+\s+Y:\s*-?[\d.]+", re.IGNORECASE)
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


class Preview(BaseModel):
    header: Header | None
    sections: list[Section]
    supplied: int
    retained: int
    added: int
    changed: int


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
        local = datetime.strptime(clock, "%Y.%m.%d-%H.%M.%S").isoformat() if clock else None
    except ValueError:
        raise HTTPException(422, "invalid_header_time") from None
    return Header(
        region=parts[0],
        town=parts[1],
        structure=parts[2],
        name=" - ".join(parts[3:]) or parts[2],
        access=access,
        local_time=local,
    )


def parse_text(text):
    groups, header, rows = [], None, None
    for i, line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = line.strip()
        if not line:
            rows = None
            continue
        if match := COORDS.search(line):
            if header or groups:
                raise HTTPException(422, "one_warehouse_at_a_time")
            header = parse_header(line, match)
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
    return header, groups


def merge(groups, sections, access):
    # 空行表示分组。无分组的简表只对全仓唯一的名称做匹配。
    supplied = sum(map(len, groups))
    existing = sum(len(s["rows"]) for s in sections)
    added = changed = 0
    grouped = len(groups) > 1
    targets, sources = defaultdict(list), defaultdict(list)
    for index, section in enumerate(sections):
        for row in section["rows"]:
            targets[(index if grouped else 0, row["name"])].append(row)
    for index, group in enumerate(groups):
        if index >= len(sections):
            label = LABELS[access] + (f" {index + 1}" if index else "")
            sections.append({"label": label, "rows": []})
        for row in group:
            sources[(index, row["name"])].append(row)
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
            key = (index, row["name"])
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
def preview(body: Paste, user: User):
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
