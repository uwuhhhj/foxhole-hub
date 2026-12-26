import hashlib
import os
import secrets
from collections import OrderedDict
from datetime import datetime
from queue import SimpleQueue
from threading import Lock
from time import monotonic
from typing import Annotated, Literal

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, SecretStr

from .db import connect

router = APIRouter(prefix="/auth", tags=["auth"])
attempts = OrderedDict()
guard = Lock()
# 资格或游戏名有变化的账号 id，提交事务后放入，由 case.py 的后台线程同步到 CASE。
roster_changes = SimpleQueue()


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


Role = Literal["guest", "member", "admin", "super_admin"]
# 管理员能管理的角色：访客和普通成员。其余角色只有超级管理员能管理。
MANAGED = ("guest", "member")


def mask_qq(qq: str | None) -> str | None:
    """他人的 QQ 只有超级管理员能看全，其余只给首尾各两位，例如 23****51。"""
    return qq and qq[:2] + "*" * (len(qq) - 4) + qq[-2:]


def shown(row, user):
    """按查看人决定是否打码；本人的资料照常完整显示。"""
    if row and user["role"] != "super_admin" and row["username"] != user["username"]:
        return {**row, "qq": mask_qq(row["qq"])}
    return row


QQ = r"^[1-9][0-9]{4,11}$"


def admin(user):
    if user["role"] not in ("admin", "super_admin"):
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
    qq: str | None = Field(None, pattern=QQ)


class PasswordChange(BaseModel):
    current_password: SecretStr = Field(min_length=1, max_length=72)
    new_password: SecretStr = Field(min_length=8, max_length=72)


class Profile(BaseModel):
    """账号的显示名就是游戏名称；member_id 是审核通过时自动分配的成员编号，访客可能还没有。"""

    username: str
    role: Role
    game_name: str
    member_id: str | None
    qq: str | None


PROFILE = "SELECT a.username,a.role,a.game_name,a.member_id,a.qq FROM accounts a "


class LoginResult(BaseModel):
    token: str
    profile: Profile


class AccountRow(Profile):
    last_login: datetime | None
    disabled: bool


class Directory(BaseModel):
    accounts: list[AccountRow]


class AccessChange(BaseModel):
    """改角色。改为访客以外的角色时，还没有编号的账号自动分配下一个成员编号；编号随账号保留。"""

    role: Role
    current_password: SecretStr = Field(min_length=1, max_length=72)
    previous_role: Role


def revoke_devices(db, account_id):
    db.execute(
        "UPDATE devices SET revoked_at=now() WHERE account_id=%s AND revoked_at IS NULL",
        (account_id,),
    )


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


DEVICE_PREFIX = "fhd_"


def principal(auth: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]):
    """会话令牌或桌面设备令牌。每次请求读取账号当前角色，撤销和改权立即生效。"""
    token = auth.credentials
    fields = "a.id,a.username,a.game_name,a.role,a.member_id,a.qq"
    with connect() as db:
        if token.startswith(DEVICE_PREFIX):
            user = db.execute(
                f"""SELECT {fields},d.id AS device_id FROM devices d
   JOIN accounts a ON a.id=d.account_id
   WHERE d.digest=%s AND d.revoked_at IS NULL AND a.disabled_at IS NULL""",
                (digest(token),),
            ).fetchone()
            if not user:
                raise HTTPException(401, "device_invalid")
            db.execute(
                """UPDATE devices SET last_used_at=now() WHERE id=%s
   AND (last_used_at IS NULL OR last_used_at<now()-interval '1 minute')""",
                (user["device_id"],),
            )
            return {**user, "digest": None, "via_device": True}
        user = db.execute(
            f"""SELECT {fields},s.digest FROM sessions s
   JOIN accounts a ON a.id=s.account_id
   WHERE digest=%s AND expires>now() AND a.disabled_at IS NULL""",
            (digest(token),),
        ).fetchone()
        if not user:
            raise HTTPException(401, "session_invalid")
        return {**user, "device_id": None, "via_device": False}


def no_guest(user):
    # 访客等待管理员审核，只能查看和修改本人账号。
    if user["role"] == "guest":
        raise HTTPException(403, "guest_pending")
    return user


def own(user: Annotated[dict, Depends(principal)]):
    """本人账号操作：只接受网页会话，访客也可以。"""
    if user["via_device"]:
        raise HTTPException(403, "device_not_allowed")
    return user


