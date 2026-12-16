"""同步客户端纯逻辑测试。使用虚构仓库，不需要真实存档或账号。"""

from datetime import UTC, timedelta, timezone

import pytest
from hub.imports import parse_segment, segments

from hubsync import config, text
from hubsync.api import ApiError, AuthError, normalize_server
from hubsync.sync import Syncer

TIME = "2026-01-02T03:04:05Z"


def pile(name="Alpha", reserve=True, items=None, timestamp=TIME, **extra):
    return {
        "name": name,
        "type": "Seaport",
        "hex": "DeadLandsHex",
        "coords": {"x": 0.5, "y": 0.5},
        "is_reserve": reserve,
        "timestamp": timestamp,
        "items": [
            {"code": "RifleW", "quantity": 12, "crated": True},
            {"code": "Cloth", "quantity": 3, "crated": False},
            {"code": "NotARealItem", "quantity": 2, "crated": False},
        ]
        if items is None
        else items,
        **extra,
    }


def parsed(sp):
    [part] = segments(text.game_text(sp, UTC))
    return parse_segment(part)


def test_template_and_mapping_load():
    tpl = text.template()
    assert len(tpl) == 460 and {e["seg"] for e in tpl} == {1, 2, 3, 4, 5}
    assert text.item_map()["RifleW"]["code"] == "RifleW"
    assert text.nearest_town("DeadLandsHex", 0.5, 0.5)
    assert text.nearest_town("DeadLandsHex", None, 0.5) is None


def test_game_text_round_trips_through_server_parser():
    header, groups = parsed(pile())
    assert (header.region, header.structure, header.name, header.access) == (
        "DeadLands",
        "海港",
        "Alpha",
        "Reserve",
    )
    assert header.town == text.nearest_town("DeadLandsHex", 0.5, 0.5)
    assert header.local_time == "2026-01-02T03:04:05"
    assert len(groups) == 6 and sum(map(len, groups[:5])) == 460
    rows = {r["name"]: r["qty"] for g in groups for r in g}
    rifle = next(e for e in text.template() if e["code"] == "RifleW" and e["crated"])
    assert rows[rifle["name"] + " (箱装)"] == 12
    # 模板未覆盖的散装材料和未知代码补在最后一段，与旧工具一致。
    assert groups[5] == [{"name": "基础材料", "qty": 3}, {"name": "NotARealItem", "qty": 2}]
    assert sum(rows.values()) == 17


def test_public_pile_header_and_time():
    sp = pile(name="", reserve=False)
    header, _ = parsed(sp)
    assert text.is_public(sp) and header.access == "Public" and header.name == "海港"
    assert text.observed_at(sp) == text.observed_at(pile()).astimezone(UTC)
    assert text.observed_at(pile(timestamp=None)) is None
    shifted = text.header(sp, timezone(timedelta(hours=8)))
    assert shifted.endswith(",2026.01.02-11.04.05")


def test_signature_changes_with_content_and_time():
    base = text.signature(pile())
    assert base == text.signature(pile())
    assert base != text.signature(pile(timestamp="2026-01-02T03:04:06Z"))
    assert base != text.signature(pile(items=[{"code": "Cloth", "quantity": 1, "crated": False}]))
    assert text.pile_key(pile()) == "Seaport:DeadLandsHex:0.5000,0.5000:Alpha"


def test_server_url_rules():
    assert normalize_server("example.com/") == "https://example.com"
    assert normalize_server("http://127.0.0.1:18100") == "http://127.0.0.1:18100"
    with pytest.raises(ValueError):
        normalize_server("http://example.com")


