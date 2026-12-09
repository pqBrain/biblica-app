# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Tests for the public mode of tools/webapp/server.py (P8.3c, Cloudflare tunnel).

Decision 0051 (P8.3e): the public site is open, with no key. The first block checks that: no
401 and no redirect to /login, old /login and /logout bookmarks go to /, while the rest of the
hardening stays (unknown Host refused, Settings 403 through the tunnel, Origin required and
checked on POST, size limits, report rate limit, security headers, no directory listing).
The second block checks the opt-in `--require-key` gate (decision 0050's key): key required,
login cookie flags, rate limit on failed logins, `?token=` refused, start refused without a
long key. No tunnel is started: requests carry the Host and CF-Connecting-IP headers that
cloudflared would send.

Run: uv run --with pytest pytest tools/webapp/test_public.py
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as W  # noqa: E402

KEY = "k" * 40
PUB = "biblica.example.org"


def _serve(monkeypatch, tmp_path, require_key):
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path / "lib"))
    monkeypatch.setenv("BIBLICA_REPORTS", str(tmp_path / "r.jsonl"))
    monkeypatch.setenv("BIBLICA_WEB_CONFIG", str(tmp_path / "web.json"))
    W.M.reset()
    app = W.App(preload=False)
    s = ThreadingHTTPServer(("127.0.0.1", 0), W.make_handler(app, KEY, (PUB, "*.trycloudflare.com"), require_key))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


@pytest.fixture
def open_srv(monkeypatch, tmp_path):
    """Public mode as deployed under decision 0051: no key."""
    s = _serve(monkeypatch, tmp_path, False)
    yield s.server_address[1]
    s.shutdown()
    W.M.reset()


@pytest.fixture
def srv(monkeypatch, tmp_path):
    """Public mode with the opt-in key gate (--require-key, decision 0050's model)."""
    s = _serve(monkeypatch, tmp_path, True)
    yield s.server_address[1]
    s.shutdown()
    W.M.reset()


def req(port, method, path, host=PUB, headers=None, body=None, cf=True):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": host, **({"CF-Connecting-IP": "203.0.113.7"} if cf else {}), **(headers or {})}
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, data


def login(port, key=KEY, host=PUB, ip="203.0.113.7"):
    return req(port, "POST", "/login", host, {"Content-Type": "application/x-www-form-urlencoded",
                                               "CF-Connecting-IP": ip}, f"token={key}")


def cookie_of(h):
    return h["set-cookie"].split(";")[0]


# ---------------------------------------------------------------- open site (decision 0051)

def test_open_site_needs_no_key(open_srv):
    code, h, body = req(open_srv, "GET", "/")
    assert code == 200 and b"main.js" in body                      # the app, not a login form
    assert req(open_srv, "GET", "/main.js")[0] == 200
    code, _, body = req(open_srv, "GET", "/api/status")
    assert code == 200
    st = json.loads(body)
    assert st["public"] is True and st["signed_in"] is False      # no "Sign out" link
    assert req(open_srv, "GET", "/api/pages?book=nobook")[0] in (400, 404)   # reached, not 401


def test_page_assets_are_versioned_and_skip_rocket_loader(open_srv):
    # P8.3g: every script and stylesheet of the page (layout.css is new) carries ?v=<version>, so
    # the year-long Cloudflare cache never serves an old copy, and every script keeps
    # data-cfasync="false". P8.3j: the front end is ES modules (main.js imports the rest); one
    # version for all assets, also written into the modules' relative imports.
    import re
    code, _, body = req(open_srv, "GET", "/")
    page = body.decode()
    local = re.findall(r'(?:src|href)="([\w./-]+\.(?:js|css))(\?v=\d+)?"', page)
    assert {"theme.js", "main.js", "app.css", "chat.css", "layout.css"} <= {n for n, _ in local}
    assert all(v for _, v in local) and len({v for _, v in local}) == 1
    version = local[0][1]
    scripts = re.findall(r"<script[^>]*>", page)
    assert scripts and all('data-cfasync="false"' in s for s in scripts)
    assert '<script data-cfasync="false" type="module" src="main.js' + version + '">' in page
    assert req(open_srv, "GET", "/layout.css")[0] == 200
    code, _, js = req(open_srv, "GET", "/main.js")
    imports = re.findall(r"from '(\.{1,2}/[\w./-]+\.js)([^']*)'", js.decode())
    assert len(imports) >= 5 and all(v == version for _, v in imports)
    code, _, js = req(open_srv, "GET", "/chat/panel.js")             # a subfolder: ../ imports too
    assert code == 200 and f"from '../dom.js{version}'".encode() in js


