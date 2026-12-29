"""同步客户端纯逻辑测试。使用虚构仓库，不需要真实存档或账号。"""

from datetime import UTC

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
    [part] = segments(text.game_text(sp))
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
        "Deadlands",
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


def test_previous_raw_codes_in_extra_section():
    from copy import deepcopy

    from fastapi import HTTPException
    from hub.imports import merge

    known = [("ArmourMedicUniformC", True), ("LightBoatSonarC", False), ("SubmarineLightC", False)]
    sp = pile(
        items=[
            {"code": code, "crated": crate, "quantity": qty}
            for qty, (code, crate) in enumerate(known, 1)
        ]
    )
    _, groups = parsed(sp)
    assert len(groups) == 5 and sum(len(g) for g in groups) == 460
    old = merge(deepcopy(groups), [], "Reserve")["sections"]
    for s in old:
        for row in s["rows"]:
            row["qty"] = 0
    outdated = [{"name": code + (" (箱装)" if crate else ""), "qty": 9} for code, crate in known]
    old.append({"label": "储备 6", "rows": outdated + [{"name": "Other", "qty": 4}]})
    with pytest.raises(HTTPException, match="outdated_sync_template"):
        merge(groups + [outdated], deepcopy(old), "Reserve")
    result = merge(groups, old, "Reserve")
    assert result["retained"] == 1 and result["changed"] == 3 and not result["added"]
    assert old[-1]["rows"] == [{"name": "Other", "qty": 4}]
    assert sum(r["qty"] for s in old for r in s["rows"]) == 10


def test_public_pile_header_and_time():
    sp = pile(name="", reserve=False)
    header, _ = parsed(sp)
    assert text.is_public(sp) and header.access == "Public" and header.name == "海港"
    assert text.observed_at(sp) == text.observed_at(pile()).astimezone(UTC)
    assert text.observed_at(pile(timestamp=None)) is None
    assert text.header(sp).endswith(",2026.01.02-03.04.05Z")
    assert header.observed_at == text.observed_at(sp)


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
        return {"id": "w1" if method == "PUT" else "w2", "version": body.get("version", 0) + 1}


def writes(api):
    return [(m, p) for m, p, _ in api.calls if p != "/inventory/parse/batch"]


def test_admin_defaults_to_update_only():
    api = FakeApi("admin")
    assert Syncer(api, {}).run([pile()], force=True).count("skipped") == 1
    assert writes(api) == []


@pytest.mark.parametrize("role", ["admin", "super_admin"])
def test_admin_decides_per_warehouse(role):
    api = FakeApi(role)
    prompts = []

    def confirm(header):
        prompts.append(header["name"])
        return header["name"] == "Beta"

    report = Syncer(api, {}, confirm_create=confirm).run([pile(), pile(name="Beta")])
    assert prompts == ["Alpha", "Beta"]
    assert report.count("skipped") == report.count("created") == 1
    assert writes(api) == [("POST", "/inventory/warehouses")]


def test_deleted_after_cached_sync_rechecks_site():
    depot = pile(hex="AllodsBight", type="StorageFacility", coords={"x": 0.3862944, "y": 0.2008284})
    ident = text.identity(depot)
    # 与游戏里复制的表头一致。
    assert (ident["town"], ident["structure"]) == ("Scurvyshire", "储备站")
    assert text.identity(pile(type="FortBaseT3"))["structure"] == "堡垒基地"
    sp = pile(hex="ClahstraHex")
    assert text.identity(sp)["region"] == "The Clahstra"
    assert text.identity(pile(hex="AllodsBightHex"))["region"] == "Allod's Bight"
    assert text.nearest_town("MissingHex", 0.2, 0.4) is None
    state = {text.pile_key(sp): {"sig": text.signature(sp), "version": 1, "id": "deleted"}}
    api = FakeApi("admin")
    prompts = []
    report = Syncer(api, state, confirm_create=lambda h: prompts.append(h)).run([sp])
    assert len(prompts) == 1 and report.count("skipped") == 1 and not writes(api)
    assert Syncer(api, state, confirm_create=lambda h: True).run([sp]).count("created") == 1
    assert len(writes(api)) == 1


def test_member_cannot_create():
    api = FakeApi()
    assert Syncer(api, {}, confirm_create=lambda header: True).run([pile()]).count("skipped") == 1
    assert writes(api) == []
    [part] = segments(text.game_text(pile()))
    assert parse_segment(part)[0].observed_at == text.observed_at(pile())


def test_empty_snapshot_requires_valid_items_and_time():
    api = FakeApi(items={"Alpha": {"warehouse_id": "w1", "version": 4, "status": "active"}})
    missing = pile()
    del missing["items"]
    for sp in (
        missing,
        pile(items=[{}]),
        pile(items=[{"quantity": -1}]),
        pile(items=[], timestamp=None),
    ):
        assert Syncer(api, {}).run([sp]).count("skipped") == 1
    assert not api.calls
    sp = pile(items=[{"code": "Cloth", "quantity": 0, "crated": False}])
    assert Syncer(api, {}).run([sp]).count("updated") == 1
    assert api.calls[-1][2]["confirm_empty"] is True