def current(user: Annotated[dict, Depends(principal)]):
    # 默认只接受网页会话且不是访客。设备令牌仅用于显式声明 DeviceUser 的库存接口。
    return no_guest(own(user))


def device_user(user: Annotated[dict, Depends(principal)]):
    return no_guest(user)


User = Annotated[dict, Depends(current)]
Own = Annotated[dict, Depends(own)]
DeviceUser = Annotated[dict, Depends(device_user)]


@router.get("/me", response_model=Profile)
def me(user: Annotated[dict, Depends(principal)]):
    """访客和设备令牌也可读取，用于恢复身份和显示等待审核。"""
    return user


class ProfileChange(BaseModel):
    """只提交要改的字段。qq 为 null 时清除。"""

    game_name: str | None = Field(None, min_length=2, max_length=20)
    qq: str | None = Field(None, pattern=QQ)


def apply_profile(db, body: ProfileChange, target: dict, fields: set[str]):
    """写入资料并返回是否有变化。game_name 由调用方决定是否允许。"""
    changed = False
    if "game_name" in fields and body.game_name is not None:
        name = body.game_name.strip()
        if len(name) < 2:
            raise HTTPException(422, "invalid_registration")
        try:
            db.execute("UPDATE accounts SET game_name=%s WHERE id=%s", (name, target["id"]))
        except UniqueViolation:
            raise HTTPException(409, "game_name_taken") from None
        changed = True
    if "qq" in fields:
        db.execute("UPDATE accounts SET qq=%s WHERE id=%s", (body.qq, target["id"]))
        changed = True
    return changed


@router.patch("/me", response_model=Profile)
def update_me(body: ProfileChange, user: Own):
    """修改自己的游戏名称和 QQ。成员编号不变。"""
    fields = body.model_fields_set
    with connect() as db:
        target = db.execute(
            "SELECT id,member_id FROM accounts WHERE id=%s FOR UPDATE", (user["id"],)
        ).fetchone()
        if apply_profile(db, body, target, fields):
            action = "rename" if fields == {"game_name"} else "profile"
            db.execute(
                "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,%s)",
                (user["id"], user["id"], action),
            )
        found = db.execute(PROFILE + "WHERE a.id=%s", (user["id"],)).fetchone()
    if "game_name" in fields:
        roster_changes.put(user["id"])
    return found


@router.post("/register", status_code=201, response_model=Profile, dependencies=[Depends(throttle)])
def register(body: Registration):
    """新账号是访客，管理员核实后改为成员。"""
    password = body.password.get_secret_value().encode()
    name = body.game_name.strip()
    if len(password) > 72 or len(name) < 2:
        raise HTTPException(422, "invalid_registration")
    hashed = bcrypt.hashpw(password, bcrypt.gensalt()).decode()
    try:
        with connect() as db:
            db.execute(
                """INSERT INTO accounts(username,pwd_hash,game_name,qq,role)
                   VALUES(%s,%s,%s,%s,'guest')""",
                (body.username.lower(), hashed, name, body.qq),
            )
            return db.execute(
                PROFILE + "WHERE a.username=%s AND a.deleted_at IS NULL", (body.username.lower(),)
            ).fetchone()
    except UniqueViolation as e:
        same_name = e.diag.constraint_name == "accounts_game_name_live"
        raise HTTPException(409, "game_name_taken" if same_name else "username_taken") from None


@router.post("/login", response_model=LoginResult, dependencies=[Depends(throttle)])
def login(body: Credentials, response: Response):
    with connect() as db:
        row = db.execute(
            """SELECT *,locked_until>now() AS locked FROM accounts
   WHERE username=%s AND deleted_at IS NULL FOR UPDATE""",
            (body.username.lower(),),
        ).fetchone()
        if row and not row["locked"]:
            if matches(body.password, row["pwd_hash"]):
                if row["disabled_at"]:
                    raise HTTPException(403, "account_disabled")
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
                profile = db.execute(PROFILE + "WHERE a.id=%s", (row["id"],)).fetchone()
                return {"profile": profile, "token": token}
            db.execute(
                """UPDATE accounts SET failed_attempts=CASE WHEN failed_attempts>=4 THEN 0
                ELSE failed_attempts+1 END,
                locked_until=CASE WHEN failed_attempts>=4 THEN now()+interval '15 minutes' END WHERE id=%s""",
                (row["id"],),
            )
    raise HTTPException(401, "invalid_login")


@router.post("/logout", status_code=204)
def logout(user: Own):
    with connect() as db:
        db.execute("DELETE FROM sessions WHERE digest=%s", (user["digest"],))


