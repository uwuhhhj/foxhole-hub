import base64
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from hub import diagnostics
from hub.auth import attempts
from hub.db import connect
from hub.main import app

I = "/api/v1/inventory"
W = I + "/warehouses"
A = "/api/v1/auth"
creds = {"username": "testuser", "password": "test-Only-123"}
data = {
    "region": "r",
    "town": "t",
    "structure": "port",
    "access": "Reserve",
    "name": "Depot",
    "sections": [
        {"label": "inventory", "rows": [{"name": "sample", "qty": 4}, {"name": "sample", "qty": 0}]}
    ],
    "complete": True,
    "observed_at": "2026-01-01T00:00:00Z",
}


def snapshot(v=1, day=2, qty=9):
    return {
        "sections": [{"label": "inventory", "rows": [{"name": "sample", "qty": qty}]}],
        "version": v,
        "complete": True,
        "observed_at": f"2026-01-{day:02}T00:00:00Z",
    }


@pytest.fixture
def client(monkeypatch):
    attempts.clear()
    url = os.environ["TEST_DATABASE_URL"]
    if "?" in url:
        raise ValueError("Use plain test DB URL")
    schema = "test_" + uuid4().hex
    monkeypatch.setenv("DATABASE_URL", url)
    with connect() as db:
        db.execute("CREATE SCHEMA " + schema)
    try:
        monkeypatch.setenv("DATABASE_URL", url + "?options=-csearch_path%3D" + schema)
        command.upgrade(Config("alembic.ini"), "head")
        with TestClient(app) as c:
            yield c
    finally:
        monkeypatch.setenv("DATABASE_URL", url)
        with connect() as db:
            db.execute("DROP SCHEMA " + schema + " CASCADE")


def promote(username, role="member"):
    with connect() as db:
        db.execute("UPDATE accounts SET role=%s WHERE username=%s", (role, username))


@pytest.fixture
def member(client):
    assert client.post(A + "/register", json={**creds, "game_name": "Tester"}).status_code == 201
    # 新注册是访客；大多数测试以已审核的普通成员身份运行。
    promote("testuser")
    login = client.post(A + "/login", json=creds).json()
    client.headers["Authorization"] = "Bearer " + login["token"]
    return client


@pytest.fixture
def admin(member):
    with connect() as db:
        db.execute("UPDATE accounts SET role='admin' WHERE username='testuser'")
    return member


def seed_warehouse(c, body):
    with connect() as db:
        role = db.execute("SELECT role FROM accounts WHERE username='testuser'").fetchone()["role"]
        db.execute("UPDATE accounts SET role='admin' WHERE username='testuser'")
    try:
        return c.post(W, json=body)
    finally:
        with connect() as db:
            db.execute("UPDATE accounts SET role=%s WHERE username='testuser'", (role,))


def create(c):
    r = seed_warehouse(c, data)
    assert r.status_code == 201, r.text
    return W + "/" + r.json()["id"]


def test_contract():
    assert json.loads(Path("packages/contracts/openapi.json").read_text("utf8")) == app.openapi()


def test_first_admin_is_one_time_only(client):
    from hub.auth import Registration

    from scripts.init_admin import create_first_admin

    body = Registration(**creds, game_name="Tester")
    create_first_admin(body)
    with pytest.raises(RuntimeError):
        create_first_admin(body)
    assert client.post(A + "/login", json=creds).json()["profile"]["role"] == "super_admin"


def test_auth(member):
    assert member.get(A + "/me").json()["role"] == "member"
    assert member.post(A + "/register", json={**creds, "game_name": "Tester"}).status_code == 409
    assert member.post(A + "/logout").status_code == 204
    assert member.get(W).status_code == 401
    assert "abc" not in member.post(A + "/login", json={"username": "xxx", "password": "abc"}).text


def test_permissions(member):
    path = create(member)
    assert member.post(W, json={**data, "access": "Public"}).status_code == 403
    assert (
        member.post(path + "/actions", json={"version": 1, "action": "delete"}).status_code == 403
    )
    assert member.post(path + "/resync", json=snapshot()).status_code == 403
    assert member.post(W, json={**data, "region": "other"}).status_code == 403
    assert member.get(I + "/summary").json() == []


def test_states(admin):
    path = create(admin)
    for v, action in enumerate(["pause", "resync", "archive", "restore", "resume", "delete"], 1):
        if action == "resync":
            r = admin.post(path + "/resync", json=snapshot(v))
        else:
            r = admin.post(path + "/actions", json={"version": v, "action": action})
        assert r.status_code == 200, r.text
        assert r.json()["version"] == v + 1
        if action == "delete":
            assert admin.get(path).status_code == 404
            assert admin.get(I + "/events").json()[0]["action"] == "delete"
            assert admin.get(I + "/summary").json() == []
            assert create(admin) != path
            break
        if action == "archive":
            assert admin.get(I + "/summary").json() == []
            assert admin.post(W, json=data).status_code == 409
        if action != "resume":
            assert admin.put(path + "/snapshot", json=snapshot(v + 1, 3)).status_code == 409


def test_deployed_delete_permissions(admin, monkeypatch):
    from contextlib import nullcontext

    from hub import inventory

    from scripts.grants import APP_GRANTS

    wid = create(admin).rsplit("/", 1)[1]
    with connect() as db:
        role = "app_" + uuid4().hex
        schema = db.execute("SELECT current_schema() AS name").fetchone()["name"]
        actor = db.execute("SELECT id,role FROM accounts WHERE username='testuser'").fetchone()
        if not db.execute(
            "SELECT rolcreaterole OR rolsuper AS ok FROM pg_roles WHERE rolname=current_user"
        ).fetchone()["ok"]:
            pytest.skip("Creating a temporary restricted role requires CREATEROLE")
        try:
            db.execute("CREATE ROLE " + role + " NOLOGIN")
            db.execute("GRANT " + role + " TO CURRENT_USER")
            db.execute(
                APP_GRANTS.replace("SCHEMA public", "SCHEMA " + schema).replace("foxhole_app", role)
            )
            db.execute("SET LOCAL ROLE " + role)
            monkeypatch.setattr(inventory, "connect", lambda: nullcontext(db))
            inventory.change(wid, inventory.Change(action="delete", version=1), actor)
            assert not db.execute("SELECT 1 FROM warehouses").fetchone()
            assert db.execute("SELECT 1 FROM events WHERE action='delete'").fetchone()
            assert not db.execute(
                "SELECT has_table_privilege('legacy_imports','SELECT') AS ok"
            ).fetchone()["ok"]
        finally:
            db.rollback()


def test_upgrade_deleted_warehouse(admin):
    with connect() as db:
        db.execute("UPDATE accounts SET role='super_admin'")
    cfg = Config("alembic.ini")
    # 先在当前结构下建仓：旧版本结构缺少账号的新列，接口无法在其上运行。
    path = create(admin)
    command.downgrade(cfg, "014")
    with connect() as db:
        db.execute("UPDATE warehouses SET status='deleted'")
    command.upgrade(cfg, "head")
    assert admin.get(A + "/me").status_code == 401
    admin.headers["Authorization"] = (
        "Bearer " + admin.post(A + "/login", json=creds).json()["token"]
    )
    assert admin.get(path).status_code == 404
    assert admin.get(path + "/history").json()[0]["action"] == "create"
    assert create(admin) != path


def test_stale_and_empty(member):
    path = create(member) + "/snapshot"
    assert member.put(path, json=snapshot()).status_code == 200
    assert member.put(path, json=snapshot()).json()["version"] == 2
    assert member.put(path, json=snapshot(2, 1)).json()["detail"] == "stale_snapshot"
    conflict = member.put(path, json=snapshot(2, 2, 10))
    assert conflict.status_code == 409 and conflict.json()["detail"] == "snapshot_time_conflict"
    assert member.put(path, json=snapshot(2, 3, 0)).status_code == 422
    assert member.put(path, json={**snapshot(2, 3, 0), "confirm_empty": True}).status_code == 200


def test_concurrent(member):
    path = create(member) + "/snapshot"
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda n: member.put(path, json=snapshot(qty=n)).status_code, [1, 2]))
    assert sorted(codes) == [200, 409]


def test_import_and_notes(member):
    path = create(member)
    params = {"warehouse_id": path.rsplit("/", 1)[-1], "version": 1}
    parse = I + "/parse"
    assert (
        member.post(parse, json={**params, "text": "sample,1"}).json()["detail"] == "ambiguous_rows"
    )
    assert member.post(parse, json={"text": "first,2\nsecond,-4"}).status_code == 422
    text = "r - t - port - Depot - Reserve - X: 1 Y: -2,2026.01.02-00.00.00\nsample,0\nsample,2\n\nother，0"
    result = member.post(parse, json={**params, "text": text}).json()
    assert result["header"]["local_time"] == "2026-01-02T00:00:00"
    assert (result["changed"], result["added"], result["retained"]) == (2, 1, 0)
    assert member.get(path).json()["version"] == 1
    saved = member.put(path + "/snapshot", json={**snapshot(), "sections": result["sections"]})
    assert saved.json()["sections"][0]["rows"] == [
        {"name": "sample", "qty": 0},
        {"name": "sample", "qty": 2},
    ]
    assert member.post(parse, json={**params, "text": text}).status_code == 409
    assert member.patch(path + "/note", json={"version": 1, "note": "test"}).status_code == 409
    assert member.patch(path + "/note", json={"version": 2, "note": "test"}).json()["version"] == 3
    preview = member.post(parse, json={**params, "version": 3, "text": "other,10"}).json()
    assert preview["retained"] == 2
    assert member.get(I + "/archive").status_code == 403


def test_partial_groups_do_not_duplicate_existing_rows(member):
    sections = [{"label": name, "rows": [{"name": name, "qty": 1}]} for name in ("A", "B", "C")]
    result = seed_warehouse(member, {**data, "sections": sections}).json()
    paste = {"warehouse_id": result["id"], "version": 1, "text": "B,2\n\nC,3"}
    assert member.post(I + "/parse", json=paste).json()["detail"] == "ambiguous_rows"
    paste["text"] = "B,2\nC,3"
    preview = member.post(I + "/parse", json=paste).json()
    assert (preview["added"], preview["changed"], preview["retained"]) == (0, 2, 1)


