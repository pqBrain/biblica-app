# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Tests of the roles of P8.16 (tools/webapp/access.py, decision 0113).

- the Access JWT check (a generated test RSA key and a fake certs endpoint: no network),
- the switch (`access.enforce` in web.json: off by default, only the JSON value true turns it on),
- the role mapping (admin.json emails, users.json admins, everybody else a reader),
- the 403 matrix: every protected route against reader, admin, no JWT, a bad JWT and localhost,
  with the switch on, and the unchanged answers with it off,
- /api/me, the Users API with its change history, the access log (no query string, size cap).

No tunnel is started: requests carry the Host and CF-Connecting-IP headers cloudflared would send.

Run: uv run --with pytest pytest tools/webapp/test_access.py
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import access as AC  # noqa: E402
import admin as A  # noqa: E402
import applog  # noqa: E402
import server as W  # noqa: E402

KEYS = json.loads((HERE / "testdata" / "jwt_test_keys.json").read_text())["keys"]
TEAM, AUD = "biblica-test", "aud-tag-123"
PUB = "biblica.example.org"
ADMIN_MAIL, READER_MAIL = "owner@example.org", "colleague@example.org"


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def i2b(i: int) -> bytes:
    return i.to_bytes((i.bit_length() + 7) // 8, "big")


def sign(claims: dict, key: str = "good", kid: str = "k1") -> str:
    k = KEYS[key]
    h = b64(json.dumps({"alg": "RS256", "kid": kid, "typ": "JWT"}).encode())
    p = b64(json.dumps(claims).encode())
    n = k["n"]
    size = (n.bit_length() + 7) // 8
    t = A.SHA256_PREFIX + hashlib.sha256(f"{h}.{p}".encode()).digest()
    em = b"\x00\x01" + b"\xff" * (size - len(t) - 3) + b"\x00" + t
    return f"{h}.{p}.{b64(pow(int.from_bytes(em, 'big'), k['d'], n).to_bytes(size, 'big'))}"


def certs(team):
    """The fake https://<team>.cloudflareaccess.com/cdn-cgi/access/certs"""
    assert team == TEAM
    k = KEYS["good"]
    return {"keys": [{"kid": "k1", "kty": "RSA", "alg": "RS256", "n": b64(i2b(k["n"])), "e": b64(i2b(k["e"]))}]}


def claims(email=ADMIN_MAIL, **over):
    c = {"aud": [AUD], "email": email, "exp": time.time() + 600, "iat": time.time(),
         "iss": f"https://{TEAM}.cloudflareaccess.com", "sub": "x"}
    c.update(over)
    return c


def jwt_for(email):
    return {"Cf-Access-Jwt-Assertion": sign(claims(email))}


# ---------------------------------------------------------------- the JWT check

@pytest.mark.parametrize("over,why", [                              # times are offsets from the moment of the test
    ({}, ""),
    ({"aud": ["other"]}, "wrong audience"),
    ({"exp": -3600}, "expired"),
    ({"exp": -10}, ""),                                           # within the 30 s of clock skew
    ({"nbf": 3600}, "not yet valid"),
    ({"nbf": 10}, ""),
    ({"iss": "https://evil.cloudflareaccess.com"}, "wrong issuer"),
])
def test_verify_token_claims(over, why):
    over = {k: time.time() + v if k in ("exp", "nbf") else v for k, v in over.items()}
    got, reason = A.verify_token(sign(claims(**over)), TEAM, AUD, A.Jwks(certs))
    assert reason == why and (got is not None) == (why == "")


def test_verify_token_key_and_shape():
    j = A.Jwks(certs)
    assert A.verify_token(sign(claims(), key="other"), TEAM, AUD, j)[1] == "bad signature"
    assert A.verify_token(sign(claims(), kid="zz"), TEAM, AUD, j)[1] == "unknown key"
    assert A.verify_token("a.b", TEAM, AUD, j)[1] == "not a JWT"
    assert A.verify_token("", TEAM, AUD, j)[1] == "not a JWT"
    assert A.verify_token(sign(claims()), "Bad Team", AUD, j)[1] == "bad team name"
    t = sign(claims()).split(".")                                    # a payload swapped under a good signature
    forged = ".".join([t[0], sign(claims("evil@example.org")).split(".")[1], t[2]])
    assert A.verify_token(forged, TEAM, AUD, j)[1] == "bad signature"


def test_the_certs_are_cached():
    calls = []
    j = A.Jwks(lambda team: calls.append(team) or certs(team))
    for _ in range(3):
        assert A.verify_token(sign(claims()), TEAM, AUD, j)[0]
    assert len(calls) == 1


# ---------------------------------------------------------------- the switch and its settings

@pytest.fixture
def conf(tmp_path, monkeypatch):
    """web.json, admin.json, logs and the fake certs, all in a temp folder."""
    monkeypatch.setenv("BIBLICA_WEB_CONFIG", str(tmp_path / "web.json"))
    monkeypatch.setenv("BIBLICA_ADMIN_CONFIG", str(tmp_path / "admin.json"))
    monkeypatch.setenv("BIBLICA_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(A, "JWKS", A.Jwks(certs))
    AC._tokens.clear()
    AC._cfg_cache.update(key=None, val={})

    class C:
        def web(self, **access):
            cfg = {"access": {"enforce": True, "team_domain": f"{TEAM}.cloudflareaccess.com", "aud": AUD, **access}}
            (tmp_path / "web.json").write_text(json.dumps({**cfg, "beta": ["whoami"], "public_hosts": [PUB]}))

        def admin(self, *emails):
            A.save_config({"access": {"emails": list(emails)}})
    return C()


def test_default_is_off(conf):
    assert AC.settings() == AC.Settings(enforce=False)
    assert AC.beta_list() == ()


@pytest.mark.parametrize("v", [True])
def test_enforce_is_on_only_for_json_true(conf, tmp_path, v):
    conf.web()
    assert AC.settings().enforce is True
    for bad in ("true", 1, "on", None, [True]):
        (tmp_path / "web.json").write_text(json.dumps({"access": {"enforce": bad}}))
        assert AC.settings().enforce is False, bad


def test_settings_forms_and_reload(conf, tmp_path):
    conf.web(team_domain="https://Biblica-Test.cloudflareaccess.com/")
    s = AC.settings()
    assert (s.team, s.aud, s.localhost_role) == (TEAM, AUD, "reader")
    conf.web(team_domain=TEAM, localhost_role="admin")                  # read again when the file changes
    assert AC.settings().localhost_role == "admin"
    conf.web(team_domain="not a team!")
    assert AC.settings().team == ""
    (tmp_path / "web.json").write_text("{ broken")
    assert AC.settings().enforce is False                             # a broken file never locks anyone out


def test_team_and_aud_fall_back_to_admin_json(conf, tmp_path):
    (tmp_path / "web.json").write_text(json.dumps({"access": {"enforce": True}}))
    A.save_config({"access": {"team": TEAM, "aud": AUD, "emails": [ADMIN_MAIL]}})
    s = AC.settings()
    assert (s.team, s.aud) == (TEAM, AUD)


# ---------------------------------------------------------------- roles and users

def test_role_mapping(conf):
    conf.admin("Owner@Example.org")
    assert AC.role_of(ADMIN_MAIL) == "admin" and AC.role_of(" OWNER@example.org ") == "admin"
    assert AC.role_of(READER_MAIL) == "reader" and AC.role_of("") == "reader"
    AC.users_apply(ADMIN_MAIL, {"action": "add", "email": READER_MAIL, "role": "admin"})
    assert AC.role_of(READER_MAIL) == "admin"


def test_users_add_role_remove_and_history(conf):
    conf.admin(ADMIN_MAIL)
    st = AC.users_apply(ADMIN_MAIL, {"action": "add", "email": "New@Example.org", "role": "reader"})
    assert [u["email"] for u in st["users"]] == [ADMIN_MAIL, "new@example.org"]
    assert st["users"][0]["source"] == "admin.json" and st["users"][1]["source"] == "users"
    AC.users_apply(ADMIN_MAIL, {"action": "role", "email": "new@example.org", "role": "admin"})
    assert AC.role_of("new@example.org") == "admin"
    st = AC.users_apply(ADMIN_MAIL, {"action": "remove", "email": "new@example.org"})
    assert AC.role_of("new@example.org") == "reader" and len(st["users"]) == 1
    h = st["history"]                                                  # newest first: who, when, what
    assert [(x["action"], x["by"]) for x in h] == [("remove", ADMIN_MAIL), ("role", ADMIN_MAIL), ("add", ADMIN_MAIL)]
    assert h[1]["from"] == "reader" and h[1]["role"] == "admin" and h[0]["t"]
    p = AC.users_path()
    assert p.parent == A.config_path().parent and (p.stat().st_mode & 0o077 == 0 or os.name == "nt")
    assert not list(p.parent.glob("*.tmp"))                            # written atomically


@pytest.mark.parametrize("body,why", [
    ({"action": "add", "email": "nope"}, "not an email"),
    ({"action": "add", "email": "x@example.com", "role": "root"}, "role is"),
    ({"action": "zap", "email": "x@example.com"}, "action is"),
    ({"action": "add", "email": ADMIN_MAIL}, "your own"),
    ({"action": "add", "email": "boss@example.org"}, "admin.json"),
    ({"action": "remove", "email": "ghost@example.org"}, "not listed"),
    ({"action": "role", "email": "ghost@example.org", "role": "admin"}, "not listed"),
])
def test_users_refusals(conf, body, why):
    conf.admin(ADMIN_MAIL, "boss@example.org")
    with pytest.raises(ValueError, match=why):
        AC.users_apply(ADMIN_MAIL, body)


def test_the_last_admin_stays(conf):
    conf.admin()                                                       # no admin in admin.json
    AC.users_apply("bootstrap@example.org", {"action": "add", "email": "a@example.org", "role": "admin"})
    with pytest.raises(ValueError, match="at least one admin"):
        AC.users_apply("b@example.org", {"action": "role", "email": "a@example.org", "role": "reader"})
    with pytest.raises(ValueError, match="at least one admin"):
        AC.users_apply("b@example.org", {"action": "remove", "email": "a@example.org"})
    AC.users_apply("b@example.org", {"action": "add", "email": "c@example.org", "role": "admin"})
    AC.users_apply("b@example.org", {"action": "remove", "email": "a@example.org"})
    assert AC.admin_emails() == {"c@example.org"}


def test_history_is_capped(conf, monkeypatch):
    conf.admin(ADMIN_MAIL)
    monkeypatch.setattr(AC, "HISTORY_MAX", 5)
    for i in range(9):
        AC.users_apply(ADMIN_MAIL, {"action": "add", "email": f"u{i}@example.org"})
    assert len(AC.users_state()["history"]) == 5


# ---------------------------------------------------------------- the server

@pytest.fixture
def web(conf, tmp_path, monkeypatch):
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path / "lib"))
    monkeypatch.setenv("BIBLICA_REPORTS", str(tmp_path / "r.jsonl"))
    monkeypatch.setenv("BIBLICA_KEYSTORE", "file:" + str(tmp_path / "keys"))
    (tmp_path / "lib").mkdir()
    W.M.reset()
    app = W.App(preload=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.make_handler(app, None, (PUB,)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    conf.port = srv.server_address[1]
    conf.admin(ADMIN_MAIL)
    yield conf
    srv.shutdown()
    W.M.reset()


def call(w, method, path, who="local", body=None):
    """who: local | none (the tunnel, no JWT) | bad | admin | reader | stranger (a valid JWT of another email)"""
    h = {}
    if who == "local":
        h["Host"] = "127.0.0.1"
    else:
        h.update({"Host": PUB, "CF-Connecting-IP": "203.0.113.7"})
        if method == "POST":
            h["Origin"] = f"https://{PUB}"
        if who == "bad":
            h["Cf-Access-Jwt-Assertion"] = sign(claims(), key="other")
        elif who in ("admin", "reader"):
            h.update(jwt_for(ADMIN_MAIL if who == "admin" else READER_MAIL))
    data = None
    if method == "POST":
        h["Content-Type"] = "application/json"
        data = json.dumps(body if body is not None else {"link": "x", "provider": "none"})
    c = http.client.HTTPConnection("127.0.0.1", w.port, timeout=120)   # /api/positions loads the embedding model on its first call: > 20 s while the gate runs lanes in parallel
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    try:
        return r.status, json.loads(raw)
    except ValueError:
        return r.status, raw


# every route a reader may not call: (method, path, what an administrator gets: None = anything but 401/403)
PROTECTED = [
    ("GET", "/api/sources", None), ("GET", "/api/pipeline", None), ("GET", "/api/settings", None),
    ("GET", "/api/update", None), ("GET", "/admin", None),
    ("GET", "/api/admin/state", None), ("GET", "/api/admin/usage", None), ("GET", "/api/admin/logs", None),
    ("GET", "/api/admin/history", None), ("GET", "/api/admin/conversation?id=" + "a" * 16, None),
    ("GET", "/api/admin/export", None), ("GET", "/api/admin/users", None),
    ("POST", "/api/settings", None), ("POST", "/api/settings/test", None), ("POST", "/api/update/check", None),
    ("POST", "/api/_reload", 403),                       # stays on this computer, for an admin too
    ("POST", "/api/admin/config", None), ("POST", "/api/admin/key", None), ("POST", "/api/admin/key/delete", None),
    ("POST", "/api/admin/test", None), ("POST", "/api/admin/users", None),
]
OPEN = [("GET", "/api/status"), ("GET", "/api/me"), ("GET", "/api/book?book=none"),
        ("GET", "/api/compare"), ("GET", "/api/citations"), ("GET", "/api/search?q="), ("GET", "/api/read?book=none"),
        ("GET", "/api/cite?book=none"), ("GET", "/api/passage_map?ref=Mk+1"), ("GET", "/api/bible_text?ref=Mk+1"), ("GET", "/api/bible_chapter?book=Mark&ch=1"),
        ("GET", "/api/word?w=x"), ("GET", "/api/positions?claim=x"), ("GET", "/api/chat/info"),
        ("GET", "/"), ("POST", "/api/report")]


@pytest.mark.parametrize("method,path,admin_code", PROTECTED)
def test_matrix_switch_on(web, method, path, admin_code):
    web.web()
    sc = lambda who: call(web, method, path, who)[0]            # noqa: E731
    assert sc("reader") == 403
    assert sc("none") == 401
    assert sc("bad") == 403
    assert sc("local") == 403                                   # localhost is a reader by default
    code = sc("admin")
    assert code == admin_code if admin_code else code not in (401, 403), code
    web.web(localhost_role="admin")
    code = sc("local")
    assert code not in (401, 403), (path, code)                 # this computer as an admin may do all, even the reload


@pytest.mark.parametrize("method,path", OPEN)
def test_readers_keep_search_read_chat(web, method, path):
    web.web()
    for who in ("reader", "admin", "local"):
        code, _ = call(web, method, path, who)
        assert code not in (401, 403), (who, code)
    assert call(web, method, path, "none")[0] == 401           # a stranger gets nothing, not even the open routes
    assert call(web, method, path, "bad")[0] == 403


def test_the_version_answers_without_a_token(web):
    web.web()
    for who in ("none", "bad", "reader", "local"):
        code, out = call(web, "GET", "/api/version", who)
        assert code == 200 and "app_version" in out, who
    assert call(web, "POST", "/api/version", "none")[0] == 401


def test_switch_off_changes_nothing(web):
    """The default: the answers of today. The roles do not exist; Settings stay on this computer."""
    for who in ("none", "reader", "bad"):
        for path in ("/api/sources", "/api/pipeline", "/api/update", "/api/status", "/"):
            assert call(web, "GET", path, who)[0] not in (401, 403), (who, path)
        assert call(web, "GET", "/api/settings", who)[0] == 403         # decision 0051: local only
        assert call(web, "POST", "/api/settings", who, {})[0] == 403
        assert call(web, "GET", "/api/admin/state", who)[0] == 403      # P8.3l: its own JWT check
        assert call(web, "GET", "/admin", who)[0] == 403
    assert call(web, "GET", "/api/admin/state", "local")[0] == 200
    assert call(web, "GET", "/api/settings", "local")[0] == 200
    assert not (applog.log_dir() / f"access-{time.strftime('%Y-%m-%d')}.jsonl").exists()   # nothing is logged


def test_off_admin_json_jwt_still_opens_admin(web):
    """The P8.3l rule with the switch off: a valid JWT of an admin.json email opens /admin."""
    A.save_config({"access": {"team": TEAM, "aud": AUD, "emails": [ADMIN_MAIL]}})
    assert call(web, "GET", "/api/admin/state", "admin")[0] == 200
    assert call(web, "GET", "/api/admin/state", "reader")[0] == 403


def test_settings_through_the_tunnel_for_an_admin(web):
    web.web()
    assert call(web, "GET", "/api/settings", "admin")[0] == 200       # the Settings tab of /admin, remote
    assert call(web, "POST", "/api/_reload", "admin")[0] == 403       # the reload is local only


def test_unconfigured_team_fails_closed(web, tmp_path):
    (tmp_path / "web.json").write_text(json.dumps({"access": {"enforce": True}, "public_hosts": [PUB]}))
    A.save_config({"access": {"emails": [ADMIN_MAIL]}})
    assert call(web, "GET", "/api/status", "admin")[0] == 403
    assert call(web, "GET", "/api/status", "none")[0] == 401
    assert call(web, "GET", "/api/status", "local")[0] == 200


def test_a_cloudflared_request_is_never_local(web):
    """cloudflared connects from 127.0.0.1: the Host and CF-Connecting-IP say it is the tunnel."""
    web.web(localhost_role="admin")
    c = http.client.HTTPConnection("127.0.0.1", web.port, timeout=10)
    c.request("GET", "/api/admin/state", headers={"Host": "127.0.0.1", "CF-Connecting-IP": "203.0.113.7"})
    r = c.getresponse()
    r.read()
    assert r.status == 403                                              # a tunnel request with a local Host is refused
    c.request("GET", "/api/me", headers={"Host": PUB})                  # no CF header but the public Host: not local either
    r = c.getresponse()
    assert r.status == 401
    r.read()


# ---------------------------------------------------------------- /api/me and beta

def test_me_switch_off(web):
    code, me = call(web, "GET", "/api/me", "local")
    assert code == 200 and me == {"email": "local", "role": "admin", "beta": [], "enforce": False, "local": True}
    code, me = call(web, "GET", "/api/me", "none")                    # the open public site: admin on paper, no beta
    assert me["role"] == "admin" and me["email"] is None and me["beta"] == [] and me["enforce"] is False


def test_me_switch_on(web):
    web.web()
    assert call(web, "GET", "/api/me", "admin")[1] == {"email": ADMIN_MAIL, "role": "admin", "beta": ["whoami"],
                                                        "enforce": True, "local": False}
    assert call(web, "GET", "/api/me", "reader")[1] == {"email": READER_MAIL, "role": "reader", "beta": [],
                                                         "enforce": True, "local": False}
    assert call(web, "GET", "/api/me", "local")[1]["role"] == "reader"
    web.web(localhost_role="admin")
    me = call(web, "GET", "/api/me", "local")[1]
    assert me["role"] == "admin" and me["beta"] == ["whoami"] and me["email"] == "local"


def test_me_switch_off_local_sees_beta(web, tmp_path):
    (tmp_path / "web.json").write_text(json.dumps({"beta": ["whoami", "bad flag!"]}))
    assert call(web, "GET", "/api/me", "local")[1]["beta"] == ["whoami"]
    assert call(web, "GET", "/api/me", "none")[1]["beta"] == []


def test_a_user_added_in_the_users_tab_becomes_admin(web):
    web.web()
    assert call(web, "GET", "/api/admin/state", "reader")[0] == 403
    code, st = call(web, "POST", "/api/admin/users", "admin", {"action": "add", "email": READER_MAIL, "role": "admin"})
    assert code == 200 and [u["email"] for u in st["users"]] == [ADMIN_MAIL, READER_MAIL]
    assert call(web, "GET", "/api/admin/state", "reader")[0] == 200
    assert call(web, "GET", "/api/me", "reader")[1]["role"] == "admin"
    code, st = call(web, "POST", "/api/admin/users", "admin", {"action": "role", "email": READER_MAIL, "role": "reader"})
    assert code == 200 and call(web, "GET", "/api/admin/state", "reader")[0] == 403
    code, out = call(web, "POST", "/api/admin/users", "admin", {"action": "add", "email": ADMIN_MAIL})
    assert code == 400 and "your own" in out["error"]
    code, h = call(web, "GET", "/api/admin/users", "admin")
    assert code == 200 and [(x["action"], x["by"]) for x in h["history"]] == [("role", ADMIN_MAIL), ("add", ADMIN_MAIL)]
    assert call(web, "POST", "/api/admin/users", "reader", {"action": "add", "email": "x@example.org"})[0] == 403


# ---------------------------------------------------------------- the access log

def test_access_log(web):
    web.web()
    call(web, "GET", "/api/compare?ref=secret+words", "reader")
    call(web, "GET", "/api/status", "reader")                          # polled: not logged
    call(web, "GET", "/api/sources", "reader")                         # refused: logged
    call(web, "GET", "/api/status", "none")                            # refused: logged
    call(web, "GET", "/api/status", "bad")
    call(web, "GET", "/app.css", "admin")                              # a static file: not logged
    rows = applog.read("access", 1)
    assert [(r["email"], r["method"], r["path"], r["ok"]) for r in rows] == [
        (READER_MAIL, "GET", "/api/compare", True), (READER_MAIL, "GET", "/api/sources", False),
        ("-", "GET", "/api/status", False), ("-", "GET", "/api/status", False)]
    assert rows[1]["why"] == "reader" and rows[2]["why"] == "no access token" and rows[3]["why"] == "bad signature"
    assert "secret" not in json.dumps(rows) and all(r["t"] and r["ip_hash"] for r in rows)
    code, out = call(web, "GET", "/api/admin/logs?kind=access&days=1", "admin")
    assert code == 200 and any(r["path"] == "/api/sources" and not r["ok"] for r in out["rows"])


def test_access_log_is_capped_and_kept_a_month(web, monkeypatch):
    web.web()
    monkeypatch.setitem(applog.MAX_BYTES, "access", 600)
    for _ in range(30):
        call(web, "GET", "/api/compare?ref=x", "reader")
    p = applog.path("access")
    assert 600 <= p.stat().st_size < 600 + 400                          # one line past the cap at most
    assert applog.RETAIN_BY_KIND["access"] == 30
    old = applog.log_dir() / "access-2020-01-01.jsonl"
    old.write_text("{}\n")
    applog._pruned.pop("access", None)
    applog.prune("access")
    assert not old.exists()


def test_the_servers_own_monitor_is_not_logged_as_a_visit(monkeypatch):
    """P8.48: only a local search of the monitor is left out; through the tunnel its name hides nobody."""
    from types import SimpleNamespace
    import access
    rows = []
    monkeypatch.setattr(access.applog, "write", lambda kind, row: rows.append(row["email"]))
    monitor = SimpleNamespace(headers={"User-Agent": "vmwatch"})
    person = SimpleNamespace(headers={"User-Agent": "Mozilla"})
    access.audit(monitor, access.Principal("local", "reader", True), "GET", "/api/search", True)
    access.audit(person, access.Principal("local", "reader", True), "GET", "/api/search", True)
    access.audit(monitor, access.Principal(READER_MAIL, "reader"), "GET", "/api/search", True)
    access.audit(monitor, access.Principal("local", "reader", True), "GET", "/api/admin/users", False, "reader")
    assert rows == ["local", READER_MAIL, "local"]