def test_pwa_manifest_worker_and_icons(open_srv):
    # P8.24: the site is an installable app. The page links the manifest with credentials (it
    # loads through Cloudflare Access), the manifest's icons are served, and the service worker
    # is served from the root so its scope is the whole reader app.
    code, _, body = req(open_srv, "GET", "/")
    page = body.decode()
    assert '<link rel="manifest" href="manifest.webmanifest" crossorigin="use-credentials">' in page
    assert 'rel="apple-touch-icon" href="icons/apple-touch-icon.png"' in page
    code, h, body = req(open_srv, "GET", "/manifest.webmanifest")
    assert code == 200 and h["content-type"].startswith("application/manifest+json")
    man = json.loads(body)
    assert man["display"] == "standalone" and man["scope"] == "/" and man["start_url"].startswith("/")
    purposes = {i.get("purpose", "any") for i in man["icons"]}
    assert {"any", "maskable"} <= purposes
    sizes = {i["sizes"] for i in man["icons"] if i["type"] == "image/png"}
    assert {"192x192", "512x512"} <= sizes
    for path in [i["src"] for i in man["icons"]] + ["/icons/apple-touch-icon.png", "/icons/favicon.svg",
                                                    "/icons/favicon-32.png"]:
        code, h, body = req(open_srv, "GET", path)
        assert code == 200 and h["content-type"].startswith("image/"), path
        if path.endswith(".png"):
            assert body[:8] == b"\x89PNG\r\n\x1a\n", path
    code, h, js = req(open_srv, "GET", "/sw.js?v=1")
    assert code == 200 and "javascript" in h["content-type"]
    # the worker leaves admin, API and sign-in alone (Access redirects, /admin scripts)
    assert b"/^\\/(admin|api|login|logout)(\\/|$)/" in js
    assert b"r.mode !== 'navigate'" in js


def test_old_login_bookmarks_go_home(open_srv):
    for path in ("/login", "/logout", "/login?next=%2F"):
        code, h, _ = req(open_srv, "GET", path)
        assert code == 303 and h["location"] == "/" and "set-cookie" not in h
    code, h, _ = req(open_srv, "POST", "/login", headers={"Content-Type": "application/x-www-form-urlencoded"},
                     body="token=whatever")
    assert code == 303 and h["location"] == "/"


def test_open_site_keeps_host_check(open_srv):
    assert req(open_srv, "GET", "/", host="evil.example")[0] == 403
    assert req(open_srv, "GET", "/api/status", host="127.0.0.1")[0] == 403      # CF header, local Host
    assert req(open_srv, "GET", "/api/status", host="abc.trycloudflare.com")[0] == 200
    assert req(open_srv, "GET", "/api/status", host="127.0.0.1", cf=False)[0] == 200


def test_open_site_settings_stay_local(open_srv):
    assert req(open_srv, "GET", "/api/settings")[0] == 403
    for path in ("/api/settings", "/api/settings/test"):
        code, _, _ = req(open_srv, "POST", path, headers={"Content-Type": "application/json",
                                                          "Origin": f"https://{PUB}"}, body=b'{"link": ""}')
        assert code == 403
    assert req(open_srv, "GET", "/api/settings", host="127.0.0.1", cf=False)[0] == 200


def test_open_site_post_checks(open_srv):
    body = json.dumps({"book": "nobook", "pdf_page": 1, "kind": "other"}).encode()
    ok = {"Content-Type": "application/json", "Origin": f"https://{PUB}"}
    code, _, out = req(open_srv, "POST", "/api/report", headers=ok, body=body)
    assert code in (200, 400) and b"cross-origin" not in out          # reached the endpoint
    # no Origin (a script, not a browser page) and a foreign Origin are refused through the tunnel
    assert req(open_srv, "POST", "/api/report", headers={"Content-Type": "application/json"}, body=body)[0] == 403
    assert req(open_srv, "POST", "/api/report", headers={**ok, "Origin": "https://evil.example"}, body=body)[0] == 403
    assert req(open_srv, "POST", "/api/report", headers={**ok, "Content-Type": "text/plain"}, body=body)[0] == 415
    assert req(open_srv, "POST", "/api/report", headers=ok, body=b"{" + b" " * 30_000 + b"}")[0] == 413
    assert req(open_srv, "POST", "/api/report", headers={**ok, "Content-Length": "-5"}, body=b"")[0] == 413