def test_access_and_password(admin):
    with connect() as db:
        db.execute("UPDATE accounts SET role='super_admin'")
    first = admin.get(A + "/me").json()
    assert (
        admin.post(
            A + "/register", json={**creds, "username": "second", "game_name": "Two"}
        ).status_code
        == 201
    )
    updates = {
        "role": "admin",
        "current_password": creds["password"],
        "previous_role": "guest",
    }
    assert len(admin.get(A + "/accounts").json()["accounts"]) == 2
    assert admin.put(A + "/accounts/second", json=updates).json()["member_id"]
    assert admin.put(A + "/accounts/second", json=updates).status_code == 409
    own = {**updates, "role": "member", "previous_role": "admin"}
    assert admin.put(A + "/accounts/" + first["username"], json=own).status_code == 409
    change = {"current_password": creds["password"], "new_password": "changed-test-only"}
    assert admin.post(A + "/password", json=change).status_code == 204
    assert admin.get(A + "/me").status_code == 401
    assert (
        admin.post(A + "/login", json={**creds, "password": change["new_password"]}).status_code
        == 200
    )


def test_legacy(client, tmp_path):
    import bcrypt

    from migration.legacy import migrate

    legacy = [
        dict(
            **{k: v for k, v in creds.items() if k != "password"},
            pwd_hash=bcrypt.hashpw(
                creds["password"].encode(), bcrypt.gensalt(prefix=b"2a")
            ).decode(),
            role="admin",
            game_name="Player",
            failed_attempts=0,
            locked_until=None,
            created_at="2026-01-01",
            last_login=None,
        )
    ]
    (tmp_path / "logi_accounts.json").write_text(json.dumps(legacy))
    (tmp_path / "foxhole_spaces_DEMO.json").write_text(
        json.dumps(
            [
                {
                    "data": {
                        "members": [],
                        "locations": [
                            {
                                "id": "L1",
                                "region": "r",
                                "name": "t",
                                "type": "储备站",
                                "tier": "后方",
                                "note": "old",
                                "noteAt": 1767225600000,
                                "piles": [
                                    {"deleted": True},
                                    {"status": "deleted"},
                                    {
                                        "id": "old1",
                                        "name": "Test",
                                        "access": "Private",
                                        "refreshedAt": 1767225600000,
                                        "sections": data["sections"],
                                    },
                                ],
                            }
                        ],
                        "mapNotes": {"r": {"text": "map", "at": "2026-01-01T00:00:00Z"}},
                        "prio": {
                            "RPG (Crate)": {"lv": 3, "at": "2026-01-01T00:00:00Z"},
                            "x": {"lv": 0},
                        },
                        "notice": {"text": "旧公告", "at": "2026-01-01T00:00:00Z", "by": "Old"},
                    }
                }
            ]
        )
    )
    report = migrate(tmp_path)
    assert not report["committed"] and report["deleted_warehouses"] == 2
    assert migrate(tmp_path, True)["unlinked"] == 1
    assert migrate(tmp_path, True)["already_imported"]
    login = client.post(A + "/login", json=creds).json()
    assert login["profile"]["role"] == "super_admin"
    client.headers["Authorization"] = "Bearer " + login["token"]
    assert client.get(I + "/archive").json() == {"series": {}, "logs": []}
    [loc] = client.get(I + "/locations").json()
    assert (loc["tier"], loc["note"], loc["note_at"][:10]) == ("后勤", "old", "2026-01-01")
    assert loc["structure"] == "储备站"
    # 游戏文本写「储备站」，旧同步工具写「仓库」，都应命中同一个仓库。
    for kind in ("储备站", "仓库", "Storage Depot"):
        text = f"r - t - {kind} - Test - Private - X: 0.3 Y: 0.4\nsample,1\nsample,2"
        [result] = client.post(I + "/parse/batch", json={"text": text}).json()
        assert result["warehouse_id"] == "old1" and not result["error"]
        assert result["header"]["structure"] == "储备站"
    assert client.get(I + "/map-notes").json()[0]["note"] == "map"
    assert [(p["item"], p["level"]) for p in client.get(I + "/priorities").json()] == [("rpg", 3)]
    assert client.get("/api/v1/notice").json()["author"] == "Old"
    path = W + "/old1"
    assert datetime.fromisoformat(client.get(path).json()["observed_at"]) == datetime(
        2026, 1, 1, tzinfo=UTC
    )
    points = client.get(I + "/trends", params={"item": "sample"}).json()["points"]
    assert [q for _, q in points] == [4]
    assert client.put(path + "/snapshot", json=snapshot(qty=7)).status_code == 200
    assert client.get(path + "/changes").json()["deltas"] == [{"name": "sample", "delta": 3}]
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "015")
    command.upgrade(cfg, "head")
    client.headers["Authorization"] = (
        "Bearer " + client.post(A + "/login", json=creds).json()["token"]
    )
    assert client.get(path + "/changes").json()["deltas"] == [{"name": "sample", "delta": 3}]
    assert (
        client.post(path + "/actions", json={"action": "delete", "version": 2}).status_code == 200
    )
    with connect() as db:
        assert not db.execute("SELECT 1 FROM legacy_stock_baselines").fetchone()


def test_locations_and_attributes(admin):
    path = create(admin)
    wid = path.rsplit("/", 1)[-1]
    [loc] = admin.get(I + "/locations").json()
    assert (loc["tier"], loc["warehouses"], loc["version"]) == ("其他", 1, 1)
    edit = {"version": 1, "region": "R2", "town": "t", "structure": "port", "tier": "前线"}
    moved = admin.put(I + "/locations/" + loc["id"], json=edit).json()
    assert (moved["region"], moved["version"]) == ("R2", 2)
    assert admin.put(I + "/locations/" + loc["id"], json=edit).status_code == 409
    assert admin.get(path).json()["region"] == "R2"
    note = admin.patch(I + "/locations/" + loc["id"] + "/note", json={"version": 2, "note": "n"})
    assert note.json()["version"] == 3
    other = admin.post(W, json={**data, "region": "elsewhere", "tier": "后勤"}).json()
    assert other["tier"] == "后勤"
    renamed = {"version": 1, "name": "Depot", "access": "Public", "location_id": loc["id"]}
    assert admin.patch(W + "/" + other["id"], json=renamed).status_code == 409
    renamed["name"] = "Second"
    changed = admin.patch(W + "/" + other["id"], json=renamed).json()
    assert (changed["region"], changed["access"], changed["version"]) == ("R2", "Public", 2)
    empty_id = other["location_id"]
    assert admin.delete(I + "/locations/" + loc["id"], params={"version": 3}).status_code == 409
    assert admin.delete(I + "/locations/" + empty_id, params={"version": 1}).status_code == 204
    assert [x["id"] for x in admin.get(I + "/locations").json()] == [loc["id"]]
    actions = [e["action"] for e in admin.get(I + "/events").json()]
    assert actions[:3] == ["delete", "edit", "create"] and "note" in actions
    stock = admin.get(I + "/stock").json()
    assert {(s["warehouse_id"], s["row"], s["qty"]) for s in stock} == {
        (wid, 0, 4),
        (other["id"], 0, 4),
    }
    assert len(admin.get(I + "/stock", params={"include_zero": True}).json()) == 4


def test_member_location_limits(member):
    assert member.post(W, json={**data, "tier": "前线"}).status_code == 403
    created = seed_warehouse(member, data).json()
    assert created["tier"] == "其他"
    edit = {"version": 1, "region": "x", "town": "t", "structure": "s", "tier": "前线"}
    assert member.put(I + "/locations/" + created["location_id"], json=edit).status_code == 403
    attrs = {"version": 1, "name": "x", "access": "Reserve", "location_id": created["location_id"]}
    assert member.patch(W + "/" + created["id"], json=attrs).status_code == 403
    note = I + "/map-notes/Deadlands"
    assert member.put(note, json={"version": 1, "note": "x"}).status_code == 409
    saved = member.put(note, json={"version": 0, "note": "front"}).json()
    assert (saved["version"], saved["username"]) == (1, "testuser")
    assert member.put(note, json={"version": 0, "note": "again"}).status_code == 409
    assert member.put(note, json={"version": 1, "note": " "}).json() is None
    assert member.get(I + "/map-notes").json() == []


def test_known_regions_and_legacy_alias(admin):
    from hub.regions import DATA, canonical, place

    assert place("AllodsBight", "Scurvyshire", "Storage Depot") == (
        "Allod's Bight",
        "Scurvyshire",
        "储备站",
    )
    assert place("AllodsBightHex", "MercysWail", "Seaport") == (
        "Allod's Bight",
        "Mercy's Wail",
        "海港",
    )
    assert place("Terminus", "MercysWail", "Custom") == ("Terminus", "MercysWail", "Custom")

    for hex_id, display in DATA["names"].items():
        assert (
            canonical(hex_id)
            == canonical(display)
            == canonical(hex_id.removesuffix("Hex"))
            == display
        )
    body = {**data, "region": "Clahstra", "town": "Sample"}
    created = admin.post(W, json=body).json()
    assert created["region"] == "The Clahstra"
    with connect() as db:
        db.execute("UPDATE locations SET region='Clahstra'")
    for region in ("Clahstra", "ClahstraHex", "The Clahstra"):
        text = f"{region} - Sample - port - Depot - Reserve - X: 0.3 Y: 0.4\nsample,1\nsample,2"
        [result] = admin.post(I + "/parse/batch", json={"text": text}).json()
        assert result["warehouse_id"] == created["id"] and not result["error"]
        assert admin.post(W, json={**body, "region": region}).status_code == 409
    with connect() as db:
        db.execute(
            "INSERT INTO locations(id,region,town,structure) VALUES('dup','The Clahstra','Sample','port')"
        )
    [bad] = admin.post(I + "/parse/batch", json={"text": text}).json()
    assert bad["error"] == "ambiguous_location"


