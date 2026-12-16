"""由迁移容器在 Alembic 之后运行，应用角色不能修改表结构和旧数据原件。"""

import os

from hub.db import connect
from psycopg import sql


def grant():
    with connect() as db:
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='foxhole_app'").fetchone():
            db.execute("CREATE ROLE foxhole_app LOGIN")
        db.execute(
            sql.SQL("ALTER ROLE foxhole_app PASSWORD {}").format(
                sql.Literal(os.environ["APP_PASSWORD"])
            )
        )
        db.execute("""
            REVOKE CREATE ON SCHEMA public FROM PUBLIC;
            GRANT USAGE ON SCHEMA public TO foxhole_app;
            GRANT SELECT, INSERT, UPDATE ON accounts, warehouses TO foxhole_app;
            GRANT SELECT, INSERT ON events, account_events, location_events TO foxhole_app;
            -- 管理员可改名或删除空地点，legacy 原件列保持只读。地图备注留空即删除。
            GRANT SELECT, INSERT, DELETE ON locations TO foxhole_app;
            GRANT UPDATE (region,town,structure,tier,note,note_at,version,x,y) ON locations TO foxhole_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON map_notes, item_priorities, site_notice, site_guides, item_custom TO foxhole_app;
            GRANT SELECT, INSERT, UPDATE ON check_templates, feedback, presence, aims TO foxhole_app;
            GRANT SELECT, INSERT, UPDATE ON map_structures TO foxhole_app;
            GRANT SELECT, INSERT, UPDATE ON stock_history TO foxhole_app;
            GRANT SELECT, INSERT, UPDATE ON demand_layers, board_tasks TO foxhole_app;
            GRANT SELECT, INSERT, DELETE ON task_claims TO foxhole_app;
            GRANT UPDATE (done_at) ON task_claims TO foxhole_app;
            GRANT SELECT, INSERT, DELETE ON sessions TO foxhole_app;
            -- 设备只做软撤销，摘要和归属不可改。
            GRANT SELECT, INSERT ON devices TO foxhole_app;
            GRANT UPDATE (last_used_at, revoked_at) ON devices TO foxhole_app;
            GRANT SELECT (id,name) ON members TO foxhole_app;
            GRANT SELECT ON legacy_history TO foxhole_app;
            GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO foxhole_app;
        """)


if __name__ == "__main__":
    grant()
