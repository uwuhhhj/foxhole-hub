"""AstrBot 插件里与框架无关的排版和推送判断。"""

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "bot_report", Path("apps/astrbot-plugin/astrbot_plugin_foxhole_hub/report.py")
)
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

cloth = {"item": "Cloth", "name": "基础材料", "unit": "箱", "prio": 1, "source": "精炼厂",
         "need": 200, "have": 90, "short": 110}  # fmt: skip
truck = {"item": "TruckC", "name": "卡车", "unit": "件", "prio": 0, "source": "大工厂",
         "need": 10, "have": 5, "short": 5}  # fmt: skip
haul = {"item": "Cloth", "name": "基础材料", "unit": "箱", "prio": 1, "front_need": 100,
        "front": 10, "ship": 80, "from_transit": 30, "from_rear": 50, "missing": 10}  # fmt: skip
data = {"war_day": 12, "templates": ["基础"], "make": [cloth, truck], "ship": [haul]}


def test_render():
    text = report.render(data, limit=1)
    assert text.splitlines() == [
        "【后勤需求】战争第 12 天｜模板：基础",
        "缺货待造 2 项：",
        "1. [一级] 基础材料 缺 110 箱（现 90/需 200）· 精炼厂",
        "……另有 1 项，请到网页查看",
    ]
    assert report.render(data, kind="ship").splitlines() == [
        "【后勤需求】战争第 12 天｜模板：基础",
        "待运前线 1 项：",
        "1. [一级] 基础材料 运 80 箱（中转 30、后勤 50），后方也缺 10 箱",
    ]
    assert "卡车" not in report.render(data, min_prio=1)
    assert "待运前线：无" in report.render({**data, "ship": []}, kind="ship")


def test_pusher():
    p, now = report.Pusher(), datetime(2026, 12, 19, 8, 0)
    kw = {"min_prio": 0, "on_change": True, "cooldown": 60, "times": ["09:00"]}
    assert p.check(data, now, **kw) is None
    assert p.check(data, now + timedelta(minutes=10), **kw) is None
    less = {**data, "make": [cloth, {**truck, "short": 4}]}
    assert p.check(less, now + timedelta(minutes=20), **kw) == "change"
    # 冷却期内的普通变化不推送，新出现的一级缺货立即推送。
    assert p.check(data, now + timedelta(minutes=30), **kw) is None
    urgent = {**data, "make": [cloth, {**truck, "prio": 1}]}
    assert p.check(urgent, now + timedelta(minutes=40), **kw) == "urgent"
    assert p.check(urgent, now + timedelta(minutes=65), **kw) == "daily"
    assert p.check(urgent, now + timedelta(minutes=70), **kw) is None
    # 优先级和运输数量不计入摘要，缺货数量变化才算变化。
    assert p.check({**data, "ship": []}, now + timedelta(minutes=130), **kw) is None
    assert p.check(less, now + timedelta(minutes=140), **kw) == "change"


def test_card():
    import sys

    import pytest

    pytest.importorskip("PIL")
    sys.path.insert(0, "apps/astrbot-plugin")
    from astrbot_plugin_foxhole_hub.card import find_fonts, render_png

    fonts = find_fonts()
    if not fonts:
        pytest.skip("no CJK font")
    png = render_png(data, fonts, limit=1, stamp="12-19 21:30 更新")
    assert png.startswith(b"\x89PNG")
    assert render_png(data, fonts, kind="ship").startswith(b"\x89PNG")
    assert render_png({**data, "make": []}, fonts).startswith(b"\x89PNG")


def test_times():
    assert report.parse_time("09:00") == (9, 0)
    assert report.parse_time(" 9：30 ") == (9, 30)
    assert report.parse_time("21点") == (21, 0)
    assert report.parse_time("0745") == (7, 45)
    assert report.parse_time("25:00") is None
    assert report.parse_time("早上") is None
    assert report.bad_times(["09:00", "abc"]) == ["abc"]
    now = datetime(2026, 12, 19, 10, 0)
    assert report.next_daily(now, ["09:00", "21：00"]) == datetime(2026, 12, 19, 21, 0)
    assert report.next_daily(now, ["9:00"]) == datetime(2026, 12, 20, 9, 0)
    assert report.next_daily(now, []) is None


def test_pusher_why_and_restore():
    p, now = report.Pusher(), datetime(2026, 12, 19, 8, 0)
    kw = {"min_prio": 0, "on_change": True, "cooldown": 60, "times": ["9：00"]}
    assert p.check(data, now, **kw) is None
    assert "首次" in p.why
    less = {**data, "make": [cloth, {**truck, "short": 4}]}
    assert p.check(less, now + timedelta(minutes=10), **kw) == "change"
    assert p.check(data, now + timedelta(minutes=20), **kw) is None
    assert "冷却" in p.why
    # 全角冒号的定时播报也能触发，恢复状态后同一天不再重复。
    assert p.check(data, now + timedelta(minutes=61), **kw) == "daily"
    q = report.Pusher.from_dict(p.to_dict())
    assert q.check(data, now + timedelta(minutes=70), **kw) is None
    assert q.why == "需求没有变化"


def test_state(tmp_path):
    import sys

    sys.path.insert(0, "apps/astrbot-plugin")
    from astrbot_plugin_foxhole_hub.state import State

    s = State(tmp_path / "state.json")
    assert s.merge_subscribers(["a:GroupMessage:1", "a:GroupMessage:1"]) == 1
    s.log("push", "推送", reason="daily")
    s.ticks.append({"at": "x", "ok": True, "push": ""})
    s.pusher.fired["09:00"] = "2026-12-19"
    s.save()
    t = State(tmp_path / "state.json")
    assert t.subscribers == ["a:GroupMessage:1"] and t.migrated
    assert t.log("send", "ok")["id"] == 2
    assert t.pusher.fired == {"09:00": "2026-12-19"} and len(t.ticks) == 1
    (tmp_path / "state.json").write_text("{", encoding="utf-8")
    assert State(tmp_path / "state.json").subscribers == []