def test_open_site_caps_reports(monkeypatch, tmp_path):
    monkeypatch.setattr(W, "PUBLIC_REPORTS_PER_IP", 3)
    s = _serve(monkeypatch, tmp_path, False)
    port = s.server_address[1]
    try:
        body = json.dumps({"book": "nobook", "pdf_page": 1, "kind": "other"}).encode()
        h = {"Content-Type": "application/json", "Origin": f"https://{PUB}"}
        codes = [req(port, "POST", "/api/report", headers=h, body=body)[0] for _ in range(4)]
        assert codes[:3] != [429] * 3 and codes[3] == 429
        other = {**h, "CF-Connecting-IP": "198.51.100.9"}                 # another visitor
        assert req(port, "POST", "/api/report", headers=other, body=body)[0] != 429
        # this Mac is not capped
        local = {"Content-Type": "application/json"}
        assert req(port, "POST", "/api/report", host="127.0.0.1", cf=False, headers=local, body=body)[0] != 429
    finally:
        s.shutdown()
        W.M.reset()


def test_rate_limit_counts_per_ip_and_total():
    lim = W.RateLimit(per_ip=2, total=3, window=60)
    assert lim.take("a") and lim.take("a") and not lim.take("a")
    assert lim.take("b") and not lim.take("c")                          # total reached


def test_open_site_headers_and_no_listing(open_srv):
    _, h, _ = req(open_srv, "GET", "/")
    assert "script-src 'self'" in h["content-security-policy"] and h["x-frame-options"] == "DENY"
    assert "strict-transport-security" in h and h["x-content-type-options"] == "nosniff"
    _, h, _ = req(open_srv, "GET", "/api/status")
    assert h["cache-control"] == "no-store"
    _, h, _ = req(open_srv, "GET", "/login")
    assert "strict-transport-security" in h
    for path in ("/static/", "/../", "/%2e%2e/tools/", "/api/"):
        _, _, body = req(open_srv, "GET", path)
        assert b"Index of" not in body and b"server.py" not in body
    assert b"def make_handler" not in req(open_srv, "GET", "/../server.py")[2]


def test_start_open_public_mode_without_a_key(monkeypatch, tmp_path):
    """Decision 0051: public mode starts with no key at all; --require-key still refuses."""
    monkeypatch.delenv("BIBLICA_WEB_TOKEN", raising=False)
    monkeypatch.delenv("BIBLICA_WEB_REQUIRE_KEY", raising=False)
    monkeypatch.setenv("BIBLICA_WEB_TOKEN_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("BIBLICA_WEB_CONFIG", str(tmp_path / "web.json"))
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path / "lib"))
    seen = {}

    class FakeServer:
        def __init__(self, addr, handler):
            seen["addr"] = addr
        def serve_forever(self):
            raise KeyboardInterrupt
    monkeypatch.setattr(W, "Server", FakeServer)
    W.M.reset()
    assert W.main(["--public-host", PUB, "--no-preload", "--port", "0"]) == 0
    assert seen["addr"][0] == "127.0.0.1"
    assert W.main(["--public-host", PUB, "--no-preload", "--require-key"]) == 2
    W.PS.Config(tmp_path / "web.json").save({"require_key": True})
    assert W.main(["--public-host", PUB, "--no-preload"]) == 2               # opt-in from web.json
    assert W.main(["--host", "0.0.0.0", "--no-preload"]) == 2                # still loopback only
    W.M.reset()


# ---------------------------------------------------------------- opt-in key gate (--require-key)

