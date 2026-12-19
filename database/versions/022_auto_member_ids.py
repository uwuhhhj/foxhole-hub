"""成员编号改为审核通过时自动分配，不再手动关联成员：给还没有编号的非访客账号按注册先后补发编号。

members 表保留旧站名册和已发出的编号，只用来避免重号；账号的显示名统一用游戏名称。
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "022"
down_revision = "021"


def upgrade():
    db = op.get_bind()
    last = db.execute(
        sa.text("""SELECT substring(id FROM '^(.*?)[0-9]+$') AS prefix,
                      length(substring(id FROM '[0-9]+$')) AS width,
                      substring(id FROM '[0-9]+$')::bigint AS n
               FROM members WHERE id ~ '[0-9]+$' ORDER BY n DESC, id LIMIT 1""")
    ).first()
    prefix, width, n = (
        (last.prefix, last.width, last.n) if last else (os.getenv("HUB_REGIMENT", "HQ") + "-", 3, 0)
    )
    rows = db.execute(
        sa.text("""SELECT id,game_name FROM accounts
                   WHERE role<>'guest' AND member_id IS NULL ORDER BY created_at,id""")
    ).all()
    for row in rows:
        n += 1
        member_id = f"{prefix}{n:0{width}d}"
        db.execute(
            sa.text("INSERT INTO members(id,name) VALUES(:id,:name)"),
            {"id": member_id, "name": row.game_name[:30]},
        )
        db.execute(
            sa.text("UPDATE accounts SET member_id=:m WHERE id=:a"), {"m": member_id, "a": row.id}
        )


def downgrade():
    # 补发的编号对旧版本同样有效，不回收。
    pass