class FakeApi:
    """模拟站点：记录请求，按脚本返回 parse/batch 结果和写入错误。"""

    def __init__(self, role="member", items=None, errors=None):
        self.role, self.items, self.errors = role, items or {}, list(errors or [])
        self.calls = []

    def me(self):
        return {"role": self.role, "username": "u", "game_name": "g", "member_id": None}

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/inventory/parse/batch":
            out = []
            for part in segments(body["text"]):
                header, groups = parse_segment(part)
                item = {"header": header.model_dump(), "warehouse_id": None, "version": None}
                item |= {"status": None, "access": header.access, "error": None}
                item |= self.items.get(header.name, {})
                sections = [{"label": "", "rows": g} for g in groups]
                item["preview"] = {"sections": sections}
                out.append(item)
            return out
        if self.errors:
            error = self.errors.pop(0)
            if error:
                raise error
        return {}


def writes(api):
    return [(m, p) for m, p, _ in api.calls if p != "/inventory/parse/batch"]


def test_sync_creates_updates_and_skips():
    api = FakeApi(items={"Beta": {"warehouse_id": "w1", "version": 4, "status": "active"}})
    state = {}
    piles = [
        pile(),
        pile(name="Beta"),
        pile(name="", reserve=False),
        pile(name="Empty", items=[]),
        pile(name="Zero", items=[{"code": "Cloth", "quantity": 0, "crated": False}]),
        pile(name="NoTime", timestamp=None),
    ]
    report = Syncer(api, state).run(piles)
    assert [r.status for r in report.results] == [
        "skipped",
        "skipped",
        "skipped",
        "skipped",
        "created",
        "updated",
    ]
    (_, _, created), (_, path, snap) = [c for c in api.calls if c[2] and "text" not in c[2]]
    assert created["access"] == "Reserve" and created["name"] == "Alpha"
    assert created["observed_at"] == TIME and "confirm_empty" not in created
    assert path == "/inventory/warehouses/w1/snapshot" and snap["version"] == 4
    assert len(state) == 2
    again = FakeApi()
    assert Syncer(again, state).run(piles[:2]).count("unchanged") == 2
    assert writes(again) == []


def test_public_needs_admin_and_paused_uses_resync():
    piles = [pile(name="", reserve=False), pile(name="P")]
    member = Syncer(FakeApi(), {}, include_public=True).run(piles)
    assert member.results[0].message == "公共仓库仅管理员可同步"
    api = FakeApi("admin", items={"P": {"warehouse_id": "w9", "version": 1, "status": "paused"}})
    report = Syncer(api, {}, include_public=True).run(piles)
    assert report.count("created", "resynced") == 2
    assert ("POST", "/inventory/warehouses/w9/resync") in writes(api)


def test_conflict_reparses_once_then_reports():
    api = FakeApi(errors=[ApiError(409, "version_conflict"), ApiError(409, "version_conflict")])
    report = Syncer(api, {}).run([pile()])
    assert report.results[0].status == "failed"
    assert [p for _, p, _ in api.calls].count("/inventory/parse/batch") == 2
    ok = FakeApi(errors=[ApiError(409, "version_conflict"), None])
    assert Syncer(ok, {}).run([pile()]).results[0].status == "created"
    stale = FakeApi(errors=[ApiError(409, "stale_snapshot")])
    state = {}
    assert Syncer(stale, state).run([pile()]).results[0].status == "unchanged" and state


def test_auth_error_stops():
    api = FakeApi(errors=[AuthError(401, "device_invalid")])
    with pytest.raises(AuthError):
        Syncer(api, {}).run([pile(), pile(name="B")])
    assert len(writes(api)) == 1


def test_batch_errors_are_reported():
    api = FakeApi(items={"Alpha": {"error": "admin_required"}})
    assert Syncer(api, {}).run([pile()]).results[0].message == "需要管理员权限"


def test_config_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("HUBSYNC_HOME", str(tmp_path))
    cfg = config.load()
    assert cfg["server"] == "" and not cfg["include_public"]
    config.save({**cfg, "server": "https://example.com", "interval": 1, "extra": 1})
    assert config.load()["interval"] == 5 and "extra" not in config.load()
    config.save_state("a", {"k": "v"})
    assert config.load_state("a") == {"k": "v"} and config.load_state("b") == {}
