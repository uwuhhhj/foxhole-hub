"""首次安装时从本地控制台创建超级管理员。"""

import sys
from getpass import getpass

import bcrypt
from hub.auth import Registration
from hub.db import connect
from pydantic import ValidationError


def create_first_admin(body: Registration):
    name = body.game_name.strip()
    password = body.password.get_secret_value().encode()
    if len(password) > 72 or len(name) < 2:
        raise ValueError("Invalid name or password")
    with connect() as db:
        db.execute("LOCK TABLE accounts IN EXCLUSIVE MODE")
        if db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
            raise RuntimeError("数据库已有账号，不能重复初始化。")
        db.execute(
            """INSERT INTO accounts(username,game_name,pwd_hash,role)
               VALUES (%s,%s,%s,'super_admin')""",
            (body.username.lower(), name, bcrypt.hashpw(password, bcrypt.gensalt()).decode()),
        )


if __name__ == "__main__":
    if not sys.stdin.isatty():
        sys.exit("请从交互终端初始化超级管理员。")
    try:
        admin = Registration(
            username=input("超级管理员用户名（3 至 20 位字母、数字或下划线） ").strip(),
            game_name=input("游戏名称（2 至 20 个字符） ").strip(),
            password=getpass("密码（至少 8 字符，至多 72 字节） "),
        )
        if getpass("再次输入密码 ") != admin.password.get_secret_value():
            sys.exit("两次密码不一致。")
        create_first_admin(admin)
    except ValueError, ValidationError:
        sys.exit("请检查用户名、游戏名称和密码长度。")
    except RuntimeError as exc:
        sys.exit(str(exc))
    print("超级管理员账号已创建。")