def test_batch_parse(member):
    create(member)
    text = (
        "r - t - port - Depot - Reserve - X: 1 Y: 2,2026.01.02-00.00.00\nsample,1\nsample,7\n\n"
        "r - t - port - Fresh - X: 1 Y: 2\nnew item,3\n"
        "r - t - port - Open - Public - X: 1 Y: 2\nx,1\n"
        "r - t - port - Broken - X: 1 Y: 2\nbad row\n"
    )
    first, fresh, public, broken = member.post(I + "/parse/batch", json={"text": text}).json()
    assert (first["version"], first["error"], first["preview"]["changed"]) == (1, None, 2)
    assert first["preview"]["header"]["local_time"] == "2026-01-02T00:00:00"
    assert fresh["error"] == "admin_required" and fresh["preview"] is None
    assert first["preview"]["header"]["observed_at"] == "2026-01-02T00:00:00Z"
    assert public["error"] == "admin_required" and broken["error"] == "invalid_row:10"
    [only] = member.post(I + "/parse/batch", json={"text": "a,1"}).json()
    assert only["error"] == "missing_header"
    assert (
        member.post(I + "/parse", json={"text": text}).json()["detail"] == "one_warehouse_at_a_time"
    )


def test_import_translations_keep_packaging_and_original_labels():
    from hub.imports import merge

    sections = [
        {
            "label": "A",
            "rows": [
                {"name": "Booker风暴步枪Model 838（箱装）", "qty": 3},
                {"name": "Booker Storm Rifle Model 838", "qty": 5},
            ],
        }
    ]
    result = merge(
        [[{"name": "Booker Storm Rifle Model 838 (Crate)", "qty": 9}]], sections, "Reserve"
    )
    assert (result["changed"], result["retained"], result["added"]) == (1, 1, 0)
    assert sections[0]["rows"] == [
        {"name": "Booker风暴步枪Model 838（箱装）", "qty": 9},
        {"name": "Booker Storm Rifle Model 838", "qty": 5},
    ]


def test_storage_depot_layout(admin):
    """储备站文本缺少大型载具行，同步工具写过之后仍能粘贴，两种建筑部件不混淆。"""
    from hub.imports import TEMPLATE, TEMPLATE_GROUPS

    head = "r - t - 储备站 - Depot - Private - X: 0.3 Y: 0.4,2026.01.0{}-00.00.00"
    parts = {"FortConstructionPart": 5, "FortStructurePart": 7}

    def rows(depot, skip=()):
        groups = [[] for _ in range(TEMPLATE_GROUPS)]
        for i, e in enumerate(TEMPLATE):
            if i in skip or (depot and e["seg"] == 2 and len(groups[1]) >= 108):
                continue
            name = "建筑部件" if depot and e["code"] in parts else e["name"]
            qty = parts.get(e["code"], 0) + (depot and e["code"] in parts)
            groups[e["seg"] - 1].append(f"{name}{' (箱装)' if e['crated'] else ''},{qty}")
        return "\n\n".join("\n".join(g) for g in groups)

    def parse(text):
        [item] = admin.post(I + "/parse/batch", json={"text": text}).json()
        return item

    first = parse(head.format(1) + "\n" + rows(False))
    body = {k: first["header"][k] for k in ("region", "town", "structure", "name")}
    body |= {"access": "Private", "observed_at": "2026-01-01T00:00:00Z", "complete": True}
    made = admin.post(W, json=body | {"sections": first["preview"]["sections"]})
    assert made.status_code == 201
    second = parse(head.format(2) + "\n" + rows(True))
    assert (second["warehouse_id"], second["error"]) == (made.json()["id"], None)
    assert second["preview"]["added"] == 0 and second["preview"]["changed"] == 2
    got = {r["name"]: r["qty"] for r in second["preview"]["sections"][3]["rows"]}
    assert (got["Construction Parts"], got["Structure Parts"]) == (6, 8)
    # 建筑部件所在的组不完整时仍要求人工核对。
    gap = next(i for i, e in enumerate(TEMPLATE) if e["seg"] == 4 and e["code"] not in parts)
    assert parse(head.format(3) + "\n" + rows(True, {gap}))["error"] == "ambiguous_fort_parts"


def test_ambiguous_fort_parts(member):
    old = [{"label": "old", "rows": [{"name": "建筑部件", "qty": 8}]}]
    w = seed_warehouse(member, {**data, "sections": old}).json()
    req = {"warehouse_id": w["id"], "version": 1, "text": "Structure Parts,3"}
    assert member.post(I + "/parse", json=req).json()["detail"] == "ambiguous_fort_parts"
    assert member.get(W + "/" + w["id"]).json()["sections"] == old


def test_game_production():
    import re

    def read(name):
        return json.loads((Path("packages/game-data") / f"{name}.json").read_text("utf8"))

    items = read("items")
    assert all(re.search("[一-龥]", v["names"]["display"]) for v in items.values())
    assert items["RifleW"]["names"]["display"] == "No.2 Loughcaster 步枪"
    assert all(r["code"] for r in read("sync/game_template"))
    production = read("production")
    routes = production["routes"]
    # Vehicles the item table does not list yet only feed the facility calculator.
    products = production["products"]
    assert not set(products) & set(items)
    for key, p in products.items():
        assert p["en"] and re.search("[一-龥]", p["zh"]) and key in routes
        assert (Path("packages/game-data") / p["icon"]).is_file()
    outputs = set(routes) | {r["item_id"] for r in read("recipes")["items"]}
    assert set(items) - outputs == set(production["acquisition"])
    for key, group in routes.items():
        assert (key in items or key in products) and group
        for route in group:
            assert route["qty"] > 0
            for mat in route["inputs"]:
                assert mat["qty"] > 0
                if mat["item_id"]:
                    assert mat["item_id"] in items
    for code, cost in [
        ("FortConstructionPart", [250, 225, 225]),
        ("FortStructurePart", [50, 40, 15]),
    ]:
        [route] = routes[code]
        assert [r["qty"] for r in route["inputs"]] == cost
        assert route["power"] == 2 and route["seconds"] == 300
    assert read("manifest")["counts"]["production_routes"] == sum(map(len, routes.values()))


def test_game_data_package():
    root = Path("packages/game-data")
    manifest = json.loads((root / "manifest.json").read_text("utf8"))
    aliases = json.loads((root / "aliases.json").read_text("utf8"))
    items = json.loads((root / "items.json").read_text("utf8"))
    template = json.loads((root / "sync/game_template.json").read_text("utf8"))
    from scripts.import_game_data import norm_item_name

    for row in template:
        if row["crated"]:
            assert items[aliases["aliases"][norm_item_name(row["name"])]]["cratable"]
    for code in ("ArmourMedicUniformC", "LightBoatSonarC", "SubmarineLightC"):
        assert code.lower() in aliases["display"] or code.lower() in aliases["aliases"]
    assert aliases["aliases"]["construction parts"] == "FortConstructionPart"
    assert aliases["aliases"]["structure parts"] == "FortStructurePart"
    assert manifest["version"] and len(aliases["aliases"]) > 600
    assert all((root / path).is_file() for path in set(aliases["icons"].values()))
    tracked = subprocess.run(
        ["git", "ls-files", str(root)], capture_output=True, text=True, check=True
    ).stdout.split()
    assert {"packages/game-data/aliases.json", "packages/game-data/items.json"} <= set(tracked)


@pytest.mark.parametrize("item", ["曲射/火箭弹", "ARC/RPG", "穿甲/火箭弹"])
def test_priority_with_slash_without_stock(admin, item):
    path = I + "/priorities/" + item.replace("/", "%2F")
    result = admin.put(path, json={"level": 3})
    assert result.status_code == 200
    assert result.json()["item"] == item.lower()
    assert admin.get(I + "/priorities").json() == [result.json()]
    assert admin.put(path, json={"level": 0}).json() is None
    assert admin.get(I + "/priorities").json() == []


def test_demand_priority_transaction(admin):
    base = admin.get(I + "/demand").json()[0]
    path = I + "/demand/" + base["id"]
    body = {"name": base["name"], "enabled": True, "version": base["version"]}

    def save(level):
        items = [{"item": "ATRPGIndirectAmmo", "need": level * 30}]
        edits = [{"item": "曲射/火箭弹", "level": level}]
        return admin.put(path, json={**body, "items": items, "priority_changes": edits})

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, [2, 3]))
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = next(n for n, r in enumerate(results, 2) if r.status_code == 200)
    saved = admin.get(I + "/demand").json()[0]
    assert saved["items"][0]["need"] == winner * 30
    assert admin.get(I + "/priorities").json()[0]["level"] == winner
    body["version"] = saved["version"]
    clear = {"item": "曲射/火箭弹", "level": 0}
    duplicate = {"item": "曲射/火箭弹（箱装）", "level": 1}
    assert admin.put(path, json={**body, "priority_changes": [clear, duplicate]}).status_code == 422
    assert admin.get(I + "/demand").json()[0] == saved
    assert admin.get(I + "/priorities").json()[0]["level"] == winner
    add = {"item": "ARC/RPG", "level": 3}
    assert admin.put(path, json={**body, "priority_changes": [clear, add]}).status_code == 200
    rows = admin.get(I + "/priorities").json()
    assert [(r["item"], r["level"]) for r in rows] == [("arc/rpg", 3)]
    extra = admin.post(I + "/demand", json={"name": "extra"}).json()
    body.update(version=extra["version"], priority_changes=[clear])
    assert admin.put(I + "/demand/" + extra["id"], json=body).status_code == 422


def test_legacy_priority_invalidates_open_draft(admin):
    base = admin.get(I + "/demand").json()[0]
    assert admin.put(I + "/priorities/ARC%2FRPG", json={"level": 3}).status_code == 200
    body = {"name": base["name"], "enabled": True, "version": base["version"]}
    assert admin.put(I + "/demand/" + base["id"], json=body).status_code == 409


