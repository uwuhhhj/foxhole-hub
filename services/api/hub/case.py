"""CASE 合作组：成员用验证码登录 CASE，并把有资格的成员名单同步过去。

判断规则照搬 HeyBox × CASE 独立部署版（preview.mjs、sync.mjs、partner.mjs），阈值不要放宽。
合作组接口的要求见 docs/case.md。资格就是本站角色：启用中且不是访客。交给 CASE 的 user_id 是账号 UUID 的十进制写法，不另存对照表。
没有人工放行开关：被拦下时先核对原因，处理后重新同步。密钥和验证码不写日志、不返回给网页。
"""

import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import UTC, datetime
from queue import Empty
from threading import Lock, Thread
from time import monotonic
from typing import Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import User, admin, roster_changes, throttle
from .db import connect

router = APIRouter(prefix="/case", tags=["case"])
logger = logging.getLogger(__name__)
HOSTS = {
    "staging": "https://staging-case.killwarden.com",
    "production": "https://case.killwarden.com",
}
KEYS = {"staging": "CASE_TEST_KEY", "production": "CASE_LIVE_KEY"}
INTERVAL = 900
# 每个账号 10 分钟内最多填错 10 次验证码。
WRONG_LIMIT, WRONG_WINDOW = 10, 600
wrong: dict = {}
running = Lock()
# 最近一次同步的结果，只在本进程内保留；重启后下一轮定时同步会重新写入。
last: dict | None = None


class Stop(Exception):
    """停止并等人核查。code 给网页，reasons 写明原因。"""

    def __init__(self, code, reasons=(), report=None):
        super().__init__(code)
        self.code, self.reasons, self.report = code, list(reasons), report


class Config:
    def __init__(self):
        self.environment = os.getenv("CASE_ENVIRONMENT") or "staging"
        self.group = os.getenv("CASE_GROUP", "").strip()
        self.write = os.getenv("CASE_WRITE") == "true"
        name = KEYS.get(self.environment)
        self.key = os.getenv(name, "").strip() if name else ""
        self.host = HOSTS.get(self.environment, "")
        self.missing = [
            label
            for label, bad in (
                ("CASE_ENVIRONMENT", not name),
                ("CASE_GROUP", not self.group),
                (name, name and not re.fullmatch(r"casepk_[\w-]+", self.key, re.ASCII)),
            )
            if bad
        ]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # 不把密钥带到别的地址


opener = urllib.request.build_opener(NoRedirect)


def call(cfg, method, path, body=None):
    if cfg.missing:
        raise Stop("case_unconfigured")
    if method != "GET" and not cfg.write:
        raise Stop("case_read_only")
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
    request = urllib.request.Request(
        cfg.host + "/api/partner/v1" + path,
        data=data,
        method=method,
        headers={
            "Authorization": "Bearer " + cfg.key,
            "Content-Type": "application/json",
            # CASE 前面的防护会拦下 Python 默认的 User-Agent。
            "User-Agent": "case-partner-client/1.0",
        },
    )
    try:
        with opener.open(request, timeout=12) as r:
            found = json.load(r)
            if r.status != 200:
                raise Stop("case_error")
    except urllib.error.HTTPError as e:
        raise Stop(
            {
                401: "case_bad_key",
                403: "case_group_not_approved",
                404: "case_unknown_code",
                409: "case_code_used",
                410: "case_code_expired",
            }.get(e.code, "case_error")
        ) from None
    except OSError, ValueError:
        raise Stop("case_error") from None
    good = isinstance(found, dict) and (
        isinstance(found.get("members"), list) if method == "GET" else found.get("ok") is True
    )
    if not good:
        raise Stop("case_error")
    return found


