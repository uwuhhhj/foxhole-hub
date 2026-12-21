"""仅记录请求元数据。容器日志用于追查，进程内保留最近的失败供管理员查看。"""

import logging
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from traceback import walk_tb
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .auth import User, admin

router = APIRouter(tags=["diagnostics"])
logger = logging.getLogger(__name__)


class Failure(BaseModel):
    request_id: str
    at: datetime
    method: str
    route: str
    status: int


recent: deque[Failure] = deque(maxlen=200)
lock = Lock()


@router.get("/admin/errors")
def errors(user: User) -> list[Failure]:
    """本进程最近 200 次 API 失败，最新在前，重启清空。"""
    admin(user)
    with lock:
        return list(recent)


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
        )
        response.headers["X-Request-ID"] = failure.request_id
        with lock:
            recent.appendleft(failure)
        logger.log(
            logging.ERROR if failure.status >= 500 else logging.WARNING,
            "api_failure %s%s",
            failure.model_dump_json(),
            trace,
        )
    return response