@router.post("/password", status_code=204, dependencies=[Depends(throttle)])
def password(body: PasswordChange, user: Own):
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
        revoke_devices(db, user["id"])
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'password')",
            (user["id"], user["id"]),
        )


@router.get("/accounts", response_model=Directory)
def directory(user: User):
    admin(user)
    with connect() as db:
        rows = db.execute(
            """SELECT a.username,a.game_name,a.role,a.member_id,a.qq,
                   a.last_login,a.disabled_at IS NOT NULL AS disabled
                   FROM accounts a
                   WHERE a.deleted_at IS NULL AND (%s OR a.role IN ('guest','member') OR a.id=%s)
                   ORDER BY a.role='guest' DESC,a.username""",
            (user["role"] == "super_admin", user["id"]),
        ).fetchall()
        return {"accounts": [shown(r, user) for r in rows]}


class AccountEvent(BaseModel):
    id: int
    at: datetime
    actor: str
    target: str
    action: str
    previous_role: Role | None
    target_role: Role | None


@router.get("/account-events", response_model=list[AccountEvent])
def account_events(
    user: User,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    before_id: Annotated[int | None, Query(gt=0, le=9223372036854775807)] = None,
):
    """按事件编号倒序。管理员仅可查看当时目标为普通成员且未改权的记录。"""
    admin(user)
    with connect() as db:
        return db.execute(
            """SELECT e.id,e.at,a.username AS actor,t.username AS target,e.action,
                      e.previous_role,e.target_role
               FROM account_events e JOIN accounts a ON a.id=e.actor
               JOIN accounts t ON t.id=e.target
               WHERE (%s OR (e.previous_role IN ('guest','member')
                             AND e.target_role IN ('guest','member')))
               AND (%s::bigint IS NULL OR e.id < %s)
               ORDER BY e.id DESC LIMIT %s""",
            (user["role"] == "super_admin", before_id, before_id, limit),
        ).fetchall()


class StatusChange(BaseModel):
    disabled: bool
    current_password: SecretStr = Field(min_length=1, max_length=72)


def lock_accounts(db, user, username, password):
    db.execute("SELECT pg_advisory_xact_lock(4207018)")
    # 按相同顺序锁定操作人和目标，避免并发互相降权。
    rows = db.execute(
        """SELECT id,username,game_name,role,member_id,pwd_hash,disabled_at,deleted_at FROM accounts
           WHERE id=%s OR (username=%s AND deleted_at IS NULL) ORDER BY id FOR UPDATE""",
        (user["id"], username),
    ).fetchall()
    actor = next(r for r in rows if r["id"] == user["id"])
    if (
        actor["disabled_at"] is not None
        or not db.execute(
            "SELECT 1 FROM sessions WHERE account_id=%s AND digest=%s AND expires>now()",
            (actor["id"], user["digest"]),
        ).fetchone()
    ):
        raise HTTPException(401, "session_invalid")
    admin(actor)
    if not matches(password, actor["pwd_hash"]):
        raise HTTPException(403, "incorrect_password")
    target = next((r for r in rows if r["username"] == username), None)
    if not target or target["deleted_at"] is not None:
        raise HTTPException(404, "account_missing")
    # 唯一可管理超级管理员的是另一名已锁定、启用中的超级管理员。
    if actor["role"] != "super_admin" and target["role"] not in MANAGED and actor != target:
        raise HTTPException(403, "super_admin_required")
    return actor, target


@router.put("/accounts/{username}/status", status_code=204, dependencies=[Depends(throttle)])
def status(username: str, body: StatusChange, user: User):
    """停用或启用账号。停用立即撤销其会话和同步设备；不能停用自己。"""
    admin(user)
    with connect() as db:
        _, target = lock_accounts(db, user, username, body.current_password)
        if target["id"] == user["id"]:
            raise HTTPException(409, "own_role")
        db.execute(
            "UPDATE accounts SET disabled_at=CASE WHEN %s THEN coalesce(disabled_at,now()) END WHERE id=%s",
            (body.disabled, target["id"]),
        )
        if body.disabled:
            db.execute("DELETE FROM sessions WHERE account_id=%s", (target["id"],))
            revoke_devices(db, target["id"])
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,%s)",
            (user["id"], target["id"], "disable" if body.disabled else "enable"),
        )
    roster_changes.put(target["id"])


class AccountDelete(BaseModel):
    current_password: SecretStr = Field(min_length=1, max_length=72)