def remote_members(cfg):
    """读取并核对 CASE 上的名单，返回 {user_id: (name, moderator)}。"""
    found = call(cfg, "GET", "/members")
    if found.get("group") != cfg.group:
        raise Stop("case_group_mismatch")
    members = {}
    for m in found["members"]:
        ok = (
            isinstance(m, dict)
            and isinstance(m.get("user_id"), str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", m["user_id"])
            and m["user_id"] not in members
            and isinstance(m.get("name"), str)
            and m["name"].strip()
            and isinstance(m.get("moderator"), bool)
        )
        if not ok:
            raise Stop("case_bad_roster", ["CASE 返回的成员字段异常或 ID 重复"])
        members[m["user_id"]] = (m["name"], m["moderator"])
    return members


def case_id(account_id):
    return str(account_id.int)


def case_name(name):
    return name.strip()[:80]


def roster():
    with connect() as db:
        rows = db.execute(
            """SELECT id,game_name FROM accounts
               WHERE role<>'guest' AND disabled_at IS NULL AND deleted_at IS NULL"""
        ).fetchall()
    found = {case_id(r["id"]): case_name(r["game_name"]) for r in rows}
    if not all(found.values()):
        raise Stop("case_bad_roster", ["有成员缺少游戏名称"])
    return found


def payload(local):
    return {"members": [{"user_id": k, "name": v} for k, v in local.items()]}


def compare(local, remote):
    add = [v for k, v in local.items() if k not in remote]
    remove = [v[0] for k, v in remote.items() if k not in local]
    update = [
        f"{remote[k][0]} → {v}" for k, v in local.items() if k in remote and remote[k][0] != v
    ]
    warnings = []
    if not local or len(local) > 20000:
        warnings.append("授权人数为空或超过 20000")
    if remove and (len(remove) >= 5 or len(remove) / len(remote) >= 0.1):
        warnings.append("一次移除达到 5 人或 CASE 现有人数的 10%")
    if any(moderator for _, moderator in remote.values()):
        warnings.append("CASE 名单里有管理员，需先核对权限保留方式")
    if remote and len(add) > len(remote):
        warnings.append("新增人数超过 CASE 现有人数")
    if len(json.dumps(payload(local), ensure_ascii=False).encode()) > 4_000_000:
        warnings.append("名单超过 4 MB")
    return {
        "eligible": len(local),
        "remote": len(remote),
        "unchanged": len(local) - len(add) - len(update),
        "add": sorted(add),
        "remove": sorted(remove),
        "update": sorted(update),
        "warnings": warnings,
    }


def scan(cfg):
    """本站名单和 CASE 名单各读两次，期间有任何变化就停止。"""
    before, first = remote_members(cfg), roster()
    after, second = remote_members(cfg), roster()
    if before != after or first != second:
        raise Stop("case_changed", ["核对期间名单有变化，请重试"])
    return second, compare(second, after)


def sync(cfg, trigger, expected=None):
    """通过全部核查后完整上传，没有差异也上传（CASE 要求至少每 15 分钟一次）。"""
    if cfg.missing:
        raise Stop("case_unconfigured")
    if not cfg.write:
        raise Stop("case_read_only")
    local, report = scan(cfg)
    reasons = list(report["warnings"])
    if trigger == "init":
        if report["remote"]:
            reasons.append("初始化只能用于空的合作组")
        if report["eligible"] != expected:
            reasons.append("合格人数与刚核对的人数不一致")
    else:
        if not report["remote"]:
            reasons.append("CASE 合作组为空，需先核对并初始化")
        if len(report["add"]) >= 20:
            reasons.append("一次新增达到 20 人")
    if reasons:
        raise Stop("case_guard", reasons, report)
    try:
        call(cfg, "PUT", "/members", payload(local))
        after = compare(local, remote_members(cfg))
    except Stop as e:
        raise Stop(e.code, ["上传没有得到确认，名单可能已写入，请重新核对差异"], report) from None
    if after["warnings"] or after["unchanged"] != after["eligible"] or after["remove"]:
        raise Stop("case_mismatch", ["上传后 CASE 名单与本站不一致"], after)
    return report


def run(trigger, expected=None):
    """执行一次同步并记下结果。手动、定时和初始化共用一把锁，不会同时跑。"""
    global last
    if not running.acquire(blocking=False):
        raise Stop("case_busy")
    try:
        code, reasons = None, []
        try:
            report = sync(Config(), trigger, expected)
        except Stop as e:
            code, reasons, report = e.code, e.reasons, e.report
        except psycopg.Error:
            code, reasons, report = "case_error", ["读取本站名单失败"], None
        last = {
            "at": datetime.now(UTC),
            "trigger": trigger,
            "code": code,
            "reasons": reasons,
            "report": report,
        }
        if code:
            counts = report and {
                k: len(v) if isinstance(v, list) else v
                for k, v in report.items()
                if k != "warnings"
            }
            logger.warning("case_sync_stopped %s %s %s", trigger, code, counts)
            raise Stop(code, reasons, report)
        return last
    finally:
        running.release()


def remove(pending):
    """把 pending 里已失去资格的账号逐个移出 CASE，处理完的从 pending 去掉。

    与同步共用一把锁，免得正在上传的旧名单又把人加回去。
    """
    with running:
        cfg, local = Config(), roster()
        for account in list(pending):
            if case_id(account) not in local:
                call(cfg, "DELETE", "/members/" + case_id(account))
            pending.discard(account)


def loop():
    """每 15 分钟同步一次；账号有变化时立即移除失去资格的人并同步。收到 None 退出。"""
    pending = set()
    while True:
        wait = INTERVAL - datetime.now(UTC).timestamp() % INTERVAL
        found = []
        try:
            # 移除失败的一分钟后重试。
            found.append(roster_changes.get(timeout=min(wait, 60) if pending else wait))
            while True:
                found.append(roster_changes.get_nowait())
        except Empty:
            pass
        if None in found:
            return
        pending.update(found)
        cfg = Config()
        if not cfg.write or cfg.missing:
            pending.clear()
            continue
        steps = [lambda: remove(pending)] if pending else []
        for step in [*steps, lambda: run("auto")]:
            try:
                step()
            except Stop as e:  # 同步被拦下的原因另记入 last
                logger.warning("case_round_stopped %s", e.code)
            except Exception as e:  # noqa: BLE001 - 单轮失败不能让定时任务退出
                logger.error("case_round_failed %s", type(e).__name__)


def start():
    Thread(target=loop, name="case-sync", daemon=True).start()


def stop():
    roster_changes.put(None)


def refuse(e):
    # 409 归为正常拒绝；CASE 不可用或密钥有问题算需要排查的报错。
    trouble = {"case_error", "case_bad_key", "case_group_not_approved", "case_group_mismatch"}
    return HTTPException(502 if e.code in trouble else 409, e.code)


class Report(BaseModel):
    eligible: int
    remote: int
    unchanged: int
    add: list[str]
    remove: list[str]
    update: list[str]
    warnings: list[str]


class Outcome(BaseModel):
    at: datetime
    trigger: Literal["auto", "manual", "init"]
    code: str | None
    reasons: list[str]
    report: Report | None


class CaseInfo(BaseModel):
    host: str
    login: bool


class CaseStatus(BaseModel):
    environment: str
    group: str
    write: bool
    missing: list[str]
    last: Outcome | None


class LoginCode(BaseModel):
    code: str = Field(max_length=32)


class Waiting(BaseModel):
    """正在等待这个验证码的浏览器，CASE 判断不出的项为 null。name 是将要登录的游戏名称。"""

    name: str
    asked_seconds_ago: int
    browser: str | None = None
    system: str | None = None
    country: str | None = None


class Init(BaseModel):
    expected: int = Field(ge=1, le=20000)


@router.get("", response_model=CaseInfo)
def info(user: User):
    """login 为假表示管理员还没开启 CASE 登录。"""
    cfg = Config()
    return {"host": cfg.host, "login": cfg.write and not cfg.missing}


def submit(user, code, path, identity=None):
    """把本人填的验证码交给 CASE。填错次数按账号计，查看和确认合计。"""
    if not re.fullmatch(r"[A-Za-z0-9]{8}", re.sub(r"[\s-]", "", code)):
        raise HTTPException(409, "case_unknown_code")
    now = monotonic()
    recent = [t for t in wrong.get(user["id"], ()) if now - t < WRONG_WINDOW]
    if len(recent) >= WRONG_LIMIT:
        retry = str(int(WRONG_WINDOW - (now - recent[0])) + 1)
        raise HTTPException(429, "case_too_many_codes", headers={"Retry-After": retry})
    cfg = Config()
    try:
        if not cfg.write:
            raise Stop("case_read_only")
        # 首次导入前不放行，否则空组会先出现成员，初始化就不能用了。
        if not remote_members(cfg):
            raise Stop("case_not_ready")
        return call(cfg, "POST", path, {"code": code, **(identity or {})})
    except Stop as e:
        if e.code == "case_unknown_code":
            wrong[user["id"]] = [*recent, now]
        raise refuse(e) from None


@router.post("/login/check", response_model=Waiting, dependencies=[Depends(throttle)])
def check(body: LoginCode, user: User):
    """查看是哪个浏览器在等这个验证码，供本人核对。不会确认登录。"""
    found = submit(user, body.code, "/logins/check")
    try:
        return Waiting(**{**found, "name": case_name(user["game_name"])})
    except ValueError:
        raise HTTPException(502, "case_error") from None


@router.post("/login", status_code=204, dependencies=[Depends(throttle)])
def login(body: LoginCode, user: User):
    """本人核对后确认登录。身份只取当前会话，不能替别人登录。"""
    me = {"user_id": case_id(user["id"]), "name": case_name(user["game_name"])}
    found = submit(user, body.code, "/logins/confirm", me)
    # 确认会把人加进 CASE 名单。若期间刚好失去资格，由后台复查并移除。
    roster_changes.put(user["id"])
    if found.get("user_id") != me["user_id"]:
        raise HTTPException(502, "case_error")


@router.get("/status", response_model=CaseStatus)
def status(user: User):
    admin(user)
    cfg = Config()
    return {
        "environment": cfg.environment,
        "group": cfg.group,
        "write": cfg.write,
        "missing": cfg.missing,
        "last": last,
    }


@router.get("/preview", response_model=Report)
def preview(user: User):
    """只读核对差异，不写入 CASE。"""
    admin(user)
    try:
        return scan(Config())[1]
    except Stop as e:
        raise refuse(e) from None


@router.post("/sync", response_model=Outcome)
def sync_now(user: User):
    admin(user)
    try:
        return run("manual")
    except Stop as e:
        raise refuse(e) from None


@router.post("/init", response_model=Outcome)
def init(body: Init, user: User):
    """首次导入。只能用于空的合作组，expected 必须等于刚核对的合格人数。"""
    admin(user)
    try:
        return run("init", body.expected)
    except Stop as e:
        raise refuse(e) from None
