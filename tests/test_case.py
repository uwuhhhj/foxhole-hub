"""CASE 登录与同步。用本机 HTTP 服务模拟 CASE，不访问真实站点。"""

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Empty, SimpleQueue
from threading import Thread
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from hub import auth, case
from hub.db import connect
from test_api import A, admin, client, creds, member  # noqa: F401 - 复用夹具

C = "/api/v1/case"
KEY = "casepk_mock-only"
CODES = {"used1234": 409, "expired1": 410, "missing1": 404}


@pytest.fixture(autouse=True)
def no_timer(monkeypatch):
    """不启动真正的后台线程，定时测试直接调用 loop。"""
    monkeypatch.setattr(case, "start", lambda: None)


@pytest.fixture
def remote(monkeypatch):
    """CASE 替身：members 是远端名单，calls 记录写入，gets 在每次读取名单时触发。"""
    s = SimpleNamespace(group="Demo", members=[], calls=[], agents=set())
    s.on_get = lambda n: None
    s.waiting = {
        "ok": True,
        "asked_seconds_ago": 42,
        "expires_in": 558,
        "browser": "Edge",
        "system": "Windows",
        "country": None,
    }
    s.gets, s.status, s.drop, s.redirect = 0, 200, False, None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            if s.redirect:
                self.send_header("Location", s.redirect)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def handle_one(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            body = json.loads(body) if body else None
            s.agents.add(self.headers["User-Agent"])
            if self.headers["Authorization"] != "Bearer " + KEY:
                return self.reply(401, {"error": "bad_key"})
            if s.status != 200:
                return self.reply(s.status, {})
            if self.command == "GET":
                s.gets += 1
                s.on_get(s.gets)
                return self.reply(200, {"group": s.group, "members": s.members})
            s.calls.append((self.command, self.path, body))
            if self.command == "PUT":
                if not s.drop:
                    s.members = [{**m, "moderator": False} for m in body["members"]]
                return self.reply(200, {"ok": True})
            if self.command == "DELETE":
                uid = self.path.rsplit("/", 1)[1]
                s.members = [m for m in s.members if m["user_id"] != uid]
                return self.reply(200, {"ok": True, "removed": True})
            code = CODES.get(body["code"], 200)
            if code != 200:
                return self.reply(code, {})
            if self.path.endswith("/check"):
                return self.reply(200, s.waiting)
            self.reply(200, {"ok": True, "user_id": body["user_id"]})

        do_GET = do_PUT = do_POST = do_DELETE = handle_one

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    s.url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(case, "HOSTS", {"staging": s.url, "production": "http://127.0.0.1:9"})
    monkeypatch.setattr(case, "last", None)
    monkeypatch.setattr(case, "wrong", {})
    changes = SimpleQueue()
    for module in (auth, case):
        monkeypatch.setattr(module, "roster_changes", changes)
    monkeypatch.setenv("CASE_GROUP", "Demo")
    monkeypatch.setenv("CASE_TEST_KEY", KEY)
    monkeypatch.setenv("CASE_WRITE", "true")
    monkeypatch.delenv("CASE_ENVIRONMENT", raising=False)
    monkeypatch.delenv("CASE_LIVE_KEY", raising=False)
    yield s
    server.shutdown()
    server.server_close()


def person(name="Tester", uid=None, moderator=False):
    return {"user_id": uid or str(uuid4().int), "name": name, "moderator": moderator}


def add_accounts(n, role="member", extra=""):
    with connect() as db:
        for i in range(n):
            db.execute(
                "INSERT INTO accounts(username,pwd_hash,game_name,role) VALUES(%s,'x',%s,%s)",
                (f"u{extra}{i}", f"Player{extra}{i}", role),
            )


def mirrored():
    return [person(name, uid) for uid, name in case.roster().items()]


def detail(r):
    return r.status_code, r.json()["detail"]


def last(c):
    return c.get(C + "/status").json()["last"]


def test_defaults_are_read_only(admin, remote, monkeypatch):  # noqa: F811
    for name in ("CASE_GROUP", "CASE_TEST_KEY", "CASE_WRITE"):
        monkeypatch.delenv(name)
    s = admin.get(C + "/status").json()
    assert (s["environment"], s["write"]) == ("staging", False)
    assert s["missing"] == ["CASE_GROUP", "CASE_TEST_KEY"]
    assert admin.get(C).json()["login"] is False
    assert detail(admin.get(C + "/preview")) == (409, "case_unconfigured")

    monkeypatch.setenv("CASE_GROUP", "Demo")
    monkeypatch.setenv("CASE_TEST_KEY", KEY)
    remote.members = mirrored()
    assert admin.get(C + "/preview").json()["unchanged"] == 1
    for r in (
        admin.post(C + "/sync"),
        admin.post(C + "/init", json={"expected": 1}),
        admin.post(C + "/login/check", json={"code": "good1234"}),
        admin.post(C + "/login", json={"code": "good1234"}),
    ):
        assert detail(r) == (409, "case_read_only")
    assert remote.calls == []
    with pytest.raises(case.Stop):
        case.call(case.Config(), "PUT", "/members", {})
    # 正式环境只认正式密钥。
    monkeypatch.setenv("CASE_ENVIRONMENT", "production")
    assert admin.get(C + "/status").json()["missing"] == ["CASE_LIVE_KEY"]


def test_login(member, remote, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    assert detail(member.post(C + "/login", json={"code": "good1234"})) == (409, "case_not_ready")
    remote.members = mirrored()
    uid = remote.members[0]["user_id"]
    with connect() as db:
        account = db.execute("SELECT id FROM accounts").fetchone()["id"]
    assert UUID(int=int(uid)) == account
    # 请求里夹带别人的身份会被忽略。
    r = member.post(C + "/login", json={"code": "good-1234", "user_id": "5", "name": "Other"})
    assert r.status_code == 204
    sent = {"code": "good-1234", "user_id": uid, "name": "Tester"}
    assert remote.calls == [("POST", "/api/partner/v1/logins/confirm", sent)]
    for code, error in (
        ("used1234", "case_code_used"),
        ("expired1", "case_code_expired"),
        ("missing1", "case_unknown_code"),
        ("short", "case_unknown_code"),
        ("bad!code", "case_unknown_code"),
    ):
        assert detail(member.post(C + "/login", json={"code": code})) == (409, error)
    assert len(remote.calls) == 4
    assert not any("Python-urllib" in a for a in remote.agents)
    for secret in ("good-1234", "used1234", KEY):
        assert secret not in caplog.text


def test_check_shows_the_waiting_browser(member, remote):  # noqa: F811
    remote.members = mirrored()
    r = member.post(C + "/login/check", json={"code": "good-1234"})
    assert r.json() == {
        "name": "Tester",
        "asked_seconds_ago": 42,
        "browser": "Edge",
        "system": "Windows",
        "country": None,
    }
    # 只查看，不带身份，也不确认。
    assert remote.calls == [("POST", "/api/partner/v1/logins/check", {"code": "good-1234"})]
    assert detail(member.post(C + "/login/check", json={"code": "expired1"})) == (
        409,
        "case_code_expired",
    )
    remote.waiting = {"ok": True}
    assert detail(member.post(C + "/login/check", json={"code": "good1234"})) == (502, "case_error")


def test_wrong_codes_are_limited(member, remote, monkeypatch):  # noqa: F811
    remote.members = mirrored()
    now = [1000.0]
    monkeypatch.setattr(case, "monotonic", lambda: now[0])
    # 过期或已使用的验证码不算填错；查看和确认合计 10 次。
    member.post(C + "/login/check", json={"code": "expired1"})
    for i in range(10):
        path = "/login" if i % 2 else "/login/check"
        assert detail(member.post(C + path, json={"code": "missing1"}))[0] == 409
    sent = len(remote.calls)
    for path in ("/login", "/login/check"):
        r = member.post(C + path, json={"code": "good1234"})
        assert detail(r) == (429, "case_too_many_codes") and r.headers["Retry-After"] == "601"
    assert len(remote.calls) == sent
    now[0] += 600
    assert member.post(C + "/login", json={"code": "good1234"}).status_code == 204


def test_login_needs_eligibility(member, remote):  # noqa: F811
    remote.members = mirrored()
    for change in ("role='guest'", "role='member',disabled_at=now()"):
        with connect() as db:
            db.execute("UPDATE accounts SET " + change)
        for path in ("/login", "/login/check"):
            assert member.post(C + path, json={"code": "good1234"}).status_code in (401, 403)
    assert remote.calls == []


def test_admin_only(member, remote):  # noqa: F811
    for r in (
        member.get(C + "/status"),
        member.get(C + "/preview"),
        member.post(C + "/sync"),
        member.post(C + "/init", json={"expected": 1}),
    ):
        assert detail(r) == (403, "admin_required")


def test_init_only_for_empty_group_and_exact_count(admin, remote):  # noqa: F811
    add_accounts(24)
    add_accounts(2, "guest", "g")
    assert admin.get(C + "/preview").json()["eligible"] == 25
    assert detail(admin.post(C + "/sync")) == (409, "case_guard")
    assert "合作组为空" in last(admin)["reasons"][0]
    assert detail(admin.post(C + "/init", json={"expected": 24})) == (409, "case_guard")
    assert remote.calls == []
    r = admin.post(C + "/init", json={"expected": 25}).json()
    assert r["code"] is None and len(remote.members) == 25
    assert detail(admin.post(C + "/init", json={"expected": 25})) == (409, "case_guard")
    assert len(remote.calls) == 1


def test_sync_updates_differences(admin, remote):  # noqa: F811
    add_accounts(20)
    remote.members = mirrored()
    # 没有差异也完整上传。
    case.run("auto")
    assert [c[0] for c in remote.calls] == ["PUT"]
    with connect() as db:
        db.execute("UPDATE accounts SET role='guest' WHERE username='u0'")
        db.execute("UPDATE accounts SET game_name='New Name' WHERE username='u1'")
    add_accounts(1, extra="n")
    r = admin.post(C + "/sync").json()
    assert (r["report"]["add"], r["report"]["remove"]) == (["Playern0"], ["Player0"])
    assert r["report"]["update"] == ["Player1 → New Name"]
    assert {(m["user_id"], m["name"]) for m in remote.members} == set(case.roster().items())


@pytest.mark.parametrize(
    "extra,setup,reason",
    [
        (39, lambda m: m[:21], None),  # 新增 19 人放行
        (39, lambda m: m[:20], "新增达到 20 人"),
        (9, lambda m: m[:4], "新增人数超过"),
        (99, lambda m: m + [person(f"x{i}") for i in range(4)], None),  # 移除 4 人且不足 10%
        (99, lambda m: m + [person(f"x{i}") for i in range(5)], "移除达到 5 人"),
        (8, lambda m: m + [person("x")], "10%"),  # 10 人中移除 1 人正好 10%
        (9, lambda m: m + [person("x")], None),
        (3, lambda m: [{**m[0], "moderator": True}, *m[1:]], "管理员"),
        (3, lambda m: [], "合作组为空"),
    ],
)
def test_guards(admin, remote, extra, setup, reason):  # noqa: F811
    add_accounts(extra)
    remote.members = setup(mirrored())
    r = admin.post(C + "/sync")
    if reason is None:
        assert r.status_code == 200 and len(remote.calls) == 1
        return
    assert detail(r) == (409, "case_guard")
    found = last(admin)
    assert any(reason in x for x in found["reasons"]) and found["report"]["eligible"] == extra + 1
    assert remote.calls == []


def test_empty_local_roster(client, remote):  # noqa: F811
    remote.members = [person()]
    with pytest.raises(case.Stop) as e:
        case.run("auto")
    assert e.value.code == "case_guard" and any("授权人数为空" in x for x in e.value.reasons)
    assert remote.calls == []


def test_untrusted_remote_roster(admin, remote):  # noqa: F811
    good = mirrored()
    for members in (
        [good[0], good[0]],
        [{**good[0], "moderator": None}],
        [{**good[0], "name": " "}],
        [{**good[0], "user_id": 5}],
        ["x"],
    ):
        remote.members = members
        assert detail(admin.post(C + "/sync")) == (409, "case_bad_roster")
    remote.members, remote.group = good, "Other"
    assert detail(admin.post(C + "/sync")) == (502, "case_group_mismatch")
    remote.group = "Demo"
    for status, code in ((401, "bad_key"), (403, "group_not_approved"), (500, "error")):
        remote.status = status
        assert detail(admin.post(C + "/sync")) == (502, "case_" + code)
    # 不跟随跳转，密钥不会被带到别处。
    remote.status, remote.redirect, before = 302, remote.url + "/elsewhere", remote.gets
    assert detail(admin.post(C + "/sync")) == (502, "case_error")
    assert remote.gets == before and remote.calls == []


def test_changes_during_scan(admin, remote):  # noqa: F811
    remote.members = mirrored()

    def remote_changes(n):
        if n == 2:
            remote.members = [*remote.members, person("x")]

    remote.on_get = remote_changes
    assert detail(admin.post(C + "/sync")) == (409, "case_changed")
    remote.members, remote.gets = mirrored(), 0
    remote.on_get = lambda n: add_accounts(1) if n == 2 else None
    assert detail(admin.post(C + "/sync")) == (409, "case_changed")
    assert remote.calls == []


def test_upload_that_did_not_stick(admin, remote):  # noqa: F811
    add_accounts(20)
    remote.members, remote.drop = mirrored()[1:], True
    assert detail(admin.post(C + "/sync")) == (409, "case_mismatch")
    assert last(admin)["code"] == "case_mismatch"


def test_only_one_sync_at_a_time(admin, remote):  # noqa: F811
    add_accounts(20)
    remote.members = mirrored()[1:]
    seen = []

    def second(n):
        if n == 1:
            try:
                case.run("auto")
            except case.Stop as e:
                seen.append(e.code)

    remote.on_get = second
    assert admin.post(C + "/sync").json()["code"] is None
    assert seen == ["case_busy"] and len(remote.calls) == 1
    assert not case.running.locked()


class Changes:
    """代替 roster_changes：每轮给出一批账号，空批表示等到定时，用完后让循环退出。"""

    def __init__(self, *rounds):
        self.rounds, self.waits, self.now = list(rounds), [], []

    def put(self, item):
        pass

    def get(self, timeout):
        self.waits.append(timeout)
        if not self.rounds:
            return None
        self.now = list(self.rounds.pop(0))
        return self.get_nowait()

    def get_nowait(self):
        if not self.now:
            raise Empty
        return self.now.pop(0)


def test_timer_runs_when_enabled(admin, remote, monkeypatch):  # noqa: F811
    rounds = []
    monkeypatch.setattr(case, "run", rounds.append)
    changes = Changes([], [])
    monkeypatch.setattr(case, "roster_changes", changes)
    case.loop()
    assert rounds == ["auto", "auto"] and all(0 < w <= 900 for w in changes.waits)
    monkeypatch.setenv("CASE_WRITE", "false")
    monkeypatch.setattr(case, "roster_changes", Changes([], [uuid4()]))
    case.loop()
    assert len(rounds) == 2 and remote.calls == []


def test_losing_access_removes_at_once(admin, remote, monkeypatch):  # noqa: F811
    """人数少时整批移除会被 10% 规则拦下，单独停用一人仍要立即移除。"""
    add_accounts(3)
    remote.members = mirrored()
    with connect() as db:
        ids = {r["username"]: r["id"] for r in db.execute("SELECT id,username FROM accounts")}
        db.execute("UPDATE accounts SET role='guest' WHERE username='u0'")
    gone = case.case_id(ids["u0"])
    # 仍有资格的人不会被移除。
    monkeypatch.setattr(case, "roster_changes", Changes([ids["u0"], ids["u1"]]))
    case.loop()
    assert [c[0] for c in remote.calls] == ["DELETE", "PUT"]
    assert remote.calls[0][1].endswith("/members/" + gone)
    assert {m["user_id"] for m in remote.members} == set(case.roster())
    assert last(admin)["code"] is None


def test_failed_removal_is_retried(admin, remote, monkeypatch):  # noqa: F811
    add_accounts(3)
    remote.members = mirrored()
    with connect() as db:
        gone = db.execute(
            "UPDATE accounts SET disabled_at=now() WHERE username='u0' RETURNING id"
        ).fetchone()["id"]
    changes = Changes([gone], [])
    monkeypatch.setattr(case, "roster_changes", changes)
    remote.status, get = 500, changes.get

    def recover(timeout):
        if len(changes.waits) == 1:
            remote.status = 200
        return get(timeout)

    changes.get = recover
    case.loop()
    assert changes.waits[1] <= 60
    assert case.case_id(gone) not in {m["user_id"] for m in remote.members}


def test_account_changes_are_queued(admin, remote):  # noqa: F811
    add_accounts(1)
    with connect() as db:
        ids = {r["username"]: r["id"] for r in db.execute("SELECT id,username FROM accounts")}
    password = creds["password"]
    url = A + "/accounts/u0"

    def queued():
        found = []
        while not case.roster_changes.empty():
            found.append(case.roster_changes.get())
        return found

    def role(new, old):
        body = {"current_password": password, "role": new, "previous_role": old}
        assert admin.put(url, json=body).status_code == 200

    def disabled(value):
        body = {"current_password": password, "disabled": value}
        assert admin.put(url + "/status", json=body).status_code == 204

    for step in (
        lambda: role("guest", "member"),
        lambda: role("member", "guest"),
        lambda: disabled(True),
        lambda: disabled(False),
    ):
        step()
        assert queued() == [ids["u0"]]
    role("member", "member")
    assert queued() == []
    assert admin.patch(A + "/me", json={"game_name": "Renamed"}).status_code == 200
    assert len(queued()) == 1
    assert admin.patch(A + "/me", json={"qq": None}).status_code == 200
    assert queued() == []


def test_game_names_are_unique(admin):  # noqa: F811
    def register(username, name):
        body = {"username": username, "password": "another-pass1", "game_name": name}
        return admin.post(A + "/register", json=body)

    # 忽略大小写和首尾空格；用户名重复仍单独提示。
    assert detail(register("second", " tESTER ")) == (409, "game_name_taken")
    assert detail(register(creds["username"], "Fresh")) == (409, "username_taken")
    assert register("second", "Second").status_code == 201
    assert detail(admin.patch(A + "/me", json={"game_name": "second"})) == (409, "game_name_taken")
    assert admin.get(A + "/me").json()["game_name"] == "Tester"
    # 改自己名字的大小写不算重名，删除账号后名字释放。
    assert admin.patch(A + "/me", json={"game_name": "TESTER"}).status_code == 200
    with connect() as db:
        db.execute("UPDATE accounts SET disabled_at=now(),deleted_at=now() WHERE username='second'")
    assert register("third", "Second").status_code == 201