def test_api_diagnostics(member, caplog, monkeypatch):
    assert member.get("/api/v1/admin/errors").status_code == 403
    missing = member.put(
        I + "/unlisted-private-name?secret=private-query", json={"x": "private-body"}
    )
    assert missing.status_code == 404
    request_id = missing.headers["X-Request-ID"]
    assert request_id in caplog.text
    promote("testuser", "admin")
    record = member.get("/api/v1/admin/errors").json()[0]
    assert record["request_id"] == request_id and record["status"] == 404
    assert record["route"] == "<unmatched>"

    def broken():
        raise RuntimeError("private-exception")

    monkeypatch.setattr("hub.main.connect", broken)
    failed = member.get("/api/health")
    assert failed.status_code == 500
    assert failed.headers["X-Request-ID"] in caplog.text
    assert "RuntimeError" in caplog.text
    assert "private-" not in caplog.text + failed.text + str(record)


def test_expected_rejections_are_not_failures(admin, client, caplog):
    log = "/api/v1/admin/errors"
    wrong = {"username": "nobody", "password": "wrong-password"}
    denied = client.post("/api/v1/auth/login", json=wrong)
    assert denied.status_code == 401
    body = {"current_password": "wrong-password", "new_password": "another-password"}
    mistyped = admin.post("/api/v1/auth/password", json=body)
    assert mistyped.json() == {"detail": "incorrect_password"}
    missing = admin.get("/api/v1/unlisted")
    rows = {r["request_id"]: r["expected"] for r in admin.get(log).json()}
    assert rows[denied.headers["X-Request-ID"]] is True
    assert rows[mistyped.headers["X-Request-ID"]] is True
    assert rows[missing.headers["X-Request-ID"]] is False
    # 大量登录失败不会挤掉需要排查的报错。
    diagnostics.rejected.extendleft([diagnostics.rejected[0]] * 250)
    listed = [r["request_id"] for r in admin.get(log).json()]
    assert missing.headers["X-Request-ID"] in listed
    line = next(r for r in caplog.records if denied.headers["X-Request-ID"] in r.getMessage())
    assert line.levelname == "INFO" and line.getMessage().startswith("api_rejected ")


def test_priorities_templates_and_trends(admin):
    path = W + "/" + admin.post(W, json={**data, "tier": "前线"}).json()["id"]
    p = I + "/priorities/"
    assert admin.put(p + "Sample（箱装）", json={"level": 2}).json()["item"] == "sample"
    assert [x["level"] for x in admin.get(I + "/priorities").json()] == [2]
    assert admin.put(p + "sample", json={"level": 0}).json() is None
    body = {"name": "前线", "items": [{"name": "sample", "qty": 10}], "all_warehouses": True}
    tpl = admin.post(I + "/templates", json=body).json()
    changed = admin.put(I + "/templates/" + tpl["id"], json={**body, "version": 1, "note": "n"})
    assert changed.json()["version"] == 2
    assert admin.put(I + "/templates/" + tpl["id"], json={**body, "version": 1}).status_code == 409
    assert admin.delete(I + "/templates/bad", params={"version": 2}).status_code == 404
    assert admin.delete(I + "/templates/" + tpl["id"], params={"version": 2}).status_code == 204
    assert admin.get(I + "/templates").json() == []
    admin.put(path + "/snapshot", json=snapshot(qty=7))
    points = admin.get(I + "/trends", params={"item": "Sample (Crate)"}).json()["points"]
    assert [q for _, q in points] == [4, 7]


def test_demand_append_serializes_order(admin):
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda n: admin.post(I + "/demand", json={"name": str(n)}), [1, 2]))
    assert all(r.status_code == 201 for r in results)
    with connect() as db:
        indexes = db.execute("SELECT sort_index FROM demand_layers WHERE NOT base").fetchall()
    assert len({r["sort_index"] for r in indexes}) == 2


def test_demand_layers(admin):
    d = I + "/demand"
    base = admin.get(d).json()[0]
    assert base["base"] and base["enabled"] and base["items"] == []
    items = [{"item": "Cloth", "need": 600, "front": 100, "prio": 1}]
    body = {"name": "基础", "items": items, "enabled": True, "version": 1}
    assert admin.put(f"{d}/{base['id']}", json=body).json()["items"] == items
    assert admin.put(f"{d}/{base['id']}", json=body).status_code == 409
    off = {**body, "enabled": False, "version": 2}
    assert admin.put(f"{d}/{base['id']}", json=off).json()["detail"] == "base_required"
    assert admin.delete(f"{d}/{base['id']}", params={"version": 2}).status_code == 409
    extra = admin.post(d, json={"name": " T2 ", "items": items}).json()
    assert (extra["name"], extra["enabled"], extra["base"]) == ("T2", False, False)
    assert [x["name"] for x in admin.get(d).json()] == ["基础", "T2"]
    assert "demand" in admin.get(I + "/export").json()
    assert admin.delete(f"{d}/{extra['id']}", params={"version": 1}).status_code == 204
    assert len(admin.get(d).json()) == 1
    for bad in (
        {"name": " ", "items": []},
        {"name": "x", "items": items * 2},
        {"name": "x", "items": [{"item": "Cloth", "need": 1, "front": 2}]},
    ):
        assert admin.post(d, json=bad).status_code == 422


def test_demand_schedule(admin, monkeypatch):
    from hub import board

    path = I + "/demand"
    body = {"name": "extra", "enabled": True}
    first = admin.post(path, json=body).json()
    url = path + "/" + first["id"]
    assert first["schedule"]["kind"] == "temporary"
    assert (
        datetime.fromisoformat(first["expires_at"]) - datetime.fromisoformat(first["updated_at"])
    ).total_seconds() == 3 * 86400
    edited = admin.put(url, json={**body, "version": 1}).json()
    assert edited["expires_at"] == first["expires_at"]
    with connect() as db:
        db.execute("UPDATE demand_layers SET expires_at=now() WHERE NOT base")
    expired = admin.get(path).json()[1]
    assert expired["expired"] and not expired["enabled"]

    rule = {"kind": "war", "after_day": 2, "before_day": 5}
    monkeypatch.setattr(board, "war_day", lambda: None)
    war = admin.put(url, json={**body, "version": 2, "schedule": rule}).json()
    assert not war["enabled"] and war["expires_at"] is None
    for day in (2, 3, 4, 5):
        monkeypatch.setattr(board, "war_day", lambda day=day: day)
        assert admin.get(path).json()[1]["enabled"] == (day in (3, 4))
    for invalid in ({"kind": "war"}, {**rule, "before_day": 3}):
        assert admin.post(path, json={**body, "schedule": invalid}).status_code == 422
    later = admin.post(path, json={**body, "schedule": {"kind": "war", "after_day": 30}}).json()
    assert not later["enabled"]
    monkeypatch.setattr(board, "war_day", lambda: 31)
    assert admin.get(path).json()[2]["enabled"]
    order = [{"id": r["id"], "version": r["version"]} for r in (later, war)]
    assert admin.put(path + "/order", json=order).status_code == 204
    assert admin.put(path + "/order", json=order).status_code == 409
    assert [r["id"] for r in admin.get(path).json()[1:]] == [later["id"], war["id"]]


def test_demand_order_admin_only(member):
    assert member.put(I + "/demand/order", json=[]).status_code == 403


def test_demand_lifetime(admin):
    path = I + "/demand"
    permanent = {"name": "P", "enabled": True, "schedule": {"kind": "permanent"}}
    first = admin.post(path, json=permanent).json()
    assert first["schedule"]["kind"] == "permanent" and first["expires_at"] is None
    url = path + "/" + first["id"]
    temporary = {**permanent, "schedule": {"kind": "temporary"}, "version": 1}
    for year in (2090, 2091):
        temporary["expires_at"] = f"{year}-02-01T12:00:00+09:00"
        item = admin.put(url, json=temporary).json()
        assert datetime.fromisoformat(item["expires_at"]) == datetime.fromisoformat(
            temporary["expires_at"]
        )
        temporary["version"] = item["version"]
    item = admin.put(url, json={**permanent, "version": 3}).json()
    assert item["enabled"] and item["expires_at"] is None
    assert (
        admin.post(path, json={**permanent, "expires_at": temporary["expires_at"]}).status_code
        == 422
    )
    temporary.update(version=4, expires_at="2000-01-01T00:00:00Z")
    assert admin.put(url, json=temporary).status_code == 422


