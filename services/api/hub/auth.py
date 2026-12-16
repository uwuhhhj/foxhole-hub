import hashlib
import secrets
from collections import OrderedDict
from threading import Lock
from time import monotonic
from typing import Annotated, Literal

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, SecretStr

from .db import connect

router = APIRouter(prefix="/auth", tags=["auth"])
attempts = OrderedDict()
guard = Lock()


def throttle(request: Request):
    # 单进程部署。限制昂贵的 bcrypt 调用次数，并限制内存占用。
    registration = request.url.path.endswith("/register")
    key = (request.client.host if request.client else "", registration)
    now = monotonic()
    with guard:
        start, count = attempts.pop(key, (now, 0))
        if now - start >= 60:
            start, count = now, 0
        attempts[key] = (start, count + 1)
        if len(attempts) > 4096:
            attempts.popitem(last=False)
        if count >= (6 if registration else 30):
            raise HTTPException(429, "try_later", headers={"Retry-After": "60"})


def admin(user):
    if user["role"] != "admin":
        raise HTTPException(403, "admin_required")


def matches(password: SecretStr, hashed: str):
    # 保持旧 pgcrypto bcrypt 的 72 字节截断行为。
    return bcrypt.checkpw(password.get_secret_value().encode()[:72], hashed.encode())


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_]{3,20}$")
    password: SecretStr = Field(min_length=1, max_length=72)


class Registration(Credentials):
    password: SecretStr = Field(min_length=8, max_length=72)
    game_name: str = Field(min_length=2, max_length=20)


class PasswordChange(BaseModel):
    current_password: SecretStr = Field(min_length=1, max_length=72)
    new_password: SecretStr = Field(min_length=8, max_length=72)


class Profile(BaseModel):
    username: str
    role: Literal["admin", "member"]
    game_name: str
    member_id: str | None


class LoginResult(BaseModel):
    token: str
    profile: Profile


class Member(BaseModel):
    id: str
    name: str


class Directory(BaseModel):
    accounts: list[Profile]
    members: list[Member]


class AccessChange(BaseModel):
    role: Literal["admin", "member"]
    member_id: str | None
    current_password: SecretStr = Field(min_length=1, max_length=72)
    previous_role: Literal["admin", "member"]
    previous_member_id: str | None


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def current(auth: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]):
    with connect() as db:
        user = db.execute(
            """SELECT a.id,username,game_name,role,member_id,s.digest FROM sessions s
   JOIN accounts a ON a.id=s.account_id WHERE digest=%s AND expires>now()""",
            (digest(auth.credentials),),
        ).fetchone()
        if not user:
            raise HTTPException(401, "session_invalid")
        return user


User = Annotated[dict, Depends(current)]


@router.get("/me", response_model=Profile)
def me(user: User):
    return user


class NameChange(BaseModel):
    game_name: str = Field(min_length=2, max_length=20)


@router.patch("/me", response_model=Profile)
def rename(body: NameChange, user: User):
    """修改自己的游戏名称。成员绑定不变，管理员核实后另行调整。"""
    name = body.game_name.strip()
    if len(name) < 2:
        raise HTTPException(422, "invalid_registration")
    with connect() as db:
        db.execute("UPDATE accounts SET game_name=%s WHERE id=%s", (name, user["id"]))
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'rename')",
            (user["id"], user["id"]),
        )
        return db.execute(
            "SELECT username,role,game_name,member_id FROM accounts WHERE id=%s", (user["id"],)
        ).fetchone()


@router.post("/register", status_code=201, response_model=Profile, dependencies=[Depends(throttle)])
def register(body: Registration):
    password = body.password.get_secret_value().encode()
    name = body.game_name.strip()
    if len(password) > 72 or len(name) < 2:
        raise HTTPException(422, "invalid_registration")
    hashed = bcrypt.hashpw(password, bcrypt.gensalt()).decode()
    try:
        with connect() as db:
            return db.execute(
                """INSERT INTO accounts(username,pwd_hash,game_name) VALUES(%s,%s,%s)
    RETURNING username,role,game_name,member_id""",
                (body.username.lower(), hashed, name),
            ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "username_taken") from None