def test_sync_creates_updates_and_skips():
    api = FakeApi("admin", items={"Beta": {"warehouse_id": "w1", "version": 4, "status": "active"}})
    state = {}
    piles = [
        pile(),
        pile(name="Beta"),
        pile(name="", reserve=False),
        pile(name="Empty", items=[]),
        pile(name="Zero", items=[{"code": "Cloth", "quantity": 0, "crated": False}]),
        pile(name="NoTime", timestamp=None),
    ]
    report = Syncer(api, state, confirm_create=lambda header: True).run(piles)
    assert [r.status for r in report.results] == [
        "skipped",
        "skipped",
        "created",
        "updated",
        "skipped",
        "skipped",
    ]
    (_, _, created), (_, path, snap) = [c for c in api.calls if c[2] and "text" not in c[2]]
    assert created["access"] == "Reserve" and created["name"] == "Alpha"
    assert created["observed_at"] == TIME and "confirm_empty" not in created
    assert path == "/inventory/warehouses/w1/snapshot" and snap["version"] == 4
    assert len(state) == 2
    again = FakeApi(
        items={
            "Beta": {"warehouse_id": "w1", "version": 5},
            "Alpha": {"warehouse_id": "w2", "version": 1},
        }
    )
    assert Syncer(again, state).run(piles[:2]).count("unchanged") == 2
    assert writes(again) == []


def test_public_needs_admin_and_paused_uses_resync():
    piles = [pile(name="", reserve=False), pile(name="P")]
    member = Syncer(FakeApi(), {}, include_public=True).run(piles)
    assert member.results[0].message == "公共仓库仅管理员可同步"
    api = FakeApi("admin", items={"P": {"warehouse_id": "w9", "version": 1, "status": "paused"}})
    report = Syncer(api, {}, include_public=True, confirm_create=lambda header: True).run(piles)
    assert report.count("created", "resynced") == 2
    assert ("POST", "/inventory/warehouses/w9/resync") in writes(api)


def test_conflict_never_retargets_deleted_warehouse():
    class Deleted(FakeApi):
        def request(self, method, path, body=None):
            if method == "PUT":
                self.items.clear()
            return super().request(method, path, body)

    api = Deleted(
        "admin",
        items={"Alpha": {"warehouse_id": "w1", "version": 1, "status": "active"}},
        errors=[ApiError(409, "version_conflict")],
    )
    assert Syncer(api, {}, confirm_create=lambda header: True).run([pile()]).count("failed") == 1
    assert writes(api) == [("PUT", "/inventory/warehouses/w1/snapshot")]


def test_conflict_reparses_once_then_reports():
    api = FakeApi(
        "admin", errors=[ApiError(409, "version_conflict"), ApiError(409, "version_conflict")]
    )
    report = Syncer(api, {}, confirm_create=lambda header: True).run([pile()])
    assert report.results[0].status == "failed"
    assert [p for _, p, _ in api.calls].count("/inventory/parse/batch") == 2
    ok = FakeApi("admin", errors=[ApiError(409, "version_conflict"), None])
    assert (
        Syncer(ok, {}, confirm_create=lambda header: True).run([pile()]).results[0].status
        == "created"
    )
    stale = FakeApi("admin", errors=[ApiError(409, "stale_snapshot")])
    state = {}
    assert (
        Syncer(stale, state, confirm_create=lambda header: True).run([pile()]).results[0].status
        == "unchanged"
        and not state
    )


def test_same_time_conflict_does_not_cache_success():
    state = {}
    api = FakeApi(
        items={"Alpha": {"warehouse_id": "w", "version": 1, "status": "active"}},
        errors=[ApiError(409, "snapshot_time_conflict")],
    )
    assert Syncer(api, state).run([pile()]).count("failed") == 1
    assert not state


def test_extra_rows_survive_intervening_write():
    from hubsync.sync import reconcile_extras

    previous = {"id": "original", "version": 3, "extra": {"Extra": 6}}
    for wid, v in [("original", 4), ("replacement", 3)]:
        sections = [{"rows": []} for _ in range(5)] + [{"rows": [{"name": "Extra", "qty": 6}]}]
        reconcile_extras(pile(), previous, {"warehouse_id": wid, "version": v}, sections)
        assert sections[5]["rows"][0]["qty"] == 6


def test_auth_error_stops():
    api = FakeApi("admin", errors=[AuthError(401, "device_invalid")])
    with pytest.raises(AuthError):
        Syncer(api, {}, confirm_create=lambda header: True).run([pile(), pile(name="B")])
    assert len(writes(api)) == 1


def test_batch_errors_are_reported():
    api = FakeApi("admin", items={"Alpha": {"error": "admin_required"}})
    assert (
        Syncer(api, {}, confirm_create=lambda header: True).run([pile()]).results[0].message
        == "需要管理员权限"
    )


def test_config_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("HUBSYNC_HOME", str(tmp_path))
    cfg = config.load()
    assert cfg["server"] == "" and not cfg["include_public"]
    config.save({**cfg, "server": "https://example.com", "interval": 1, "extra": 1})
    assert config.load()["interval"] == 5 and "extra" not in config.load()
    config.save_state("a", {"k": "v"})
    assert config.load_state("a") == {"k": "v"} and config.load_state("b") == {}
