"""任务和固定说明可附多个并列的地图标记：mark 改为 marks 数组，原有的单个标记成为数组的第一项。"""

from alembic import op

revision = "020"
down_revision = "019"


def upgrade():
    for table in ("board_tasks", "site_guides"):
        op.execute(f"""
            ALTER TABLE {table} RENAME COLUMN mark TO marks;
            UPDATE {table} SET marks=CASE WHEN marks IS NULL THEN '[]'::jsonb
                WHEN jsonb_typeof(marks)='object' THEN jsonb_build_array(marks) ELSE marks END;
            ALTER TABLE {table}
                ALTER COLUMN marks SET DEFAULT '[]'::jsonb,
                ALTER COLUMN marks SET NOT NULL,
                ADD CONSTRAINT {table}_marks_array CHECK(jsonb_typeof(marks)='array');
        """)


def downgrade():
    # 旧版本只认一个不带 label 的标记，只保留第一个；其余标记请从备份恢复。
    for table in ("board_tasks", "site_guides"):
        op.execute(f"""
            ALTER TABLE {table}
                DROP CONSTRAINT {table}_marks_array,
                ALTER COLUMN marks DROP NOT NULL,
                ALTER COLUMN marks DROP DEFAULT;
            UPDATE {table} SET marks=(marks->0)-'label';
            ALTER TABLE {table} RENAME COLUMN marks TO mark;
        """)