@router.post("/login", response_model=LoginResult, dependencies=[Depends(throttle)])
def login(body: Credentials, response: Response):
    with connect() as db:
        row = db.execute(
            """SELECT *,locked_until>now() AS locked FROM accounts
   WHERE username=%s FOR UPDATE""",
            (body.username.lower(),),
        ).fetchone()
        if row and not row["locked"]:
            if matches(body.password, row["pwd_hash"]):
                token = secrets.token_urlsafe(32)
                db.execute(
                    "UPDATE accounts SET failed_attempts=0,locked_until=NULL,last_login=now() WHERE id=%s",
                    (row["id"],),
                )
                db.execute("DELETE FROM sessions WHERE expires<=now()")
                db.execute(
                    "INSERT INTO sessions VALUES(%s,%s,now()+interval '12 hours')",
                    (digest(token), row["id"]),
                )
                response.headers["Cache-Control"] = "no-store"
                return {"profile": row, "token": token}
            db.execute(
                """UPDATE accounts SET failed_attempts=CASE WHEN failed_attempts>=4 THEN 0
                ELSE failed_attempts+1 END,
                locked_until=CASE WHEN failed_attempts>=4 THEN now()+interval '15 minutes' END WHERE id=%s""",
                (row["id"],),
            )
    raise HTTPException(401, "invalid_login")


@router.post("/logout", status_code=204)
def logout(user: User):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE digest=%s", (user["digest"],))


@router.post("/password", status_code=204, dependencies=[Depends(throttle)])
def password(body: PasswordChange, user: User):
    raw = body.new_password.get_secret_value().encode()
    if len(raw) > 72:
        raise HTTPException(422, "password_too_long")
    with connect() as db:
        account = db.execute(
            "SELECT pwd_hash FROM accounts WHERE id=%s FOR UPDATE", (user["id"],)
        ).fetchone()
        if not matches(body.current_password, account["pwd_hash"]):
            raise HTTPException(403, "incorrect_password")
        db.execute(
            """UPDATE accounts SET pwd_hash=%s, failed_attempts=0, locked_until=NULL
               WHERE id=%s""",
            (bcrypt.hashpw(raw, bcrypt.gensalt()).decode(), user["id"]),
        )
        db.execute("DELETE FROM sessions WHERE account_id=%s", (user["id"],))
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'password')",
            (user["id"], user["id"]),
        )


@router.get("/accounts", response_model=Directory)
def directory(user: User):
    admin(user)
    with connect() as db:
        return {
            "accounts": db.execute(
                "SELECT username,game_name,role,member_id FROM accounts ORDER BY username"
            ).fetchall(),
            "members": db.execute("SELECT id,name FROM members ORDER BY name,id").fetchall(),
        }


@router.put("/accounts/{username}", response_model=Profile, dependencies=[Depends(throttle)])
def access(username: str, body: AccessChange, user: User):
    admin(user)
    with connect() as db:
        # 按相同顺序锁定操作人和目标，避免并发互相降权。
        rows = db.execute(
            """SELECT id,username,role,member_id,pwd_hash FROM accounts
               WHERE id=%s OR username=%s ORDER BY id FOR UPDATE""",
            (user["id"], username),
        ).fetchall()
        actor = next(r for r in rows if r["id"] == user["id"])
        admin(actor)
        if not matches(body.current_password, actor["pwd_hash"]):
            raise HTTPException(403, "incorrect_password")
        target = next((r for r in rows if r["username"] == username), None)
        if not target:
            raise HTTPException(404, "account_missing")
        if actor == target and body.role != "admin":
            raise HTTPException(409, "own_role")
        if (target["role"], target["member_id"]) != (body.previous_role, body.previous_member_id):
            raise HTTPException(409, "account_conflict")
        if (
            body.member_id is not None
            and not db.execute("SELECT 1 FROM members WHERE id=%s", (body.member_id,)).fetchone()
        ):
            raise HTTPException(422, "member_missing")
        try:
            result = db.execute(
                """UPDATE accounts SET role=%s,member_id=%s WHERE id=%s
                   RETURNING username,game_name,role,member_id""",
                (body.role, body.member_id, target["id"]),
            ).fetchone()
        except UniqueViolation:
            raise HTTPException(409, "member_taken") from None
        if body.role != target["role"]:
            db.execute("DELETE FROM sessions WHERE account_id=%s", (target["id"],))
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,%s)",
            (user["id"], target["id"], "access:" + body.role),
        )
        return result
