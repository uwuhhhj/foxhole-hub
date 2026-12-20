"""后勤摘要的筛选、排版和推送判断。不依赖 AstrBot，便于单独测试。"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta

PRIOS = {1: "一级", 2: "二级", 3: "三级"}
TIME_RE = re.compile(r"(\d{1,2})(?:[:：.．点时](\d{1,2})?分?)?")


def tag(prio: int) -> str:
    return f"[{PRIOS[prio]}] " if prio in PRIOS else ""


def within(rows: list[dict], min_prio: int) -> list[dict]:
    """min_prio 为 0 时全部保留，否则只留一级到 min_prio 级。"""
    if not min_prio:
        return rows
    return [r for r in rows if r.get("prio") and r["prio"] <= min_prio]


def digest(make: list[dict], ship: list[dict]) -> str:
    text = json.dumps(
        [
            [(r["item"], r["short"]) for r in make],
            [(r["item"], r["ship"], r["missing"]) for r in ship],
        ]
    )
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def make_line(r: dict) -> str:
    u = r["unit"]
    return f"{tag(r['prio'])}{r['name']} 缺 {r['short']} {u}（现 {r['have']}/需 {r['need']}）· {r['source']}"


def ship_line(r: dict) -> str:
    u = r["unit"]
    parts = [f"中转 {r['from_transit']}"] if r["from_transit"] else []
    if r["from_rear"]:
        parts.append(f"后勤 {r['from_rear']}")
    text = f"{tag(r['prio'])}{r['name']}"
    if r["ship"]:
        text += f" 运 {r['ship']} {u}（{'、'.join(parts)}）"
    if r["missing"]:
        text += f"{'，' if r['ship'] else ' '}后方也缺 {r['missing']} {u}"
    return text


def section(title: str, rows: list[dict], line, limit: int) -> list[str]:
    if not rows:
        return [f"{title}：无"]
    out = [f"{title} {len(rows)} 项："]
    out += [f"{n}. {line(r)}" for n, r in enumerate(rows[:limit], 1)]
    if len(rows) > limit:
        out.append(f"……另有 {len(rows) - limit} 项，请到网页查看")
    return out


def render(
    data: dict, *, kind: str = "", limit: int = 10, min_prio: int = 0, title: str = "后勤需求"
) -> str:
    """kind 为 make、ship 或空（两者都列）。"""
    make, ship = within(data["make"], min_prio), within(data["ship"], min_prio)
    parts = []
    if data.get("war_day"):
        parts.append(f"战争第 {data['war_day']} 天")
    if data.get("templates"):
        parts.append(f"模板：{'、'.join(data['templates'])}")
    head = f"【{title}】" + "｜".join(parts)
    lines = [head]
    if kind in ("", "make"):
        lines += section("缺货待造", make, make_line, limit)
    if kind in ("", "ship"):
        lines += section("待运前线", ship, ship_line, limit)
    if min_prio:
        lines.append(f"（只列出{'、'.join(PRIOS[p] for p in range(1, min_prio + 1))}物资）")
    return "\n".join(lines)


def parse_time(text) -> tuple[int, int] | None:
    """解析定时播报时间：09:00、9：00、9点、0900 都可以，不合法返回 None。"""
    s = re.sub(r"\s+", "", str(text))
    m = re.fullmatch(r"(\d{2})(\d{2})", s) or TIME_RE.fullmatch(s)
    if not m:
        return None
    h, mi = int(m[1]), int(m[2] or 0)
    return (h, mi) if h < 24 and mi < 60 else None


def clock(hm: tuple[int, int]) -> str:
    return f"{hm[0]:02d}:{hm[1]:02d}"


def bad_times(times: list) -> list[str]:
    return [str(t) for t in times if parse_time(t) is None]


def next_daily(now: datetime, times: list) -> datetime | None:
    """下一次定时播报的时间（严格晚于 now）。"""
    found = []
    for t in times:
        hm = parse_time(t)
        if hm is None:
            continue
        at = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
        found.append(at if at > now else at + timedelta(days=1))
    return min(found, default=None)


class Pusher:
    """记住上次推送的内容，判断这次轮询是否需要推送。首次轮询只记录，不推送。

    why 是最近一次判断的说明，推送和不推送都会写，供看板和诊断显示。
    """

    def __init__(self):
        self.pushed: str | None = None
        self.urgent: set[str] = set()
        self.last: datetime | None = None
        self.fired: dict[str, str] = {}
        self.why = ""

    def to_dict(self) -> dict:
        return {
            "pushed": self.pushed,
            "urgent": sorted(self.urgent),
            "last": self.last.isoformat() if self.last else None,
            "fired": self.fired,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Pusher:
        p = cls()
        p.pushed = d.get("pushed")
        p.urgent = set(d.get("urgent") or [])
        try:
            p.last = datetime.fromisoformat(d["last"]) if d.get("last") else None
        except (TypeError, ValueError):
            p.last = None
        p.fired = {str(k): str(v) for k, v in (d.get("fired") or {}).items()}
        return p

    def due_daily(self, now: datetime, times: list[str], window: int = 30) -> bool:
        """到点后 window 分钟内的第一次轮询触发，每个时间点每天一次。"""
        hit = False
        for t in times:
            hm = parse_time(t)
            if hm is None:
                continue
            at = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
            key, day = clock(hm), now.date().isoformat()
            if self.fired.get(key) != day and at <= now < at + timedelta(minutes=window):
                self.fired[key] = day
                hit = True
        return hit

    def check(
        self,
        data: dict,
        now: datetime,
        *,
        min_prio: int,
        on_change: bool,
        cooldown: int,
        times: list[str],
    ) -> str | None:
        """返回推送原因：daily、urgent、change，或 None。"""
        make, ship = within(data["make"], min_prio), within(data["ship"], min_prio)
        current = digest(make, ship)
        urgent = {r["item"] for r in make if r.get("prio") == 1}
        daily = self.due_daily(now, times)
        changed = current != self.pushed
        reason = None
        if daily:
            reason, self.why = "daily", "到达定时播报时间"
        elif self.pushed is None:
            self.why = "插件启动后的首次轮询，只记录现状"
        elif not changed:
            self.why = "需求没有变化"
        elif not on_change:
            self.why = "需求有变化，但没有开启变化推送"
        elif new := urgent - self.urgent:
            reason, self.why = "urgent", f"新增一级缺货 {len(new)} 项"
        elif self.last is None or now - self.last >= timedelta(minutes=cooldown):
            reason, self.why = "change", "需求有变化"
        else:
            left = cooldown - int((now - self.last).total_seconds() // 60)
            self.why = f"需求有变化，但仍在冷却（约 {left} 分钟后可推送）"
        if self.pushed is None or reason:
            self.pushed, self.urgent = current, urgent
        if reason:
            self.last = now
        return reason
