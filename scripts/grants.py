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
            GRANT SELECT, INSERT ON locations, events, account_events TO foxhole_app;
            GRANT SELECT, INSERT, DELETE ON sessions TO foxhole_app;
            GRANT SELECT (id,name) ON members TO foxhole_app;
            GRANT SELECT ON legacy_history TO foxhole_app;
            GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO foxhole_app;
        """)


if __name__ == "__main__":
    grant()