def test_public_host_accepted_and_key_required(srv):
    code, h, _ = req(srv, "GET", "/")
    assert code == 303 and h["location"] == "/login"             # page: to the login form
    assert req(srv, "GET", "/api/status")[0] == 401               # API: JSON 401
    assert req(srv, "GET", "/main.js")[0] == 401                  # nothing before signing in
    code, _, body = req(srv, "GET", "/login")
    assert code == 200 and b'type="password"' in body
    assert req(srv, "GET", "/api/status", host="evil.example")[0] == 403
    assert req(srv, "GET", "/api/status", host="abc.trycloudflare.com",
               headers={"X-Biblica-Token": KEY})[0] == 200        # wildcard quick-tunnel host


def test_cf_header_with_local_host_is_refused(srv):
    """A request through the tunnel always carries CF-Connecting-IP; with Host localhost it is
    neither a local nor a known public request."""
    assert req(srv, "GET", "/api/status", host="127.0.0.1")[0] == 403
    assert req(srv, "GET", "/api/status", host="127.0.0.1", cf=False)[0] == 200   # this Mac


def test_login_sets_secure_cookie_and_signs_in(srv):
    code, h, _ = login(srv)
    assert code == 303 and h["location"] == "/"
    sc = h["set-cookie"]
    assert sc.startswith("biblica_session=") and KEY not in sc
    for flag in ("HttpOnly", "Secure", "SameSite=Strict", "Path=/", "Max-Age="):
        assert flag in sc
    ck = cookie_of(h)
    code, _, body = req(srv, "GET", "/api/status", headers={"Cookie": ck})
    assert code == 200 and json.loads(body)["public"] is True
    assert req(srv, "GET", "/", headers={"Cookie": ck})[0] == 200
    code, h, _ = req(srv, "GET", "/logout", headers={"Cookie": ck})
    assert code == 303 and "Max-Age=0" in h["set-cookie"]


def test_query_token_refused_on_public_host(srv):
    assert req(srv, "GET", f"/api/status?token={KEY}")[0] == 401


def test_failed_logins_are_rate_limited(srv):
    for _ in range(W.LOGIN_FAILS):
        assert login(srv, key="wrong")[0] == 401
    assert login(srv)[0] == 429                                   # even the right key, for a while
    assert login(srv, ip="198.51.100.9")[0] == 303                # another visitor is not blocked
    for _ in range(3):                                            # wrong header keys count too
        req(srv, "GET", "/api/status", headers={"X-Biblica-Token": "bad", "CF-Connecting-IP": "192.0.2.1"})
    assert req(srv, "GET", "/api/status", headers={"X-Biblica-Token": "bad", "CF-Connecting-IP": "192.0.2.1"})[0] == 401


def test_login_refuses_foreign_origin(srv):
    code, _, _ = req(srv, "POST", "/login", headers={"Content-Type": "application/x-www-form-urlencoded",
                                                      "Origin": "https://evil.example"}, body=f"token={KEY}")
    assert code == 403


def test_settings_blocked_from_public_host(srv):
    ck = cookie_of(login(srv)[1])
    assert req(srv, "GET", "/api/settings", headers={"Cookie": ck})[0] == 403
    for path in ("/api/settings", "/api/settings/test"):
        code, _, _ = req(srv, "POST", path, headers={"Cookie": ck, "Content-Type": "application/json",
                                                     "Origin": f"https://{PUB}"}, body=b'{"link": ""}')
        assert code == 403
    # on this Mac, Settings work without the key in public mode
    assert req(srv, "GET", "/api/settings", host="127.0.0.1", cf=False)[0] == 200


def test_report_allowed_from_public_host(srv):
    ck = cookie_of(login(srv)[1])
    body = json.dumps({"book": "nobook", "pdf_page": 1, "kind": "other"}).encode()
    code, _, out = req(srv, "POST", "/api/report", headers={"Cookie": ck, "Content-Type": "application/json",
                                                           "Origin": f"https://{PUB}"}, body=body)
    assert code in (200, 400) and b"cross-origin" not in out and code != 403   # reached the endpoint
    assert req(srv, "POST", "/api/report", headers={"Content-Type": "application/json",
                                                   "Origin": f"https://{PUB}"}, body=body)[0] == 401
    code, _, _ = req(srv, "POST", "/api/report", headers={"Cookie": ck, "Content-Type": "application/json",
                                                          "Origin": "https://evil.example"}, body=body)
    assert code == 403


