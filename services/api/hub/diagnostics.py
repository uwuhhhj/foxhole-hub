"""仅记录请求元数据。容器日志用于追查，进程内保留最近的失败供管理员查看。

系统按规则拒绝的请求（密码错误、登录过期、并发冲突、请求过频）标为 expected，
与需要排查的报错分开保存，避免把真正的故障挤掉。
"""

import logging
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from traceback import walk_tb
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from .auth import User, admin

router = APIRouter(tags=["diagnostics"])
logger = logging.getLogger(__name__)
# 根日志默认只输出 WARNING 以上，这里让正常拒绝也能按编号在容器日志里查到。
logger.setLevel(logging.INFO)
logger.addHandler(logging.StreamHandler())

EXPECTED_STATUS = {401, 409, 429}
EXPECTED_CODES = {"incorrect_password", "account_disabled"}


class Failure(BaseModel):
    request_id: str
    at: datetime
    method: str
    route: str
    status: int
    expected: bool


recent: deque[Failure] = deque(maxlen=200)
rejected: deque[Failure] = deque(maxlen=200)
lock = Lock()


@router.get("/admin/errors")
def errors(user: User) -> list[Failure]:
    """本进程最近的报错和正常拒绝（expected）各 200 条，最新在前，重启清空。"""
    admin(user)
    with lock:
        return sorted([*recent, *rejected], key=lambda f: f.at, reverse=True)


async def http_error(request: Request, exc: HTTPException):
    # 留下错误码供 record_errors 分类，响应内容不变。
    request.state.error_code = str(exc.detail)
    return await http_exception_handler(request, exc)


async def record_errors(request: Request, call_next):
    path = request.scope["path"]
    if not path.startswith("/api/"):
        return await call_next(request)
    trace = ""
    try:
        response = await call_next(request)
    except Exception as exc:  # noqa: BLE001 - API 最外层统一脱敏并关联 500
        # 异常文本可能带 SQL 参数、令牌或输入内容，仅保留类型和代码位置。
        locations = [
            f"{Path(frame.f_code.co_filename).name}:{line}"
            for frame, line in walk_tb(exc.__traceback__)
            if frame.f_globals.get("__name__", "").startswith("hub.")
        ]
        trace = f" {type(exc).__name__} {' '.join(locations)}"
        response = JSONResponse({"detail": "internal_error"}, status_code=500)
    if response.status_code >= 400:
        route = getattr(request.scope.get("route"), "path", None)
        if not route and path.startswith("/api/v1/inventory/priorities/"):
            route = "/api/v1/inventory/priorities/<unmatched>"
        failure = Failure(
            request_id=uuid4().hex,
            at=datetime.now(UTC),
            method=request.method
            if request.method in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
            else "OTHER",
            route=route or "<unmatched>",
            status=response.status_code,
            expected=response.status_code in EXPECTED_STATUS
            or getattr(request.state, "error_code", None) in EXPECTED_CODES,
        )
        response.headers["X-Request-ID"] = failure.request_id
        with lock:
            (rejected if failure.expected else recent).appendleft(failure)
        logger.log(
            logging.INFO
            if failure.expected
            else logging.ERROR
            if failure.status >= 500
            else logging.WARNING,
            "%s %s%s",
            "api_rejected" if failure.expected else "api_failure",
            failure.model_dump_json(),
            trace,
        )
    return response
