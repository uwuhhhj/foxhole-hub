"""Foxhole Hub game-data normalization. Mirrors normalize.js; stdlib only.

Run `python packages/game-data/normalize.py` for a self-check against aliases.json / regions.json.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

# JavaScript's \s and String.prototype.trim() whitespace set (Python's differs slightly).
_JS_WS = "\t\n\v\f\r    -     　﻿"
_JS_WS_CHARS = "".join(chr(c) for c in range(0x2000, 0x200B)) + "\t\n\v\f\r       　﻿"
CRATE_SUFFIX_RE = re.compile(r"[（(](?:箱装|crate)[）)][" + _JS_WS + r"]*$", re.IGNORECASE)
ICON_SUFFIX_RE = re.compile(r"[（(]箱装[）)][" + _JS_WS + r"]*$")
REGION_STRIP_RE = re.compile(r"[" + _JS_WS + r"'’\-–—]")
CRATE_SUFFIX = "（箱装）"
HERE = Path(__file__).resolve().parent


def _trim(s: str) -> str:
    return s.strip(_JS_WS_CHARS)


def fold_name(s: str) -> str:
    """Lower-case and fold curly quotes to straight ones."""
    return str(s).lower().replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")


def norm_item_name(name) -> str:
    """Normalised lookup key: drop one trailing crate suffix, trim, lower-case, fold quotes."""
    return fold_name(_trim(CRATE_SUFFIX_RE.sub("", str(name or ""), count=1)))


def is_crate_name(name) -> bool:
    return bool(CRATE_SUFFIX_RE.search(_trim("" if name is None else str(name))))


class ItemNormalizer:
    def __init__(self, data: dict):
        self.aliases = data.get("aliases", {})
        self.display = data.get("display", {})
        self.exact = data.get("display_exact", {})
        self.icons = data.get("icons", {})

    def canon_item_name(self, name) -> str:
        raw = _trim("" if name is None else str(name))
        if not raw:
            return raw
        crate = bool(CRATE_SUFFIX_RE.search(raw))
        base = _trim(CRATE_SUFFIX_RE.sub("", raw, count=1)) if crate else raw
        out = self.display.get(fold_name(base)) or self.exact.get(base)
        return (out or base) + (CRATE_SUFFIX if crate else "")

    def item_id(self, name) -> str | None:
        return self.aliases.get(norm_item_name(name))

    def item_icon(self, name) -> str | None:
        s = str(name or "")
        k = fold_name(_trim(ICON_SUFFIX_RE.sub("", s, count=1)))
        return self.icons.get(k) or self.icons.get(_trim(s).lower())


def region_loose(s) -> str:
    t = "" if s is None else str(s)
    t = "".join(ch for ch in unicodedata.normalize("NFD", t) if not 0x300 <= ord(ch) <= 0x36F)
    return re.sub(r"^the", "", REGION_STRIP_RE.sub("", t.lower()))


class RegionNormalizer:
    def __init__(self, data: dict):
        self.loose = data.get("loose", {})

    def canon_region(self, name) -> str:
        s = _trim("" if name is None else str(name))
        if not s:
            return s
        return self.loose.get(region_loose(s), s)


def load(name: str) -> dict:
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def self_check() -> list[str]:
    aliases, regions = load("aliases.json"), load("regions.json")
    n, r = ItemNormalizer(aliases), RegionNormalizer(regions)
    fails = []
    for alias, iid in aliases["aliases"].items():
        if n.item_id(alias) != iid:
            fails.append(f"item_id({alias})")
        if n.item_id(alias + " (Crate)") != iid:
            fails.append(f"item_id({alias} (Crate))")
    for key, name in aliases["display"].items():
        if n.canon_item_name(key) != name:
            fails.append(f"canon_item_name({key})")
        if n.canon_item_name(key + "（箱装）") != name + CRATE_SUFFIX:
            fails.append(f"canon_item_name({key}（箱装）)")
    for key, name in aliases["display_exact"].items():
        if n.canon_item_name(key) != name:
            fails.append(f"canon_item_name({key})")
    for rid, name in regions["names"].items():
        if r.canon_region(rid) != name or r.canon_region(name) != name:
            fails.append(f"canon_region({rid})")
    items = load("items.json")
    for iid, it in items.items():
        for a in it["aliases"]:
            if aliases["aliases"].get(a) != iid:
                fails.append(f"items.json alias {a} of {iid}")
    return fails


if __name__ == "__main__":
    import sys

    problems = self_check()
    for p in problems[:50]:
        print("FAIL", p)
    print("self-check:", "ok" if not problems else f"{len(problems)} failures")
    sys.exit(1 if problems else 0)
