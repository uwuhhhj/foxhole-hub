"""Match known game Hex IDs and their historical display names; leave custom regions alone."""

import json
import re
import unicodedata
from pathlib import Path

from fastapi import HTTPException

DATA = json.loads(
    (Path(__file__).resolve().parents[3] / "packages/game-data/regions.json").read_text("utf8")
)


def canonical(name):
    key = "".join(c for c in unicodedata.normalize("NFD", name) if not unicodedata.combining(c))
    key = re.sub(r"[\s'’–—-]", "", key.lower()).removeprefix("the")
    return DATA["loose"].get(key, name)


def match_location(db, region, town, structure, *, lock=False, exclude=None):
    # Serialize the lookup and insert even when the location does not exist yet.
    if lock:
        db.execute("SELECT pg_advisory_xact_lock(4207003)")
    rows = db.execute(
        """SELECT id,region FROM locations WHERE lower(town)=lower(%s)
           AND lower(structure)=lower(%s)"""
        + (" ORDER BY id FOR UPDATE" if lock else ""),
        (town, structure),
    ).fetchall()
    target = canonical(region).lower()
    matches = [r for r in rows if r["id"] != exclude and canonical(r["region"]).lower() == target]
    if len(matches) > 1:
        raise HTTPException(409, "ambiguous_location")
    return matches[0] if matches else None
