"""Foxhole Hub HTTPS 接口的最小客户端。只用标准库。"""

import json
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from . import __version__

LOCAL = {"localhost", "127.0.0.1", "::1"}


class ApiError(Exception):
    def __init__(self, status: int, detail, retry_after: float | None = None):
        super().__init__(f"{status} {detail}")
        self.status = status
        self.detail = detail
        self.retry_after = retry_after


class AuthError(ApiError):
    """401：令牌无效、已撤销或账号被改权，需要重新授权。"""


def normalize_server(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not url:
        raise ValueError("请先填写站点地址")
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("站点地址无效")
    # 设备令牌不能经明文 HTTP 发往公网，只允许本机开发使用 http。
    if parts.scheme == "http" and parts.hostname not in LOCAL:
        raise ValueError("站点地址必须使用 https://")
    return "{}://{}{}".format(parts.scheme, parts.netloc, parts.path.rstrip("/"))


def _context():
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return ssl.create_default_context()


class Client:
    def __init__(self, server: str, token: str, timeout: float = 30, sleep=time.sleep):
        self.base = normalize_server(server) + "/api/v1"
        self.token = (token or "").strip()
        if not self.token:
            raise ValueError("请先填写设备令牌")
        self.timeout = timeout
        self.sleep = sleep
        self.ssl = _context()

    def request(self, method: str, path: str, body=None, retries: int = 3):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        for attempt in range(retries + 1):
            req = urllib.request.Request(self.base + path, data=data, method=method)
            req.add_header("Authorization", "Bearer " + self.token)
            req.add_header("Accept", "application/json")
            req.add_header("User-Agent", "FoxholeHubSync/" + __version__)
            if data is not None:
                req.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout, context=self.ssl) as r:
                    raw = r.read()
                return json.loads(raw) if raw.strip() else None
            except urllib.error.HTTPError as e:
                try:
                    detail = json.loads(e.read() or b"null")
                    detail = detail.get("detail", detail) if isinstance(detail, dict) else detail
                except ValueError:
                    detail = e.reason
                retry = e.headers.get("Retry-After") if e.headers else None
                wait = float(retry) if retry and retry.isdigit() else None
                if e.code == 429 and attempt < retries:
                    self.sleep(min(wait or 30, 300))
                    continue
                cls = AuthError if e.code == 401 else ApiError
                raise cls(e.code, detail, wait) from None
        raise AssertionError("unreachable")

    def me(self):
        return self.request("GET", "/auth/me")
