"""Run from repository root with PYTHONPATH=services/api. Default is rollback."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from hub.db import connect
from hub.inventory import Archive, Section, record_totals
from hub.regions import place
from psycopg import Error
from psycopg.types.json import Jsonb


def migrated_role(account):
    if account["role"] not in ("admin", "member"):
        raise ValueError("Unknown legacy role")
    return "super_admin" if account["role"] == "admin" else "member"


def tier(value):
    # 旧标签改名；前线、中转、后勤以外的一律归「其他」（与 025 迁移相同）。
    value = {"后方": "后勤", "中线": "中转"}.get((value or "").strip(), (value or "").strip())
    return value if value in ("前线", "中转", "后勤") else "其他"


def stamp(value):
    """旧站时间可能是 ISO 字符串或毫秒数。"""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return datetime.fromtimestamp(value / 1000, UTC)
    if isinstance(value, str) and re.match(r"\d{4}-\d\d-\d\dT", value):
        return value
    return None


def migrate(folder, commit=False):
    # 仅接受唯一的当前空间文件，旧备份独立封存。
    candidates = [
        p
        for p in folder.glob("foxhole_spaces*.json")
        if not p.name.lower().startswith("foxhole_spaces_bak")
    ]
    if len(candidates) != 1:
        raise ValueError("Expected exactly one current space")
    accounts = json.loads((folder / "logi_accounts.json").read_text(encoding="utf-8-sig"))
    spaces = json.loads(candidates[0].read_text(encoding="utf-8-sig"))
    return migrate_data(accounts, spaces, commit)


def migrate_data(accounts, spaces, commit=False):
    [space] = spaces
    doc = space["data"]
    members = doc["members"]
    history = Archive(series=doc.get("hist", {}), logs=doc.get("log", []))
    report = Counter(
        accounts=len(accounts),
        series=len(history.series),
        points=sum(len(s.p) for s in history.series.values()),
        logs=len(history.logs),
    )
    fingerprint = hashlib.sha256(json.dumps([accounts, space], sort_keys=True).encode()).hexdigest()
    with connect() as db:
        db.execute(
            "LOCK TABLE accounts,members,locations,warehouses,legacy_imports IN EXCLUSIVE MODE"
        )
        if db.execute(
            "SELECT 1 FROM legacy_imports WHERE source_hash=%s", (fingerprint,)
        ).fetchone():
            return {"already_imported": True}
        for table in ("accounts", "members", "locations", "warehouses", "legacy_imports"):
            if db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                raise ValueError("Target must be empty")
        db.execute(
            "INSERT INTO legacy_imports(source_hash,original) VALUES(%s,%s)",
            (fingerprint, Jsonb(space)),
        )
        for m in members:
            db.execute("INSERT INTO members VALUES(%s,%s,%s)", (m["id"], m["name"], Jsonb(m)))
            report["members"] += 1

        def match(a):
            candidates = {
                m["id"]
                for m in members
                if m["id"] == a["game_name"] or m["name"].lower() == a["game_name"].lower()
            }
            return next(iter(candidates)) if len(candidates) == 1 else None

        counts = Counter(map(match, accounts))
        for a in accounts:
            if not re.fullmatch(r"[a-z0-9_]{3,20}", a["username"]) or not re.fullmatch(
                r"\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}", a["pwd_hash"]
            ):
                raise ValueError("Incompatible legacy credentials")
            mid = match(a)
            if counts[mid] != 1:
                mid = None
            report["linked" if mid else "unlinked"] += 1
            report[migrated_role(a)] += 1
            db.execute(
                """INSERT INTO accounts(username,pwd_hash,game_name,role,member_id,failed_attempts,locked_until,created_at,last_login)
   VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    a["username"],
                    a["pwd_hash"],
                    a["game_name"],
                    migrated_role(a),
                    mid,
                    a["failed_attempts"],
                    a["locked_until"],
                    a["created_at"],
                    a["last_login"],
                ),
            )
        for loc in doc["locations"]:
            structure = "仓库" if loc["type"] == "储备站" else loc["type"]
            db.execute(
                """INSERT INTO locations(id,region,town,structure,legacy,tier,note,note_at)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    loc["id"],
                    *place(loc["region"], loc["name"], structure),
                    Jsonb({k: v for k, v in loc.items() if k != "piles"}),
                    tier(loc.get("tier")),
                    (loc.get("note") or "")[:2000],
                    stamp(loc.get("noteAt")),
                ),
            )
            report["locations"] += 1
            for p in loc["piles"]:
                # Original entries remain in legacy_imports for audit.
                if p.get("deleted") is True or p.get("status") == "deleted":
                    report["deleted_warehouses"] += 1
                    continue
                status = p.get("status", "active")
                if status not in ("active", "paused", "archived"):
                    raise ValueError("Unknown legacy warehouse status")
                if not p["sections"] or any(
                    Section.model_validate(s).model_dump() != s for s in p["sections"]
                ):
                    raise ValueError("Lossy inventory conversion")
                observed = stamp(p.get("refreshedAt"))
                if observed is None and p.get("refreshedAt") not in (None, ""):
                    raise ValueError("Invalid legacy warehouse timestamp")
                saved = db.execute(
                    """INSERT INTO warehouses(id,location_id,name,access,note,observed_at,sections,legacy,status)
     VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,location_id,note,sections""",
                    (
                        p["id"],
                        loc["id"],
                        p["name"],
                        p["access"],
                        p.get("note") or "",
                        observed,
                        Jsonb(p["sections"]),
                        Jsonb({k: v for k, v in p.items() if k != "sections"}),
                        status,
                    ),
                ).fetchone()
                if (saved["id"], saved["location_id"], saved["note"], saved["sections"]) != (
                    p["id"],
                    loc["id"],
                    p.get("note") or "",
                    p["sections"],
                ):
                    raise ValueError("Warehouse mismatch")
                db.execute(
                    "INSERT INTO legacy_stock_baselines(warehouse_id,sections) VALUES(%s,%s)",
                    (saved["id"], Jsonb(saved["sections"])),
                )
                report["warehouses"] += 1
                for section in saved["sections"]:
                    for r in section["rows"]:
                        if not r["name"] or type(r["qty"]) != int or r["qty"] < 0:
                            raise ValueError("Invalid row")
                        report["rows"] += 1
                        report["zero_rows"] += int(r["qty"] == 0)
                        report["quantity_checksum"] += r["qty"]
        record_totals(db)
        for region, entry in (doc.get("mapNotes") or {}).items():
            if isinstance(entry, dict) and entry.get("text") and entry.get("deleted") is not True:
                db.execute(
                    "INSERT INTO map_notes(region,note,at) VALUES(%s,%s,coalesce(%s,now()))",
                    (region, entry["text"][:2000], stamp(entry.get("at"))),
                )
                report["map_notes"] += 1
        for key, entry in (doc.get("prio") or {}).items():
            if isinstance(entry, dict) and str(entry.get("lv")) in ("1", "2", "3"):
                db.execute(
                    "INSERT INTO item_priorities(item,level,at) VALUES(item_key(%s),%s,coalesce(%s,now()))",
                    (key, int(entry["lv"]), stamp(entry.get("at"))),
                )
                report["priorities"] += 1
        notice = doc.get("notice")
        if isinstance(notice, dict) and notice.get("text"):
            db.execute(
                "INSERT INTO site_notice(text,at,legacy_by) VALUES(%s,coalesce(%s,now()),%s)",
                (notice["text"][:4000], stamp(notice.get("at")), notice.get("by")),
            )
        actual = {
            r["username"]: (r["pwd_hash"], r["role"])
            for r in db.execute("SELECT username,pwd_hash,role FROM accounts")
        }
        if actual != {a["username"]: (a["pwd_hash"], migrated_role(a)) for a in accounts}:
            raise ValueError("Account mismatch")
        if not report["super_admin"]:
            raise ValueError("Legacy import requires an administrator")
        if db.execute("SELECT original FROM legacy_imports").fetchone()["original"] != space:
            raise ValueError("Source mismatch")
        if db.execute("SELECT 1 FROM sessions LIMIT 1").fetchone():
            raise ValueError("Unexpected session")
        if not commit:
            db.rollback()
    return {**report, "committed": commit}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--commit", action="store_true")
    args = parser.parse_args()
    try:
        if args.folder == Path("-"):
            payload = json.load(sys.stdin.buffer)
            print(migrate_data(payload["accounts"], payload["spaces"], args.commit))
        else:
            print(migrate(args.folder, args.commit))
    except (ValueError, TypeError, KeyError, OSError, Error) as exc:
        # 不把包含账号、哈希或库存内容的数据库错误带到终端或 CI。
        sys.exit(f"Migration refused ({type(exc).__name__}). Check source and target.")
