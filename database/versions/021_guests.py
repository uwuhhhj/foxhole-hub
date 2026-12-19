"""访客角色与 QQ 号。

新注册账号是访客（guest），看不到站内数据，管理员改成成员时关联或新建一个成员编号。
未关联成员的普通成员一律改为访客，并撤销其同步设备。成员名称由本人自由修改，编号不变。
"""

from alembic import op

revision = "021"
down_revision = "020"


def upgrade():
    op.execute("""
        ALTER TABLE accounts DROP CONSTRAINT accounts_role_check,
            ADD CONSTRAINT accounts_role_check
                CHECK(role IN ('guest','member','admin','super_admin')),
            ALTER COLUMN role SET DEFAULT 'guest',
            ADD COLUMN qq text CHECK(qq ~ '^[1-9][0-9]{4,11}$');
        UPDATE devices SET revoked_at=now() WHERE revoked_at IS NULL AND account_id IN
            (SELECT id FROM accounts WHERE role='member' AND member_id IS NULL);
        UPDATE accounts SET role='guest' WHERE role='member' AND member_id IS NULL;
        ALTER TABLE members ADD CONSTRAINT members_name_length CHECK(length(name) BETWEEN 1 AND 30)
            NOT VALID;
    """)


def downgrade():
    op.execute("""
        UPDATE accounts SET role='member' WHERE role='guest';
        ALTER TABLE members DROP CONSTRAINT members_name_length;
        ALTER TABLE accounts DROP COLUMN qq, ALTER COLUMN role SET DEFAULT 'member',
            DROP CONSTRAINT accounts_role_check,
            ADD CONSTRAINT accounts_role_check CHECK(role IN ('member','admin','super_admin'));
    """)
