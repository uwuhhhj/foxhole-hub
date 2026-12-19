"""后勤摘要的筛选、排版和推送判断。不依赖 AstrBot，便于单独测试。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

PRIOS = {1: "一级", 2: "二级", 3: "三级"}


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


class Pusher:
    """记住上次推送的内容，判断这次轮询是否需要推送。首次轮询只记录，不推送。"""

    def __init__(self):
        self.pushed: str | None = None
        self.urgent: set[str] = set()
        self.last: datetime | None = None
        self.fired: dict[str, str] = {}

    def due_daily(self, now: datetime, times: list[str]) -> bool:
        """到点后 30 分钟内的第一次轮询触发，每个时间点每天一次。"""
        hit = False
        for t in times:
            try:
                h, m = (int(x) for x in str(t).strip().split(":"))
                at = now.replace(hour=h, minute=m, second=0, microsecond=0)
            except ValueError:
                continue
            day = now.date().isoformat()
            if self.fired.get(t) != day and at <= now < at + timedelta(minutes=30):
                self.fired[t] = day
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
        reason = None
        if self.pushed is None:
            reason = "daily" if daily else None
        elif daily:
            reason = "daily"
        elif on_change and current != self.pushed:
            if urgent - self.urgent:
                reason = "urgent"
            elif self.last is None or now - self.last >= timedelta(minutes=cooldown):
                reason = "change"
        if self.pushed is None or reason:
            self.pushed, self.urgent = current, urgent
        if reason:
            self.last = now
        return reason
