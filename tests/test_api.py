import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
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


@pytest.fixture
def member(client):
    assert client.post(A + "/register", json={**creds, "game_name": "Tester"}).status_code == 201
    login = client.post(A + "/login", json=creds).json()
    client.headers["Authorization"] = "Bearer " + login["token"]
    return client


@pytest.fixture
def admin(member):
    with connect() as db:
        db.execute("UPDATE accounts SET role='admin' WHERE username='testuser'")
    return member


def create(c):
    r = c.post(W, json=data)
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
    assert client.post(A + "/login", json=creds).json()["profile"]["role"] == "admin"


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
    assert member.post(W, json={**data, "region": "other"}).status_code == 201
    assert member.get(I + "/summary").json() == [{"name": "sample", "label": "inventory", "qty": 8}]


def test_states(admin):
    path = create(admin)
    for v, action in enumerate(
        ["pause", "resync", "archive", "restore", "resume", "delete", "restore"], 1
    ):
        if action == "resync":
            r = admin.post(path + "/resync", json=snapshot(v))
        else:
            r = admin.post(path + "/actions", json={"version": v, "action": action})
        assert r.status_code == 200, r.text
        assert r.json()["version"] == v + 1
        if action in ("archive", "delete"):
            assert admin.get(I + "/summary").json() == []
            assert admin.post(W, json=data).status_code == 409
        if action != "resume":
            assert admin.put(path + "/snapshot", json=snapshot(v + 1, 3)).status_code == 409
    assert len(admin.get(path + "/history").json()) == 8
    assert admin.get(path).json()["status"] == "paused"


def test_stale_and_empty(member):
    path = create(member) + "/snapshot"
    assert member.put(path, json=snapshot()).status_code == 200
    assert member.put(path, json=snapshot()).json()["version"] == 2
    assert member.put(path, json=snapshot(2, 1)).status_code == 409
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
    result = member.post(W, json={**data, "sections": sections}).json()
    paste = {"warehouse_id": result["id"], "version": 1, "text": "B,2\n\nC,3"}
    assert member.post(I + "/parse", json=paste).json()["detail"] == "ambiguous_rows"
    paste["text"] = "B,2\nC,3"
    preview = member.post(I + "/parse", json=paste).json()
    assert (preview["added"], preview["changed"], preview["retained"]) == (0, 2, 1)


def test_access_and_password(admin):
    first = admin.get(A + "/me").json()
    assert (
        admin.post(
            A + "/register", json={**creds, "username": "second", "game_name": "Two"}
        ).status_code
        == 201
    )
    with connect() as db:
        db.execute("INSERT INTO members(id,name) VALUES('m','Two')")
    updates = {
        "role": "admin",
        "member_id": "m",
        "current_password": creds["password"],
        "previous_role": "member",
        "previous_member_id": None,
    }
    assert len(admin.get(A + "/accounts").json()["accounts"]) == 2
    assert admin.put(A + "/accounts/second", json=updates).json()["member_id"] == "m"
    assert admin.put(A + "/accounts/second", json=updates).status_code == 409
    own = {**updates, "role": "member", "previous_role": "admin", "member_id": None}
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
        json.dumps([{"data": {"members": [], "locations": []}}])
    )
    assert not migrate(tmp_path)["committed"]
    assert migrate(tmp_path, True)["unlinked"] == 1
    assert migrate(tmp_path, True)["already_imported"]
    login = client.post(A + "/login", json=creds).json()
    assert login["profile"]["role"] == "admin"
    client.headers["Authorization"] = "Bearer " + login["token"]
    assert client.get(I + "/archive").json() == {"series": {}, "logs": []}
