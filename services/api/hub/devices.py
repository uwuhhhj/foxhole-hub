"""桌面同步客户端的设备授权。令牌只在创建时返回一次，服务端只存摘要。"""

import secrets
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, StringConstraints

from .auth import DEVICE_PREFIX, User, admin, digest
from .db import connect
from .inventory import Input

router = APIRouter(prefix="/devices", tags=["devices"])
LIMIT = 20
QUERY = """SELECT d.id::text AS id,d.name,a.username,d.created_at,d.last_used_at FROM devices d
 JOIN accounts a ON a.id=d.account_id WHERE d.revoked_at IS NULL """


class DeviceName(Input):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class Device(BaseModel):
    id: str
    name: str
    username: str
    created_at: AwareDatetime
    last_used_at: AwareDatetime | None


class NewDevice(Device):
    token: str


@router.post("", response_model=NewDevice, status_code=201)
def create(body: DeviceName, user: User, response: Response):
    token = DEVICE_PREFIX + secrets.token_urlsafe(32)
    with connect() as db:
        # 锁定账号行，避免并发创建越过上限。
        db.execute("SELECT 1 FROM accounts WHERE id=%s FOR UPDATE", (user["id"],))
        if not db.execute(
            "SELECT 1 FROM sessions WHERE account_id=%s AND digest=%s AND expires>now()",
            (user["id"], user["digest"]),
        ).fetchone():
            raise HTTPException(401, "session_invalid")
        count = db.execute(
            "SELECT count(*) AS n FROM devices WHERE account_id=%s AND revoked_at IS NULL",
            (user["id"],),
        ).fetchone()["n"]
        if count >= LIMIT:
            raise HTTPException(409, "too_many_devices")
        new_id = db.execute(
            "INSERT INTO devices(account_id,name,digest) VALUES(%s,%s,%s) RETURNING id",
            (user["id"], body.name, digest(token)),
        ).fetchone()["id"]
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'device:create')",
            (user["id"], user["id"]),
        )
        row = db.execute(QUERY + "AND d.id=%s", (new_id,)).fetchone()
    response.headers["Cache-Control"] = "no-store"
    return {**row, "token": token}


@router.get("", response_model=list[Device])
def devices(user: User, everyone: Annotated[bool, Query(alias="all")] = False):
    """本人有效设备。all=true 返回管理范围内及本人的设备。"""
    with connect() as db:
        if everyone:
            admin(user)
            return db.execute(
                QUERY
                + "AND (%s OR a.role IN ('guest','member') OR a.id=%s)"
                + " ORDER BY a.username,d.created_at",
                (user["role"] == "super_admin", user["id"]),
            ).fetchall()
        return db.execute(
            QUERY + "AND d.account_id=%s ORDER BY d.created_at", (user["id"],)
        ).fetchall()


@router.delete("/{device_id}", status_code=204)
def revoke(device_id: str, user: User):
    with connect() as db:
        row = db.execute(
            """SELECT d.account_id,a.role FROM devices d JOIN accounts a ON a.id=d.account_id
               WHERE d.id::text=%s AND d.revoked_at IS NULL FOR UPDATE OF a""",
            (device_id,),
        ).fetchone()
        if not row:
            raise HTTPException(404, "device_missing")
        if row["account_id"] != user["id"]:
            admin(user)
            if user["role"] != "super_admin" and row["role"] not in ("guest", "member"):
                raise HTTPException(403, "super_admin_required")
        if not db.execute(
            "UPDATE devices SET revoked_at=now() WHERE id::text=%s AND revoked_at IS NULL",
            (device_id,),
        ).rowcount:
            raise HTTPException(404, "device_missing")
        db.execute(
            "INSERT INTO account_events(actor,target,action) VALUES(%s,%s,'device:revoke')",
            (user["id"], row["account_id"]),
        )