def test_war_days(monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace

    from hub import board

    monkeypatch.setattr(board, "war_cache", {})
    clock = SimpleNamespace(monotonic=lambda: 0, time=lambda: 1000)
    monkeypatch.setattr(board, "time", clock)
    data = {"conquestStartTime": 1000000, "conquestEndTime": None}

    def fetch(url, timeout):
        assert url.endswith("/worldconquest/war")
        return BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(board.urllib.request, "urlopen", fetch)
    assert board.war_day() == 1
    clock.time = lambda: 1000 + 86400
    assert board.war_day() == 2

    def unavailable(url, timeout):
        raise TimeoutError

    monkeypatch.setattr(board.urllib.request, "urlopen", unavailable)
    clock.monotonic = lambda: 61
    assert board.war_day() == 2
    clock.monotonic = lambda: 901
    assert board.war_day() is None
    monkeypatch.setattr(board.urllib.request, "urlopen", fetch)
    clock.monotonic = lambda: 917
    assert board.war_day() == 2
    data["conquestEndTime"] = 1000001
    clock.monotonic = lambda: 980
    assert board.war_day() is None


def test_tasks_and_claims(admin):
    t, c = "/api/v1/tasks", "/api/v1/tasks/claims"
    task = admin.post(t, json={"text": " 去前线厂填料 ", "level": 1}).json()
    assert task["text"] == "去前线厂填料" and task["author"] == "Tester"
    assert admin.post(t, json={"text": "  ", "level": 1}).status_code == 422
    key = f"order:{task['id']}"
    first = admin.post(c, json={"key": key, "claimed": True}).json()
    assert first[0]["mine"] and 3590 < first[0]["seconds"] <= 3600
    other = {"username": "second", "password": "test-Only-123"}
    admin.post(A + "/register", json={**other, "game_name": "Second"})
    promote("second")
    token = admin.post(A + "/login", json=other).json()["token"]
    h = {"Authorization": "Bearer " + token}
    assert [
        x["mine"] for x in admin.post(c, json={"key": key, "claimed": True}, headers=h).json()
    ] == [False, True]
    assert admin.post(t, json={"text": "x", "level": 1}, headers=h).status_code == 403
    assert admin.delete(f"{t}/{task['id']}", headers=h).status_code == 403
    assert admin.post(I + "/demand", json={"name": "x"}, headers=h).status_code == 403
    left = admin.post(c, json={"key": key, "claimed": False}, headers=h).json()
    assert [x["game_name"] for x in left] == ["Tester"]
    with connect() as db:
        db.execute("UPDATE task_claims SET at=now()-interval '61 minutes'")
    over = admin.get(c).json()
    assert over[0]["done"] and 3500 < over[0]["seconds"] <= 3600 == over[0]["keeps"]
    with connect() as db:
        db.execute("UPDATE task_claims SET at=now()-interval '121 minutes'")
    assert admin.get(c).json() == []
    assert len(admin.post(c, json={"key": key, "claimed": True}).json()) == 1
    assert admin.delete(f"{t}/{task['id']}").status_code == 204
    assert admin.get(t).json() == admin.get(c).json() == []
    assert admin.delete(f"{t}/{task['id']}").status_code == 404
    assert admin.post(c, json={"key": key, "claimed": True}).status_code == 404


def test_task_detail_and_marks(admin):
    t = "/api/v1/tasks"
    mark = {
        "hex": "TerminusHex",
        "label": "",
        "points": [{"x": 0.5, "y": 0.25}, {"x": 0.1, "y": 0.9}],
    }
    other = {"hex": "DeadLandsHex", "label": "送货点", "points": [{"x": 0.3, "y": 0.3}]}
    task = admin.post(
        t,
        json={
            "text": "填料",
            "body": " 带基础材料\n到 1 号点 ",
            "level": 1,
            "marks": [mark, {**other, "label": " 送货点 "}],
        },
    ).json()
    assert (task["body"], task["marks"], task["version"]) == (
        "带基础材料\n到 1 号点",
        [mark, other],
        1,
    )
    plain = admin.post(t, json={"text": "只有标题", "level": 2}).json()
    assert plain["body"] == "" and plain["marks"] == []
    for bad in [
        [{**mark, "points": []}],
        [{**mark, "hex": "../x"}],
        [{**mark, "points": [{"x": 2, "y": 0}]}],
        [{**mark, "label": "x" * 31}],
        [mark] * 11,
    ]:
        assert admin.post(t, json={"text": "x", "level": 1, "marks": bad}).status_code == 422
    assert admin.post(t, json={"text": "x", "level": 1, "mark": mark}).status_code == 422
    url = f"{t}/{task['id']}"
    new = {"text": "填料改", "level": 3, "version": 1, "marks": [other]}
    done = admin.put(url, json=new).json()
    assert (done["text"], done["body"], done["level"], done["marks"], done["version"]) == (
        "填料改",
        "",
        3,
        [other],
        2,
    )
    assert admin.put(url, json=new).status_code == 409
    assert admin.put(f"{t}/999999", json=new).status_code == 404
    assert next(x for x in admin.get(t).json() if x["id"] == task["id"])["marks"] == [other]
    exported = admin.get(I + "/export").json()["tasks"][0]
    assert (exported["text"], exported["marks"]) == ("填料改", [other])
    cleared = admin.put(url, json={"text": "填料改", "level": 3, "version": 2}).json()
    assert cleared["marks"] == []


def test_claim_done(admin):
    c, key = "/api/v1/tasks/claims", "大工厂:Sample:0"
    post = lambda **b: admin.post(c, json={"key": key, "claimed": True, **b})
    assert post(done=True).status_code == 404
    assert post(claimed=False, done=True).status_code == 422
    assert not post(items=["Sample (Crate)", "sample"]).json()[0]["done"]
    row = post(done=True).json()[0]
    assert row["done"] and row["mine"] and 86390 < row["seconds"] <= 86400 == row["keeps"]
    # 到时自动完成后再点完成，不会重新计时。
    with connect() as db:
        db.execute("UPDATE task_claims SET done_at=NULL,at=now()-interval '3 hours'")
    assert post(done=True).json()[0]["seconds"] <= 22 * 3600
    other = {"username": "second", "password": "test-Only-123"}
    admin.post(A + "/register", json={**other, "game_name": "Second"})
    promote("second")
    token = admin.post(A + "/login", json=other).json()["token"]
    h = {"Authorization": "Bearer " + token}
    off = {"key": key, "claimed": False}
    assert len(admin.post(c, json=off, headers=h).json()) == 1
    # 只有相关物品的库存变化会清掉完成标记，进行中的领取不受影响。
    admin.post(c, json={"key": "普通工厂:Sample:0", "claimed": True, "items": ["Sample"]})
    sql = "INSERT INTO stock_history(item,at,qty) VALUES(%s,now(),1)"
    with connect() as db:
        db.execute(sql, ("other",))
    assert len(admin.get(c).json()) == 2
    with connect() as db:
        db.execute(sql, ("sample",))
    assert [x["key"] for x in admin.get(c).json()] == ["普通工厂:Sample:0"]
    # 管理员可以撤销别人的完成，但不能取消别人进行中的领取。
    mine = {"key": key, "claimed": True}
    admin.post(c, json=mine, headers=h)
    assert len(admin.post(c, json=off).json()) == 2
    admin.post(c, json={**mine, "done": True}, headers=h)
    assert len(admin.post(c, json=off).json()) == 1


def test_refining_has_no_done_mark(admin):
    c, body = "/api/v1/tasks/claims", {"key": "精炼厂:Cloth:0", "claimed": True}
    assert admin.post(c, json=body).json()[0]["keeps"] == 0
    with connect() as db:
        db.execute("UPDATE task_claims SET at=now()-interval '61 minutes'")
    assert admin.get(c).json() == []
    assert 3590 < admin.post(c, json=body).json()[0]["seconds"] <= 3600


def test_member_logistics_limits(member):
    assert member.put(I + "/priorities/x", json={"level": 1}).status_code == 403
    body = {"name": "t", "items": [{"name": "x"}]}
    assert member.post(I + "/templates", json=body).status_code == 403
    assert member.put("/api/v1/notice", json={"text": "x", "version": 0}).status_code == 403
    assert member.get("/api/v1/notice").json() is None
    guide = "/api/v1/guides/frontline"
    assert member.put(guide, json={"text": "x", "version": 0}).status_code == 403
    assert member.get(guide).json() is None


def test_frontline_guide(admin):
    g = "/api/v1/guides/frontline"
    assert admin.get(g).json() is None
    assert admin.put(g, json={"text": "T港北侧", "version": 0}).json()["version"] == 1
    assert admin.put(g, json={"text": "旧版本", "version": 0}).status_code == 409
    changed = admin.put(g, json={"text": "T港南侧", "version": 1}).json()
    assert (changed["text"], changed["version"], changed["author"]) == ("T港南侧", 2, "Tester")
    assert admin.get("/api/v1/inventory/export").json()["guides"][0]["text"] == "T港南侧"
    assert admin.put(g, json={"text": " ", "version": 2}).json() is None
    assert admin.get("/api/v1/guides/other").status_code == 422


def test_guide_marks(admin):
    g = "/api/v1/guides/source"
    mark = {"hex": "TerminusHex", "label": "", "points": [{"x": 0.5, "y": 0.25}]}
    two = [mark, {**mark, "hex": "DeadLandsHex", "label": "后门"}]
    made = admin.put(g, json={"text": "", "version": 0, "marks": two}).json()
    assert (made["text"], made["marks"], made["version"]) == ("", two, 1)
    assert admin.get(g).json()["marks"] == two
    assert admin.get("/api/v1/guides/frontline").json() is None
    bad = {"text": "x", "version": 1, "marks": [{"hex": "TerminusHex", "points": []}]}
    assert admin.put(g, json=bad).status_code == 422
    assert admin.put(g, json={"text": "x", "version": 1}).json()["marks"] == []
    assert admin.put(g, json={"text": "", "version": 2}).json() is None


def test_notice_feedback_presence(admin):
    n = "/api/v1/notice"
    assert admin.put(n, json={"text": "集合", "version": 0}).json()["author"] == "Tester"
    assert admin.put(n, json={"text": "again", "version": 0}).status_code == 409
    assert admin.put(n, json={"text": "", "version": 1}).json() is None
    f = "/api/v1/feedback"
    item = admin.post(f, json={"kind": "bug", "text": "broken", "contact": "qq"}).json()
    assert item["mine"] and item["status"] == "open"
    assert admin.patch(f"{f}/{item['id']}", json={"status": "done"}).json()["status"] == "done"
    assert admin.delete(f"{f}/{item['id']}").status_code == 204
    assert admin.get(f).json() == []
    online = admin.post("/api/v1/presence").json()
    assert [o["game_name"] for o in online] == ["Tester"]
    assert admin.post("/api/v1/presence").json()[0]["since"] == online[0]["since"]


def test_aims(member):
    a = "/api/v1/aims"
    assert member.get(a).json() == []
    first = member.put(a + "/me", json={"distance": 845, "azimuth": 127.5, "note": " 碉堡 "}).json()
    assert [(x["distance"], x["azimuth"], x["note"], x["mine"]) for x in first] == [
        (845, 127.5, "碉堡", True)
    ]
    again = member.put(a + "/me", json={"distance": 860.04, "azimuth": 360}).json()[0]
    assert (again["id"], again["distance"], again["azimuth"]) == (first[0]["id"], 860, 0)
    assert again["version"] == 2 and again["age"] < 5
    for bad in ({"distance": -1, "azimuth": 0}, {"distance": 1, "azimuth": 361}):
        assert member.put(a + "/me", json=bad).status_code == 422
    assert member.delete(a + "/me").json() == []
    assert member.put(a + "/me", json={"distance": 1, "azimuth": 359.96}).json()[0]["azimuth"] == 0
    with connect() as db:
        db.execute("UPDATE aims SET at=now()-interval '13 hours'")
    assert member.get(a).json() == []


def test_changes(admin):
    path = create(admin)
    first = admin.get(path + "/changes").json()
    assert (first["action"], first["username"]) == ("create", "testuser")
    assert first["deltas"] == [{"name": "sample", "delta": 4}]
    admin.put(path + "/snapshot", json=snapshot(qty=1))
    assert admin.get(path + "/changes").json()["deltas"] == [{"name": "sample", "delta": -3}]


def test_rename_events_and_export(member):
    assert member.patch(A + "/me", json={"game_name": "Renamed"}).json()["game_name"] == "Renamed"
    create(member)
    assert member.get(I + "/events").status_code == 403
    assert member.get(I + "/export").status_code == 403
    with connect() as db:
        db.execute("UPDATE accounts SET role='admin'")
    dump = member.get(I + "/export").json()
    assert len(dump["warehouses"]) == 1 and "pwd_hash" not in json.dumps(dump)


def test_devices(admin):
    D = "/api/v1/devices"
    session = admin.headers["Authorization"]
    created = admin.post(D, json={"name": " 桌面 "})
    assert created.status_code == 201 and created.headers["Cache-Control"] == "no-store"
    device = created.json()
    assert device["token"].startswith("fhd_") and device["name"] == "桌面"
    assert [d["id"] for d in admin.get(D).json()] == [device["id"]]
    assert "token" not in admin.get(D).json()[0]
    admin.headers["Authorization"] = "Bearer " + device["token"]
    assert admin.get(A + "/me").json()["username"] == "testuser"
    path = create(admin)
    assert admin.put(path + "/snapshot", json=snapshot()).status_code == 200
    assert admin.post(path + "/resync", json=snapshot(2, 3)).status_code == 200
    assert admin.post(I + "/parse/batch", json={"text": "a,1"}).status_code == 200
    assert admin.get(W).status_code == 200
    for method, url in [
        ("post", D),
        ("get", D),
        ("get", A + "/accounts"),
        ("post", A + "/logout"),
        ("get", I + "/summary"),
        ("post", path + "/actions"),
    ]:
        assert getattr(admin, method)(url).status_code == 403, url
    with connect() as db:
        used = db.execute("SELECT last_used_at FROM devices").fetchone()["last_used_at"]
    admin.get(W)
    with connect() as db:
        assert db.execute("SELECT last_used_at FROM devices").fetchone()["last_used_at"] == used
        db.execute("UPDATE accounts SET role='member'")
    assert admin.post(path + "/resync", json=snapshot(3, 4)).status_code == 403
    admin.headers["Authorization"] = session
    assert admin.delete(D + "/" + device["id"]).status_code == 204
    assert admin.delete(D + "/" + device["id"]).status_code == 404
    admin.headers["Authorization"] = "Bearer " + device["token"]
    assert admin.get(W).json()["detail"] == "device_invalid"
    admin.headers["Authorization"] = "Bearer fhd_unknown"
    assert admin.get(W).status_code == 401


def test_device_ownership_and_password(admin):
    D = "/api/v1/devices"
    mine = admin.post(D, json={"name": "a"}).json()
    other = {"username": "second", "password": creds["password"]}
    assert admin.post(A + "/register", json={**other, "game_name": "Two"}).status_code == 201
    promote("second")
    second = TestClient(app)
    second.headers["Authorization"] = (
        "Bearer " + second.post(A + "/login", json=other).json()["token"]
    )
    theirs = second.post(D, json={"name": "b"}).json()
    assert second.get(D, params={"all": True}).status_code == 403
    assert second.delete(D + "/" + mine["id"]).status_code == 403
    assert {d["username"] for d in admin.get(D, params={"all": True}).json()} == {
        "testuser",
        "second",
    }
    assert admin.delete(D + "/" + theirs["id"]).status_code == 204
    assert second.post(D, json={"name": ""}).status_code == 422
    for i in range(20):
        assert second.post(D, json={"name": str(i)}).status_code == 201
    assert second.post(D, json={"name": "x"}).json()["detail"] == "too_many_devices"
    change = {"current_password": creds["password"], "new_password": "changed-test-only"}
    assert admin.post(A + "/password", json=change).status_code == 204
    device = TestClient(app)
    device.headers["Authorization"] = "Bearer " + mine["token"]
    assert device.get(W).status_code == 401
    assert len(second.get(D).json()) == 20


def test_sync_client_end_to_end(admin):
    """桌面客户端用设备令牌走真实接口：新建、快照、未变、已有仓库清零。"""
    from hubsync.api import ApiError, AuthError
    from hubsync.sync import Syncer

    token = admin.post("/api/v1/devices", json={"name": "pc"}).json()["token"]
    admin.headers["Authorization"] = "Bearer " + token

    class Adapter:
        def me(self):
            return self.request("GET", "/auth/me")

        def request(self, method, path, body=None):
            r = admin.request(method, "/api/v1" + path, json=body)
            if r.status_code >= 400:
                raise (AuthError if r.status_code == 401 else ApiError)(
                    r.status_code, r.json()["detail"]
                )
            return r.json()

    def pile(qty, ts, name="Alpha"):
        items = [{"code": "RifleW", "quantity": qty, "crated": True}]
        return {
            "name": name,
            "type": "Seaport",
            "hex": "DeadLandsHex",
            "is_reserve": True,
            "coords": {"x": 0.5, "y": 0.5},
            "timestamp": ts,
            "items": items,
        }

    state = {}
    first = Syncer(Adapter(), state, confirm_create=lambda header: True).run(
        [pile(5, "2026-01-01T00:00:00Z")]
    )
    assert [r.status for r in first.results] == ["created"], first.results
    [w] = admin.get(W).json()
    assert (w["access"], w["name"]) == ("Reserve", "Alpha")
    assert datetime.fromisoformat(w["observed_at"]) == datetime(2026, 1, 1, tzinfo=UTC)
    second = Syncer(Adapter(), state).run(
        [pile(7, "2026-01-02T00:00:00Z"), pile(0, "2026-01-02T00:00:00Z", "Z")]
    )
    assert [r.status for r in second.results] == ["updated", "skipped"]
    detail = admin.get(W + "/" + w["id"]).json()
    assert sum(r["qty"] for s in detail["sections"] for r in s["rows"]) == 7
    assert len(detail["sections"]) == 5
    assert Syncer(Adapter(), state).run([pile(7, "2026-01-02T00:00:00Z")]).count("unchanged") == 1
    stale = Syncer(Adapter(), {}).run([pile(7, "2026-01-01T12:00:00Z")])
    assert stale.results[0].status == "unchanged"

    # Distinct products must survive the full save → parse → database round trip.
    incoming = pile(3, "2026-01-03T00:00:00Z")
    incoming["items"].extend(
        [
            {"code": "FortConstructionPart", "quantity": 2, "crated": False},
            {"code": "FortStructurePart", "quantity": 5, "crated": False},
            {"code": "LightBoatSonarC", "quantity": 6, "crated": False},
            {"code": "ExampleExtra", "quantity": 4, "crated": False},
        ]
    )
    assert Syncer(Adapter(), state).run([incoming]).count("updated") == 1

    def counts():
        rows = admin.get(W + "/" + w["id"]).json()["sections"]
        return {r["name"]: r["qty"] for section in rows for r in section["rows"]}

    current = counts()
    assert current["Construction Parts"] == 2 and current["Structure Parts"] == 5
    assert (
        current["Type F - “Abyss Trawler”"] == 6
        and current["ExampleExtra"] == 4
        and "建筑部件" not in current
    )
    assert Syncer(Adapter(), state).run([pile(4, "2026-01-04T00:00:00Z")]).count("updated") == 1
    assert counts()["Type F - “Abyss Trawler”"] == counts()["ExampleExtra"] == 0
    empty = pile(0, "2026-01-05T00:00:00Z")
    empty["items"] = []
    assert Syncer(Adapter(), state).run([empty]).count("updated") == 1
    assert not any(counts().values())
    assert Syncer(Adapter(), state).run([empty]).count("unchanged") == 1


def test_item_custom_and_disable(member):
    assert member.put(I + "/item-custom", json={"original": "x", "name": "y"}).status_code == 403
    with connect() as db:
        db.execute("UPDATE accounts SET role='admin'")
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
    saved = member.put(
        I + "/item-custom", json={"original": "Bandages (Crate)", "name": "绷带", "icon_png": png}
    ).json()
    assert saved["item"] == "bandages" and saved["name"] == "绷带"
    assert TestClient(app).get(saved["icon"]).content.startswith(b"\x89PNG")
    assert member.get(I + "/item-custom").json()[0]["original"] == "Bandages (Crate)"
    bad = member.put(I + "/item-custom", json={"original": "x", "icon_png": "aGVsbG8="})
    assert bad.status_code == 422
    gone = member.put(I + "/item-custom", json={"original": "Bandages", "clear_icon": True})
    assert gone.json() is None and member.get(I + "/item-custom").json() == []

    other = TestClient(app)
    other.post(
        A + "/register", json={"username": "other", "password": "password1", "game_name": "Other"}
    )
    token = other.post(A + "/login", json={"username": "other", "password": "password1"}).json()[
        "token"
    ]
    other.headers["Authorization"] = "Bearer " + token
    body = {"disabled": True, "current_password": creds["password"]}
    assert member.put(A + "/accounts/testuser/status", json=body).status_code == 409
    assert member.put(A + "/accounts/other/status", json=body).status_code == 204
    assert other.get(A + "/me").status_code == 401
    relogin = other.post(A + "/login", json={"username": "other", "password": "password1"})
    assert relogin.json()["detail"] == "account_disabled"
    rows = {a["username"]: a for a in member.get(A + "/accounts").json()["accounts"]}
    assert rows["other"]["disabled"] and rows["testuser"]["last_login"]
    member.put(A + "/accounts/other/status", json={**body, "disabled": False})
    assert (
        other.post(A + "/login", json={"username": "other", "password": "password1"}).status_code
        == 200
    )


def test_location_position(member):
    body = {**data, "position": {"x": 0.45, "y": 0.66}}
    made = seed_warehouse(member, body).json()
    assert (made["x"], made["y"]) == (0.45, 0.66)
    path = W + "/" + made["id"]
    # 没有坐标的写入保留原位置。
    assert member.put(path + "/snapshot", json=snapshot()).json()["x"] == 0.45
    moved = {**snapshot(2, 3), "position": {"x": 0.5, "y": 0.6}}
    assert member.put(path + "/snapshot", json=moved).json()["x"] == 0.5
    bad = {**snapshot(3, 4), "position": {"x": 5, "y": 0.6}}
    assert member.put(path + "/snapshot", json=bad).status_code == 422
    for xy, expected in (("X: 0.45 Y: 0.66", {"x": 0.45, "y": 0.66}), ("X: 0 Y: 0", None)):
        text = f"r - t - port - Depot - Reserve - {xy},2026.01.01-08.00.00\nsample,1"
        parsed = member.post(I + "/parse", json={"text": text}).json()
        assert parsed["header"]["position"] == expected


def test_map_structures(client, member, monkeypatch):
    from hub import maps

    maps.failed.clear()
    path = "/api/v1/maps/TerminusHex/structures"
    calls = []
    port = {"kind": "seaport", "team": "COLONIALS", "x": 0.4, "y": 0.6}

    def fetch(hex_id):
        calls.append(hex_id)
        return [port]

    def down(hex_id):
        calls.append(hex_id)
        raise OSError

    monkeypatch.setattr(maps, "fetch", down)
    assert member.get(path).status_code == 503
    maps.failed.clear()
    monkeypatch.setattr(maps, "fetch", fetch)
    assert member.get(path).json()["items"] == [port]
    assert member.get(path).json()["stale"] is False and len(calls) == 2
    with connect() as db:
        db.execute("UPDATE map_structures SET at=now()-interval '1 day'")
    monkeypatch.setattr(maps, "fetch", down)
    old = member.get(path).json()
    assert old["stale"] and old["items"] == [port]
    # 失败后短时间内不再重复请求。
    assert member.get(path).json()["stale"] and len(calls) == 3
    assert member.get("/api/v1/maps/a.b/structures").status_code == 404
    del client.headers["Authorization"]
    assert client.get(path).status_code == 401


def extra_account(username, role):
    c = TestClient(app)
    with connect() as db:
        db.execute(
            """INSERT INTO accounts(username,game_name,pwd_hash,role)
               SELECT %s,%s,pwd_hash,%s FROM accounts WHERE username='testuser'""",
            (username, username, role),
        )
    token = c.post(A + "/login", json={**creds, "username": username}).json()["token"]
    c.headers["Authorization"] = "Bearer " + token
    return c


def test_role_boundaries(admin):
    root = extra_account("chief", "super_admin")
    other = extra_account("other", "member")
    devices = "/api/v1/devices"
    root_device = root.post(devices, json={"name": "root"}).json()
    device = other.post(devices, json={"name": "sync"}).json()
    events = A + "/account-events"
    assert other.get(events).status_code == 403
    assert other.get(I + "/events").status_code == 403
    path = create(admin)
    for suffix in ("/history", "/changes"):
        assert other.get(path + suffix).status_code == 403
    assert admin.delete(devices + "/" + root_device["id"]).status_code == 403
    assert [d["username"] for d in admin.get(devices + "?all=true").json()] == ["other"]
    assert [r["username"] for r in admin.get(I + "/export").json()["accounts"]] == ["other"]
    status = {"disabled": True, "current_password": creds["password"]}
    assert admin.put(A + "/accounts/chief/status", json=status).status_code == 403
    assert root.put(A + "/accounts/chief/status", json=status).status_code == 409
    change = {
        "role": "admin",
        "previous_role": "member",
        "current_password": creds["password"],
    }
    url = A + "/accounts/other"
    assert admin.put(url, json=change).status_code == 403
    assert root.put(url, json=change).status_code == 200
    assert other.get(A + "/me").status_code == 401
    assert other.get(W, headers={"Authorization": "Bearer " + device["token"]}).status_code == 401
    assert admin.put(url + "/status", json=status).status_code == 403
    assert admin.put(url, json={**change, "role": "member"}).status_code == 403
    back = {**change, "role": "member", "previous_role": "admin"}
    assert root.put(url, json=back).is_success
    assert admin.put(url + "/status", json=status).status_code == 204
    [latest] = admin.get(events + "?limit=1").json()
    assert latest["action"] == "disable"
    page = admin.get(events, params={"before_id": latest["id"]}).json()
    assert [e["action"] for e in page] == ["device:create"]
    assert {e["action"] for e in root.get(events).json()} >= {"access:admin", "access:member"}


def test_concurrent_super_admin_disable(member):
    with connect() as db:
        db.execute("UPDATE accounts SET role='super_admin'")
    other = extra_account("other", "super_admin")
    body = {"disabled": True, "current_password": creds["password"]}
    with ThreadPoolExecutor(2) as pool:
        jobs = [
            pool.submit(c.put, A + "/accounts/" + target + "/status", json=body)
            for c, target in [(member, "other"), (other, "testuser")]
        ]
    assert sorted(j.result().status_code for j in jobs) == [204, 401]
    with connect() as db:
        assert (
            db.execute(
                "SELECT count(*) AS n FROM accounts WHERE role='super_admin' AND disabled_at IS NULL"
            ).fetchone()["n"]
            == 1
        )


def test_supply_tiers_and_history(admin):
    for index, (tier, qty) in enumerate(
        [("前线", 100), ("中转", 80), ("后勤", 220), ("其他", 300)]
    ):
        body = {
            **data,
            "tier": tier,
            "region": f"region{index}",
            "sections": snapshot(qty=qty)["sections"],
        }
        created = admin.post(W, json=body)
        assert created.status_code == 201
    assert admin.get(I + "/summary").json()[0]["qty"] == 400
    assert sum(r["qty"] for r in admin.get(I + "/stock").json()) == 700
    loc = I + "/locations/" + created.json()["location_id"]
    update = {"region": "region3", "town": "t", "structure": "port", "tier": "中转", "version": 1}
    assert admin.put(loc, json=update).status_code == 200
    assert admin.get(I + "/summary").json()[0]["qty"] == 700
    assert admin.put(loc, json={**update, "tier": "其他", "version": 2}).status_code == 200
    points = admin.get(I + "/trends?item=sample").json()["points"]
    assert [q for _, q in points] == [100, 180, 400, 700, 400]


def test_upgrade_roles_and_repeat(client):
    from sqlalchemy.exc import DBAPIError

    cfg = Config("alembic.ini")
    command.downgrade(cfg, "017")
    with connect() as db:
        db.execute(
            """INSERT INTO accounts(username,game_name,pwd_hash,role,disabled_at)
               VALUES ('old','Old','hash1','admin',now()),('player','Player','hash2','member',NULL)"""
        )
    with pytest.raises(DBAPIError, match="No enabled legacy administrator"):
        command.upgrade(cfg, "head")
    with connect() as db:
        db.execute(
            """INSERT INTO accounts(username,game_name,pwd_hash,role)
               VALUES ('chief','Chief','hash3','admin')"""
        )
        db.execute(
            """INSERT INTO account_events(actor,target,action)
               SELECT id,id,'rename' FROM accounts WHERE username='player'"""
        )
    command.upgrade(cfg, "head")
    with connect() as db:
        db.execute(
            """INSERT INTO accounts(username,game_name,pwd_hash,role)
               VALUES ('new','New','hash4','admin')"""
        )
    command.upgrade(cfg, "head")
    with connect() as db:
        rows = db.execute(
            "SELECT username,pwd_hash,role,disabled_at IS NOT NULL AS off FROM accounts"
        ).fetchall()
        assert {r["username"]: (r["pwd_hash"], r["role"], r["off"]) for r in rows} == {
            "old": ("hash1", "super_admin", True),
            "chief": ("hash3", "super_admin", False),
            # 未关联成员的普通成员在 021 改为访客。
            "player": ("hash2", "guest", False),
            "new": ("hash4", "admin", False),
        }
        assert (
            db.execute("SELECT target_role FROM account_events").fetchone()["target_role"] is None
        )


def test_bot_logistics(admin):
    B = "/api/v1/bot"
    rows = {
        "后勤": [("Basic Materials (Crate)", 50), ("Basic Materials", 999),
                 ("R-1 Hauler (Crate)", 1), ("R-1 Hauler", 2)],
        "中转": [("Basic Materials (Crate)", 30)],
        "前线": [("Basic Materials (Crate)", 10)],
        "其他": [("Basic Materials (Crate)", 500)],
    }  # fmt: skip
    for n, (tier, stock) in enumerate(rows.items()):
        body = {**data, "town": f"t{n}", "tier": tier, "sections": [
            {"label": "inventory", "rows": [{"name": a, "qty": q} for a, q in stock]}]}  # fmt: skip
        assert seed_warehouse(admin, body).status_code == 201
    base = admin.get(I + "/demand").json()[0]
    items = [{"item": "Cloth", "need": 200, "front": 100, "prio": 1},
             {"item": "TruckC", "need": 10}]  # fmt: skip
    body = {"name": "基础", "items": items, "enabled": True, "version": 1}
    assert admin.put(I + "/demand/" + base["id"], json=body).status_code == 200
    # 基础模板的优先级来自全站物资优先级，模板内的 prio 不生效。
    assert admin.put(I + "/priorities/Basic Materials", json={"level": 1}).status_code == 200
    assert admin.put(I + "/priorities/R-1 Hauler", json={"level": 2}).status_code == 200

    summary = admin.get(B + "/logistics").json()
    assert summary["templates"] == ["基础"]
    assert [(x["item"], x["have"], x["short"], x["unit"], x["prio"]) for x in summary["make"]] == [
        ("Cloth", 90, 110, "箱", 1),
        ("TruckC", 5, 5, "件", 2),
    ]
    assert summary["make"][1]["name"] == "R-1 Hauler 运输卡车"
    assert summary["make"][1]["icon"].startswith("/game/icons/")
    [cloth] = summary["ship"]
    assert (cloth["ship"], cloth["from_transit"], cloth["from_rear"], cloth["missing"]) == (
        80, 30, 50, 10)  # fmt: skip

    session = admin.headers["Authorization"]
    created = admin.post(B + "/tokens", json={"name": " QQ 群 "})
    assert created.status_code == 201 and created.headers["Cache-Control"] == "no-store"
    token = created.json()
    assert token["token"].startswith("fhb_") and token["name"] == "QQ 群"
    assert [t["id"] for t in admin.get(B + "/tokens").json()] == [token["id"]]
    admin.headers["Authorization"] = "Bearer " + token["token"]
    assert admin.get(B + "/logistics").json()["digest"] == summary["digest"]
    for method, url in [
        ("get", W),
        ("get", A + "/me"),
        ("get", B + "/tokens"),
        ("post", B + "/tokens"),
    ]:
        assert getattr(admin, method)(url).status_code == 401, url
    admin.headers["Authorization"] = session
    with connect() as db:
        db.execute("UPDATE accounts SET role='member'")
    assert admin.get(B + "/tokens").status_code == 403
    assert admin.get(B + "/logistics").status_code == 200
    with connect() as db:
        db.execute("UPDATE accounts SET role='admin'")
    assert admin.delete(B + "/tokens/" + token["id"]).status_code == 204
    assert admin.delete(B + "/tokens/" + token["id"]).status_code == 404
    admin.headers["Authorization"] = "Bearer " + token["token"]
    assert admin.get(B + "/logistics").json()["detail"] == "bot_token_invalid"


def test_guest_review_and_profile(admin):
    """新注册是访客，看不到站内数据；改为成员时自动分配编号，编号随账号保留；本人可改 QQ。"""
    guest = {"username": "visitor", "password": creds["password"]}
    bad = admin.post(A + "/register", json={**guest, "game_name": "Visitor", "qq": "0123"})
    assert bad.status_code == 422
    made = admin.post(A + "/register", json={**guest, "game_name": "Visitor", "qq": "123456789"})
    assert made.json()["role"] == "guest" and made.json()["qq"] == "123456789"
    g = TestClient(app)
    g.headers["Authorization"] = "Bearer " + g.post(A + "/login", json=guest).json()["token"]
    assert g.get(A + "/me").json()["member_id"] is None
    for method, url in [("get", W), ("post", "/api/v1/presence"), ("post", "/api/v1/devices"),
                        ("get", "/api/v1/tasks"), ("get", "/api/v1/bot/logistics")]:  # fmt: skip
        r = g.post(url, json={"name": "x"}) if method == "post" else g.get(url)
        assert r.status_code == 403 and r.json()["detail"] == "guest_pending", url
    assert g.patch(A + "/me", json={"qq": None}).json()["qq"] is None

    with connect() as db:
        db.execute("INSERT INTO members(id,name) VALUES('CIA-009','A'),('CIA-037','B')")
    directory = admin.get(A + "/accounts").json()
    assert list(directory) == ["accounts"]
    rows = directory["accounts"]
    assert rows[0]["username"] == "visitor" and rows[0]["role"] == "guest"
    change = {"role": "member", "previous_role": "guest", "current_password": creds["password"]}
    url = A + "/accounts/visitor"
    promoted = admin.put(url, json=change).json()
    assert (promoted["member_id"], promoted["game_name"]) == ("CIA-038", "Visitor")
    assert "member_name" not in promoted
    # 访客转成员保留登录，等待页可以直接进入。
    assert g.get(W).status_code == 200
    me = g.patch(A + "/me", json={"game_name": "新名字", "qq": "10001"}).json()
    assert (me["game_name"], me["qq"], me["member_id"]) == ("新名字", "10001", "CIA-038")
    same = {**change, "previous_role": "member"}
    assert admin.put(url, json=same).json()["member_id"] == "CIA-038"

    edit = {"qq": "20002"}
    assert admin.put(url + "/profile", json=edit).status_code == 403
    with connect() as db:
        db.execute("UPDATE accounts SET role='super_admin' WHERE username='testuser'")
    assert admin.put(url + "/profile", json=edit).json()["qq"] == "20002"
    assert admin.put(A + "/accounts/nobody/profile", json=edit).status_code == 404

    # 改回访客不收回编号，再次审核沿用原编号。
    demote = {**change, "role": "guest", "previous_role": "member"}
    assert admin.put(url, json=demote).json()["member_id"] == "CIA-038"
    assert g.get(A + "/me").status_code == 401
    assert admin.put(url, json=change).json()["member_id"] == "CIA-038"
    actions = [e["action"] for e in admin.get(A + "/account-events").json()]
    assert actions[:5] == ["access:member", "access:guest", "profile", "profile", "access:member"]


def test_qq_masked_and_delete_disabled(admin):
    """他人的 QQ 只有超级管理员能看全；已停用的账号才能删除，删除后从账号管理中消失。"""
    guest = {"username": "visitor", "password": creds["password"]}
    admin.post(A + "/register", json={**guest, "game_name": "Visitor", "qq": "2315969251"})
    g = TestClient(app)
    g.headers["Authorization"] = "Bearer " + g.post(A + "/login", json=guest).json()["token"]
    assert g.get(A + "/me").json()["qq"] == "2315969251"
    row = lambda: next(
        (a for a in admin.get(A + "/accounts").json()["accounts"] if a["username"] == "visitor"),
        None,
    )
    assert row()["qq"] == "23******51"
    change = {"role": "member", "previous_role": "guest", "current_password": creds["password"]}
    assert admin.put(A + "/accounts/visitor", json=change).json()["qq"] == "23******51"
    exported = admin.get(I + "/export").json()["accounts"]
    assert {a["username"]: a["qq"] for a in exported}["visitor"] == "23******51"
    with connect() as db:
        db.execute("UPDATE accounts SET role='super_admin' WHERE username='testuser'")
    assert row()["qq"] == "2315969251"

    url = A + "/accounts/visitor"
    password = {"current_password": creds["password"]}
    assert admin.request("DELETE", url, json=password).json()["detail"] == "account_active"
    me = admin.get(A + "/me").json()["username"]
    assert admin.request("DELETE", A + "/accounts/" + me, json=password).status_code == 409
    status = {"disabled": True, **password}
    assert admin.put(url + "/status", json=status).status_code == 204
    wrong = {"current_password": "wrong-password"}
    assert admin.request("DELETE", url, json=wrong).status_code == 403
    assert admin.request("DELETE", url, json=password).status_code == 204
    assert row() is None
    assert admin.request("DELETE", url, json=password).status_code == 404
    assert admin.put(url + "/status", json={**status, "disabled": False}).status_code == 404
    assert g.post(A + "/login", json=guest).status_code == 401
    assert "visitor" not in {a["username"] for a in admin.get(I + "/export").json()["accounts"]}
    # 删除后释放用户名：可重新注册为新的访客，旧账号的编号不随之转移。
    again = {"username": "Visitor", "password": "another-password", "game_name": "Visitor2"}
    reborn = admin.post(A + "/register", json=again)
    assert reborn.status_code == 201 and reborn.json()["role"] == "guest"
    assert reborn.json()["member_id"] is None
    assert admin.post(A + "/register", json=again).json()["detail"] == "username_taken"
    assert g.post(A + "/login", json=guest).status_code == 401
    fresh = {"username": "visitor", "password": "another-password"}
    assert g.post(A + "/login", json=fresh).json()["profile"]["game_name"] == "Visitor2"
    assert row()["game_name"] == "Visitor2"
    assert admin.get(A + "/account-events").json()[0]["action"] == "delete"


def test_storage_depot_merge(admin):
    """「仓库」误名造成的重复地点合并到原仓库，较新的库存按粘贴规则写入。"""
    cfg = Config("alembic.ini")
    make = lambda name, qty, day, structure="tmp": admin.post(
        W,
        json=data
        | {"structure": structure, "name": name, "tier": "中转"}
        | {k: v for k, v in snapshot(day=day, qty=qty).items() if k != "version"},
    ).json()
    old, stale, lone = make("Depot", 5, 2), make("Stale", 3, 9), make("Lone", 1, 2, "solo")
    assert admin.put(W + "/" + old["id"] + "/snapshot", json=snapshot(1, 3, 6)).status_code == 200
    dup, behind = make("depot", 8, 4, "储备站"), make("Stale", 99, 5, "储备站")
    extra = make("Extra", 7, 4, "储备站")
    command.downgrade(cfg, "026")
    with connect() as db:
        db.execute("UPDATE locations SET structure='仓库' WHERE structure='tmp'")
        db.execute("UPDATE locations SET structure='仓库',town='other' WHERE structure='solo'")
    command.upgrade(cfg, "head")

    left = {w["id"]: w for w in admin.get(W).json()}
    assert set(left) == {old["id"], stale["id"], lone["id"], extra["id"]}
    assert {w["structure"] for w in left.values()} == {"储备站"}
    assert {left[i]["location_id"] for i in (old["id"], stale["id"], extra["id"])} == {
        old["location_id"]
    }
    assert len(admin.get(I + "/locations").json()) == 2
    qty = lambda i: admin.get(W + "/" + i).json()["sections"][0]["rows"][0]["qty"]
    assert [qty(i) for i in (old["id"], stale["id"], extra["id"])] == [8, 3, 7]
    assert datetime.fromisoformat(left[old["id"]]["observed_at"]) == datetime(
        2026, 1, 4, tzinfo=UTC
    )
    [last, *_] = admin.get(W + "/" + old["id"] + "/history").json()
    assert (last["version"], last["action"]) == (left[old["id"]]["version"], "snapshot")
    assert admin.get(I + "/trends?item=sample").json()["points"][-1][1] == 8 + 3 + 7 + 1
    assert admin.get(W + "/" + dup["id"]).status_code == 404
    assert admin.get(W + "/" + behind["id"]).status_code == 404
    # 新旧两种写法都命中合并后的仓库。
    for kind in ("储备站", "仓库"):
        body = f"r - t - {kind} - Depot - Reserve - X: 0.3 Y: 0.4\nsample,1"
        [item] = admin.post(I + "/parse/batch", json={"text": body}).json()
        assert item["warehouse_id"] == old["id"] and not item["error"]