@router.delete("/accounts/{username}", status_code=204, dependencies=[Depends(throttle)])
def delete_account(username: str, body: AccountDelete, user: User):
    """删除已停用的账号：从账号管理中移除，不能再恢复或登录。操作记录、任务等仍按原游戏名显示，
    成员编号不再分配给别人，用户名释放后可重新注册。管理范围同停用，不能删除自己。"""
    admin(user)
    with connect() as db:
        _, target = lock_accounts(db, user, username, body.current_password)
        if target["id"] == user["id"]:
            raise HTTPException(409, "own_role")
        if target["disabled_at"] is None:
            raise HTTPException(409, "account_active")
        db.execute("UPDATE accounts SET deleted_at=now() WHERE id=%s", (target["id"],))
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'delete')",
            (user["id"], target["id"]),
        )


@router.put("/accounts/{username}", response_model=Profile, dependencies=[Depends(throttle)])
def access(username: str, body: AccessChange, user: User):
    admin(user)
    with connect() as db:
        actor, target = lock_accounts(db, user, username, body.current_password)
        if actor == target and body.role != actor["role"]:
            raise HTTPException(409, "own_role")
        if actor["role"] != "super_admin" and (actor == target or body.role not in MANAGED):
            raise HTTPException(403, "super_admin_required")
        if target["role"] != body.previous_role:
            raise HTTPException(409, "account_conflict")
        if body.role == target["role"]:
            return shown(db.execute(PROFILE + "WHERE a.id=%s", (target["id"],)).fetchone(), user)
        member_id = target["member_id"]
        if body.role != "guest" and member_id is None:
            member_id = new_member(db, target["game_name"])
        db.execute(
            "UPDATE accounts SET role=%s,member_id=%s WHERE id=%s",
            (body.role, member_id, target["id"]),
        )
        # 访客转为成员是提权，保留登录，等待页可直接进入；其余改权都要重新登录。
        if (target["role"], body.role) != ("guest", "member"):
            db.execute("DELETE FROM sessions WHERE account_id=%s", (target["id"],))
            revoke_devices(db, target["id"])
        db.execute(
            "INSERT INTO account_events(actor,target,action,previous_role) VALUES(%s,%s,%s,%s)",
            (user["id"], target["id"], "access:" + body.role, target["role"]),
        )
        found = db.execute(PROFILE + "WHERE a.id=%s", (target["id"],)).fetchone()
    roster_changes.put(target["id"])
    return shown(found, user)


def new_member(db, name: str) -> str:
    """按已有编号的前缀和最大序号分配新编号，例如 CIA-037 之后是 CIA-038。
    members 表保留旧站名册，新编号也登记在这里以免重号；name 只是登记时的游戏名。"""
    db.execute("SELECT pg_advisory_xact_lock(4207021)")
    rows = db.execute(
        """SELECT substring(id FROM '^(.*?)[0-9]+$') AS prefix,
                  length(substring(id FROM '[0-9]+$')) AS width,
                  substring(id FROM '[0-9]+$')::bigint AS n
           FROM members WHERE id ~ '[0-9]+$' ORDER BY n DESC, id LIMIT 1"""
    ).fetchone()
    if rows:
        prefix, width, n = rows["prefix"], rows["width"], rows["n"] + 1
    else:
        prefix, width, n = os.getenv("HUB_REGIMENT", "HQ") + "-", 3, 1
    member_id = f"{prefix}{n:0{width}d}"
    db.execute("INSERT INTO members(id,name) VALUES(%s,%s)", (member_id, name[:30]))
    return member_id


class ProfileEdit(ProfileChange):
    """超级管理员修改他人的 QQ，游戏名称由本人修改。"""

    game_name: None = None


@router.put("/accounts/{username}/profile", response_model=Profile)
def edit_profile(username: str, body: ProfileEdit, user: User):
    if user["role"] != "super_admin":
        raise HTTPException(403, "super_admin_required")
    fields = body.model_fields_set - {"game_name"}
    with connect() as db:
        target = db.execute(
            "SELECT id,member_id FROM accounts WHERE username=%s AND deleted_at IS NULL FOR UPDATE",
            (username,),
        ).fetchone()
        if not target:
            raise HTTPException(404, "account_missing")
        if apply_profile(db, body, target, fields):
            db.execute(
                "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'profile')",
                (user["id"], target["id"]),
            )
        return db.execute(PROFILE + "WHERE a.id=%s", (target["id"],)).fetchone()