def test_no_directory_listing(srv):
    ck = cookie_of(login(srv)[1])
    for path in ("/static/", "/../", "/%2e%2e/tools/", "/api/"):
        code, h, body = req(srv, "GET", path, headers={"Cookie": ck})
        assert b"Index of" not in body and b"server.py" not in body
    code, h, body = req(srv, "GET", "/../server.py", headers={"Cookie": ck})
    assert b"def make_handler" not in body


def test_start_refused_without_a_long_key(monkeypatch, tmp_path):
    monkeypatch.delenv("BIBLICA_WEB_TOKEN", raising=False)
    monkeypatch.setenv("BIBLICA_WEB_TOKEN_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("BIBLICA_WEB_CONFIG", str(tmp_path / "web.json"))
    assert W.main(["--public-host", PUB, "--no-preload", "--require-key"]) == 2
    monkeypatch.setenv("BIBLICA_WEB_TOKEN", "short")
    assert W.main(["--public-host", PUB, "--no-preload", "--require-key"]) == 2
    assert W.check_public_token("x" * 31) is not None and W.check_public_token("x" * 32) is None


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits; on Windows the installer sets the ACL (P8.5d)")
def test_token_file_must_be_private(tmp_path):
    p = tmp_path / "web-token"
    p.write_text(KEY + "\n")
    p.chmod(0o644)
    assert W.read_token_file(p) is None
    p.chmod(0o600)
    assert W.read_token_file(p) == KEY


def test_host_matching():
    assert W.host_matches("a-b.trycloudflare.com", ["*.trycloudflare.com"])
    assert not W.host_matches("trycloudflare.com", ["*.trycloudflare.com"])
    assert not W.host_matches("eviltrycloudflare.com", ["*.trycloudflare.com"])
    assert W.host_matches("Biblica.Example.org", [PUB])


def test_session_cookie_expires(srv):
    old = W.session_value(KEY, int(W.time.time()) - 10)
    assert req(srv, "GET", "/api/status", headers={"Cookie": f"biblica_session={old}"})[0] == 401
    forged = f"{int(W.time.time()) + 10**6}." + "0" * 64
    assert req(srv, "GET", "/api/status", headers={"Cookie": f"biblica_session={forged}"})[0] == 401
    exp = int(cookie_of(login(srv)[1]).split("=", 1)[1].split(".")[0])
    assert abs(exp - (W.time.time() + W.SESSION_DAYS * 86400)) < 60


def test_lockout_backs_off():
    lim = W.LoginLimiter(per_ip=2, first=10, cap=25)
    lim.fail("a"); assert lim.wait("a") == 0
    lim.fail("a"); assert 9 <= lim.wait("a") <= 11                    # first lockout 10 s
    lim.locked["a"] = 0                                               # time passes
    lim.fail("a"); lim.fail("a"); assert 19 <= lim.wait("a") <= 21     # doubled
    lim.locked["a"] = 0
    lim.fail("a"); lim.fail("a"); assert 24 <= lim.wait("a") <= 26     # capped
    lim.ok("a"); assert lim.wait("a") == 0 and "a" not in lim.lockouts
    assert lim.wait("b") == 0                                          # others unaffected


def test_security_headers(srv):
    ck = cookie_of(login(srv)[1])
    _, h, _ = req(srv, "GET", "/", headers={"Cookie": ck})
    csp = h["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-eval" not in csp
    assert h["x-frame-options"] == "DENY" and "strict-transport-security" in h
    _, h, _ = req(srv, "GET", "/api/status", headers={"Cookie": ck})
    assert h["cache-control"] == "no-store"
    _, h, _ = req(srv, "GET", "/api/status", host="127.0.0.1", cf=False)
    assert "content-security-policy" in h and "strict-transport-security" not in h


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits; on Windows the installer sets the ACL (P8.5d)")
def test_key_from_web_json(monkeypatch, tmp_path):
    cfg = tmp_path / "web.json"
    monkeypatch.setenv("BIBLICA_WEB_CONFIG", str(cfg))
    W.PS.Config(cfg).save({"web_token": KEY})
    assert W.read_config_token() == KEY
    cfg.chmod(0o644)
    assert W.read_config_token() is None
