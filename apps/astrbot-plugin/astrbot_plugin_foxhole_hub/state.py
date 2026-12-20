"""插件的持久状态：订阅会话、推送判断和运行时间轴。不依赖 AstrBot，便于单独测试。

订阅不再放在插件配置里：管理面板保存配置时会用打开页面时的旧列表覆盖，
群里刚订阅的会话会被悄悄清掉。
"""

from __future__ import annotations

import json
import os
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from .report import Pusher

MAX_EVENTS = 500
MAX_TICKS = 400  # 10 分钟一次约 2.7 天


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class State:
    def __init__(self, path: Path):
        self.path = path
        self.subscribers: list[str] = []
        self.pusher = Pusher()
        self.events: deque[dict] = deque(maxlen=MAX_EVENTS)
        self.ticks: deque[dict] = deque(maxlen=MAX_TICKS)
        self.seq = 0
        self.migrated = False
        self.load()

    def load(self):
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            # 文件损坏时保留一份，换新状态继续运行。
            self.path.replace(self.path.with_suffix(".broken"))
            return
        self.subscribers = [str(u) for u in d.get("subscribers") or []]
        self.pusher = Pusher.from_dict(d.get("pusher") or {})
        self.events.extend(e for e in d.get("events") or [] if isinstance(e, dict))
        self.ticks.extend(t for t in d.get("ticks") or [] if isinstance(t, dict))
        self.seq = max((int(e.get("id") or 0) for e in self.events), default=0)
        self.migrated = bool(d.get("migrated"))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        body = {
            "subscribers": self.subscribers,
            "pusher": self.pusher.to_dict(),
            "events": list(self.events),
            "ticks": list(self.ticks),
            "migrated": self.migrated,
        }
        part.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self.path)

    def log(self, kind: str, text: str, **extra) -> dict:
        """记一条时间轴事件。kind：start、tick、push、send、error、sub、manual。"""
        self.seq += 1
        e = {"id": self.seq, "at": now_iso(), "kind": kind, "text": text, **extra}
        self.events.append(e)
        return e

    def merge_subscribers(self, umos: list[str]) -> int:
        """把旧版配置里的订阅并进来，返回新增数量。"""
        before = len(self.subscribers)
        for u in umos:
            if u and u not in self.subscribers:
                self.subscribers.append(u)
        self.migrated = True
        return len(self.subscribers) - before
