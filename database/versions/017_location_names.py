"""Normalize unambiguous location labels in place without moving any stock."""

from collections import Counter

from alembic import op
from hub.regions import identity, place
from sqlalchemy import text

revision = "017"
down_revision = "016"


def upgrade():
    db = op.get_bind()
    db.execute(text("SELECT pg_advisory_xact_lock(4207003)"))
    rows = db.execute(
        text("SELECT id,region,town,structure,version FROM locations ORDER BY id FOR UPDATE")
    ).all()
    counts = Counter(identity(*row[1:4]) for row in rows)
    for lid, region, town, structure, version in rows:
        old = region, town, structure
        new = place(*old)
        if old == new or counts[identity(*old)] != 1:
            continue
        db.execute(
            text("""UPDATE locations SET region=:region,town=:town,structure=:structure,
                 version=version+1 WHERE id=:lid AND version=:version"""),
            {"region": new[0], "town": new[1], "structure": new[2], "lid": lid, "version": version},
        )


def downgrade():
    # Canonical names are valid on older servers. Do not guess old spellings.
    pass
