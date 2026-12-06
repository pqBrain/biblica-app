# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "anthropic>=2.14,<3", "jsonschema>=4", "mcp>=1.9,<2"]
# ///
"""Tests of P8.3l: chat providers, fallback, spend cap, per-IP limit, key storage and masking,
the Cloudflare Access JWT check of /admin, logs, chat history and feedback.

    uv run --with pytest --with requests --with pypdfium2 --with pillow --with jsonschema \
        --with anthropic pytest tools/webapp/test_admin_ai.py

No real API call: the Anthropic provider gets a fake client that replays scripted stream
events; the CLI is the fake script of test_chat.py.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import admin as A  # noqa: E402
import applog  # noqa: E402
import chat as C  # noqa: E402
import history as H  # noqa: E402
import keystore as K  # noqa: E402
import server as W  # noqa: E402
from providers import anthropic_api as AP  # noqa: E402
from providers import tools as T  # noqa: E402
from test_chat import fake_cli, post, sse  # noqa: E402,F401

KEY = "sk-ant-api03-" + "Zx9" * 20 + "a1b2"


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("BIBLICA_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BIBLICA_ADMIN_CONFIG", str(tmp_path / "admin.json"))
    monkeypatch.setenv("BIBLICA_KEYSTORE", "file:" + str(tmp_path / "keys"))
    K.reset()
    A._exported.clear()
    yield
    K.reset()


# ---------------------------------------------------------------- a fake Anthropic client

def text_step(*parts, stop="end_turn", usage=None, model="claude-sonnet-5-5"):
    evs = [{"type": "content_block_start", "content_block": {"type": "text"}}]
    evs += [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": p}} for p in parts]
    final = {"content": [{"type": "text", "text": "".join(parts)}], "stop_reason": stop, "model": model,
             "usage": usage or {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 5000,
                                "cache_creation_input_tokens": 0}}
    return evs, final


def tool_step(*calls, model="claude-sonnet-5-5"):
    content = [{"type": "tool_use", "id": f"tu{i}", "name": n, "input": inp} for i, (n, inp) in enumerate(calls)]
    evs = [{"type": "content_block_start", "content_block": {"type": "tool_use", "name": n}} for n, _ in calls]
    return evs, {"content": content, "stop_reason": "tool_use", "model": model,
                 "usage": {"input_tokens": 500, "output_tokens": 50, "cache_read_input_tokens": 0,
                           "cache_creation_input_tokens": 4000}}


class FakeStream:
    def __init__(self, step):
        self.evs, self.final = step

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self.evs)

    def close(self):
        pass

    def get_final_message(self):
        return self.final


class FakeClient:
    def __init__(self, steps, raise_=None):
        self.steps, self.raise_, self.requests, self.keys = list(steps), raise_, [], []
        outer = self

        class Msgs:
            def stream(self, **req):
                outer.requests.append(req)
                if outer.raise_ is not None:
                    raise outer.raise_
                return FakeStream(outer.steps.pop(0))

        class Beta:
            messages = Msgs()
        self.beta = Beta()

    def __call__(self, key):          # the client factory
        self.keys.append(key)
        return self


def service(tmp_path, exe, client=None, run_tool=None, port=8770):
    (tmp_path / "state").mkdir(exist_ok=True)
    (tmp_path / "cwd").mkdir(exist_ok=True)
    return C.ChatService(run_tool=run_tool or (lambda n, a, k: {"hits": [{"author": "Marcus, J."}], "tool": n}),
                         port=port, mcp_instructions="RULES", claude=str(exe), state=tmp_path / "state",
                         cwd=tmp_path / "cwd", anthropic_client=client,
                         history=H.History(tmp_path / "hist.sqlite"))


def run(svc, msg, conv=None, **kw):
    evs = []
    rec = svc.turn(msg, conv, None, evs.append, **kw)
    return evs, rec


# ---------------------------------------------------------------- tools table

def test_tools_json_matches_the_fastmcp_server():
    """tools.json is what tools/biblica_mcp.py's FastMCP server lists (gen_tools.py --check)."""
    try:
        from mcp.server.fastmcp import FastMCP  # noqa: F401
    except ImportError:
        pytest.skip("needs the mcp package (uv run --with 'mcp<2')")
    sys.path.insert(0, str(HERE / "providers"))
    import gen_tools
    want = json.dumps(gen_tools.build(), ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    assert (HERE / "providers" / "tools.json").read_text(encoding="utf-8") == want, \
        "tools.json is stale: uv run tools/webapp/providers/gen_tools.py"


def test_dispatch_matches_the_fastmcp_wrappers():
    """For every tool, to_call() passes the same arguments to biblica_mcp as the FastMCP wrapper."""
    try:
        import asyncio
        from mcp.server.fastmcp import FastMCP  # noqa: F401
    except ImportError:
        pytest.skip("needs the mcp package (uv run --with mcp)")
    import biblica_mcp as B
    samples = {"search": {"queries": ["a", "b"], "ref": "Mk 1,1", "k": 3, "lemma": False},
               "read": {"chunk_id": 7, "neighbours": 1}, "positions": {"claim": "x", "k_authors": 4},
               "word_study": {"word": "λόγος", "k": 2}, "passage_map": {"ref": "Mt 5:3", "limit": 9},
               "bible_text": {"ref": "Mk 1,1", "versions": ["kjv"]}, "cite": {"book": "b", "page": "12"}}
    for name, args in samples.items():
        fn, a, kw = T.to_call(name, args)
        got = {}

        def rec(*x, **y):
            got["call"] = (x, y)
            return {}
        orig = getattr(B, fn)
        setattr(B, fn, rec)
        try:
            asyncio.run(B.build_server().call_tool(name, args))
        finally:
            setattr(B, fn, orig)
        assert got["call"] == (tuple(a), kw), name


def test_validate_rejects_unknown_tools_and_arguments():
    assert T.validate("search", {"query": "x"}) is None
    assert "unknown tool" in T.validate("bash", {})
    assert "unknown arguments" in T.validate("search", {"cmd": "rm"})
    assert T.validate("search", {"k": "ten"})
    assert T.validate("word_study", {})                       # word is required


# ---------------------------------------------------------------- anthropic provider

def test_anthropic_answers_with_tools_caching_and_cost(tmp_path, fake_cli):
    exe, rec = fake_cli
    K.set("anthropic", KEY)
    fc = FakeClient([tool_step(("search", {"queries": ["messianic secret"]}),
                               ("read", {"chunk_id": 5, "neighbours": 1})),
                     text_step("Il segreto ", "[Marcus, Mark (2000), p. 179](biblica:abc123@205)")])
    seen = []
    svc = service(tmp_path, exe, fc, run_tool=lambda n, a, k: seen.append((n, a, k)) or {"hits": []})
    evs, r = run(svc, "Bí mật Đấng Messia?", ip="9.9.9.9", lang="vi", ui="2026.11.28")
    kinds = [e["event"] for e in evs]
    assert kinds[-1] == "done" and evs[-1]["provider"] == "anthropic", evs[-3:]
    assert "".join(e["text"] for e in evs if e["event"] == "delta").startswith("Il segreto")
    assert [e["name"] for e in evs if e["event"] == "tool"] == ["search", "read"]
    assert [s[0] for s in seen] == ["tool_search", "tool_read"]
    assert calls(rec) == []                                   # the CLI did not run
    req = fc.requests[0]
    assert req["model"] == "claude-sonnet-5-5" and req["thinking"] == {"type": "adaptive"}
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"} and req["cache_control"]
    fn = [t for t in req["tools"] if "type" not in t]
    assert [t["name"] for t in fn] == list(T.NAMES) + list(T.WEB_NAMES) + list(T.FILE_NAMES)
    assert all(t["eager_input_streaming"] for t in fn)
    ws = [t for t in req["tools"] if t.get("type") == "web_search_20260209"]   # P8.8: domain-held search
    assert len(ws) == 1 and "vatican.va" in ws[0]["allowed_domains"] and ws[0]["max_uses"] == 2
    assert req["fallbacks"] == "default" and AP.FALLBACK_BETA in req["betas"]
    second = fc.requests[1]["messages"]                       # tool results in one user message
    assert second[-1]["role"] == "user" and [b["tool_use_id"] for b in second[-1]["content"]] == ["tu0", "tu1"]
    log = applog.read("chat")[-1]
    assert log["provider"] == "anthropic" and log["billed"] is True and log["model_id"] == "claude-sonnet-5-5"
    assert log["tokens"] == {"input": 1500, "output": 250, "cache_read": 5000, "cache_write": 4000}
    # 1500*2 + 250*10 + 5000*0.1 + 4000*2.5 per million
    assert log["cost_usd"] == pytest.approx((1500 * 2 + 250 * 10 + 5000 * 0.1 + 4000 * 2.5) / 1e6)
    assert [x["name"] for x in log["tool_log"]] == ["search", "read"] and log["lang"] == "vi"
    # history keeps the question, the answer and the cited link
    row = svc.history.conversation(evs[0]["conversation"])[0]
    assert row["question"].startswith("Bí mật") and row["cited"] == ["abc123@205"]
    # the next turn carries the earlier question and answer as plain text
    fc.steps.append(text_step("Poi..."))
    run(svc, "E poi?", evs[0]["conversation"])
    msgs = fc.requests[-1]["messages"]
    assert msgs[0] == {"role": "user", "content": "Bí mật Đấng Messia?"} and msgs[-1]["content"] == "E poi?"


def test_anthropic_tool_cap_answers_limit_reached(tmp_path, fake_cli):
    exe, _ = fake_cli
    K.set("anthropic", KEY)
    many = tool_step(*[("search", {"query": f"q{i}"}) for i in range(C.TOOL_CAP + 2)])
    fc = FakeClient([many, text_step("ok")])
    seen = []
    svc = service(tmp_path, exe, fc, run_tool=lambda n, a, k: seen.append(n) or {})
    evs, _ = run(svc, "many")
    assert len(seen) == C.TOOL_CAP
    res = json.loads(fc.requests[1]["messages"][-1]["content"][-1]["content"])
    assert "tool limit reached" in res["error"]


def test_anthropic_bad_tool_input_gets_an_error_result(tmp_path, fake_cli):
    exe, _ = fake_cli
    K.set("anthropic", KEY)
    fc = FakeClient([tool_step(("search", {"k": "lots"}), ("bash", {"cmd": "id"})), text_step("x")])
    seen = []
    svc = service(tmp_path, exe, fc, run_tool=lambda n, a, k: seen.append(n) or {})
    run(svc, "q")
    assert seen == []
    results = fc.requests[1]["messages"][-1]["content"]
    assert all(r["is_error"] for r in results)


def test_refusal_is_an_error_not_a_fallback(tmp_path, fake_cli):
    exe, rec = fake_cli
    K.set("anthropic", KEY)
    fc = FakeClient([text_step("", stop="refusal")])
    svc = service(tmp_path, exe, fc)
    evs, r = run(svc, "q")
    assert evs[-1]["event"] == "error" and evs[-1]["code"] == "refusal" and calls(rec) == []


def test_auth_error_falls_back_to_the_cli(tmp_path, fake_cli):
    anthropic = pytest.importorskip("anthropic")
    import httpx
    exe, rec = fake_cli
    K.set("anthropic", KEY)
    resp = httpx.Response(401, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    fc = FakeClient([], raise_=anthropic.AuthenticationError("bad key " + KEY, response=resp, body=None))
    svc = service(tmp_path, exe, fc)
    evs, r = run(svc, "q")
    assert evs[-1]["event"] == "done" and evs[-1]["provider"] == "claude_cli"
    assert any(e.get("phase") == "fallback" for e in evs)
    assert len(calls(rec)) == 1 and r["tried"][0] == {"p": "anthropic", "why": "auth"}
    assert KEY not in json.dumps(evs) and KEY not in (tmp_path / "logs").joinpath(
        applog.path("events").name).read_text()


def test_no_key_uses_the_cli_unchanged(tmp_path, fake_cli):
    exe, rec = fake_cli
    fc = FakeClient([])
    svc = service(tmp_path, exe, fc)
    evs, r = run(svc, "q")
    assert evs[-1]["provider"] == "claude_cli" and fc.requests == [] and len(calls(rec)) == 1
    assert svc.info()["provider"] == "claude_cli" and svc.info()["model"] == "sonnet"


def test_a_new_key_applies_without_restart(tmp_path, fake_cli):
    exe, _ = fake_cli
    fc = FakeClient([text_step("api")])
    svc = service(tmp_path, exe, fc)
    assert svc.info()["provider"] == "claude_cli"
    K.set("anthropic", KEY)
    assert svc.info()["provider"] == "anthropic"
    evs, _ = run(svc, "q")
    assert evs[-1]["provider"] == "anthropic" and fc.keys == [KEY]


# ---------------------------------------------------------------- cap and rate limit

def test_daily_cap_falls_back_then_quota_message(tmp_path, fake_cli):
    exe, rec = fake_cli
    K.set("anthropic", KEY)
    A.save_config({"cap_usd_day": 0.01})
    applog.write("chat", {"provider": "anthropic", "billed": True, "cost_usd": 0.02})
    fc = FakeClient([])
    svc = service(tmp_path, exe, fc)
    evs, r = run(svc, "q")
    assert evs[-1]["provider"] == "claude_cli" and fc.requests == []
    assert {"p": "anthropic", "why": "cap"} in r["tried"]
    A.save_config({"cap_usd_day": 0.01, "providers": {"order": ["anthropic"]}})
    evs, r = run(svc, "q")
    assert evs[-1]["event"] == "error" and evs[-1]["code"] == "quota"
    assert "tạm hết hạn mức hôm nay" in evs[-1]["message"]


def test_cli_spend_does_not_count_against_the_cap(tmp_path):
    applog.write("chat", {"provider": "claude_cli", "billed": False, "cost_usd": 50})
    applog.write("chat", {"provider": "anthropic", "billed": True, "cost_usd": 0.5})
    assert applog.Spend().today() == pytest.approx(0.5)


def test_per_ip_hourly_limit_for_public_questions(tmp_path, fake_cli):
    exe, _ = fake_cli
    A.save_config({"ip_per_hour": 2})
    svc = service(tmp_path, exe)
    for _ in range(2):
        evs, _ = run(svc, "q", ip="5.5.5.5", public=True)
        assert evs[-1]["event"] == "done"
    evs, _ = run(svc, "q", ip="5.5.5.5", public=True)
    assert evs[-1]["code"] == "rate"
    assert run(svc, "q", ip="6.6.6.6", public=True)[0][-1]["event"] == "done"
    assert run(svc, "q", ip="5.5.5.5", public=False)[0][-1]["event"] == "done"   # this machine


# ---------------------------------------------------------------- keys

def test_keystore_masks_and_validates(tmp_path):
    assert K.valid("anthropic", "nope")
    with pytest.raises(ValueError):
        K.set("anthropic", "sk-ant-short")
    with pytest.raises(ValueError):
        K.set("anthropic", "sk-ant-" + "x" * 30 + " ; rm -rf /")
    K.set("anthropic", KEY)
    assert K.get("anthropic") == KEY and K.masked("anthropic") == "sk-ant-…a1b2"
    if os.name != "nt":
        assert (tmp_path / "keys" / "anthropic").stat().st_mode & 0o777 == 0o600
    K.delete("anthropic")
    assert K.get("anthropic") is None


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows only")
def test_dpapi_round_trip(tmp_path):
    s = K.DpapiStore(tmp_path)
    s.set("anthropic", KEY)
    assert KEY.encode() not in (tmp_path / "anthropic.dpapi").read_bytes()
    assert s.get("anthropic") == KEY


def test_scrub_removes_keys_from_log_lines():
    applog.event("x", note=f"oops {KEY}", nested={"k": [KEY]})
    text = applog.path("events").read_text()
    assert KEY not in text and "[key]" in text


# ---------------------------------------------------------------- Cloudflare Access JWT

KEYS = json.loads((HERE / "testdata" / "jwt_test_keys.json").read_text())["keys"]
TEAM, AUD, EMAIL = "biblica-test", "aud-tag-123", "owner@example.org"


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def i2b(i: int) -> bytes:
    return i.to_bytes((i.bit_length() + 7) // 8, "big")


def sign(claims: dict, key: str = "good", kid: str = "k1", alg: str = "RS256") -> str:
    k = KEYS[key]
    h = b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    p = b64(json.dumps(claims).encode())
    n = k["n"]
    size = (n.bit_length() + 7) // 8
    t = A.SHA256_PREFIX + hashlib.sha256(f"{h}.{p}".encode()).digest()
    em = b"\x00\x01" + b"\xff" * (size - len(t) - 3) + b"\x00" + t
    s = pow(int.from_bytes(em, "big"), k["d"], n).to_bytes(size, "big")
    return f"{h}.{p}.{b64(s)}"


def jwks_fixture(team):
    assert team == TEAM
    k = KEYS["good"]
    return {"keys": [{"kid": "k1", "kty": "RSA", "alg": "RS256", "n": b64(i2b(k["n"])), "e": b64(i2b(k["e"]))}]}


def claims(**over):
    c = {"aud": [AUD], "email": EMAIL, "exp": time.time() + 600, "iat": time.time(),
         "iss": f"https://{TEAM}.cloudflareaccess.com", "sub": "x"}
    c.update(over)
    return c


ACCESS = {"team": TEAM, "aud": AUD, "emails": [EMAIL]}


@pytest.mark.parametrize("token,why", [
    (lambda: sign(claims()), ""),
    (lambda: sign(claims(), key="other"), "bad signature"),
    (lambda: sign(claims(aud=["someone-else"])), "wrong audience"),
    (lambda: sign(claims(exp=time.time() - 3600)), "expired"),
    (lambda: sign(claims(email="intruder@example.org")), "email not allowed"),
    (lambda: sign(claims(iss="https://evil.cloudflareaccess.com")), "wrong issuer"),
    (lambda: sign(claims(), kid="k9"), "unknown key"),
    (lambda: sign(claims(), alg="none"), "bad algorithm"),
    (lambda: "", "not a JWT"),
])
def test_verify_jwt(token, why):
    email, reason = A.verify_jwt(token(), ACCESS, A.Jwks(jwks_fixture))
    assert reason == why and (email == EMAIL) == (why == "")


def test_verify_jwt_tampered_payload():
    t = sign(claims(email="intruder@example.org")).split(".")
    good = sign(claims()).split(".")
    forged = ".".join([good[0], t[1], good[2]])
    assert A.verify_jwt(forged, ACCESS, A.Jwks(jwks_fixture)) == (None, "bad signature")


def test_verify_jwt_needs_config():
    assert A.verify_jwt(sign(claims()), {}, A.Jwks(jwks_fixture))[1] == "access not configured"


# ---------------------------------------------------------------- the admin HTTP API

@pytest.fixture
def admin_web(tmp_path, monkeypatch, fake_cli):
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path / "lib"))
    (tmp_path / "lib").mkdir()
    W.M.reset()
    exe, rec = fake_cli
    app = W.App(preload=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.make_handler(app, None, ("biblica.test",)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fc = FakeClient([text_step("Il segreto [M](biblica:abc@1)")])
    svc = service(tmp_path, exe, fc, port=srv.server_address[1])
    C.configure(svc)
    A.save_config({"access": ACCESS})
    monkeypatch.setattr(A, "JWKS", A.Jwks(jwks_fixture))
    yield f"http://127.0.0.1:{srv.server_address[1]}", svc, fc
    C.configure(None)
    srv.shutdown()
    W.M.reset()


TUNNEL = {"Host": "biblica.test", "CF-Connecting-IP": "203.0.113.7"}


def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


@pytest.mark.parametrize("hdr", [
    {},                                                                  # missing header
    {"Cf-Access-Jwt-Assertion": "garbage"},
    {"Cf-Access-Jwt-Assertion": "BAD_SIG"},
    {"Cf-Access-Jwt-Assertion": "WRONG_AUD"},
    {"Cf-Access-Jwt-Assertion": "EXPIRED"},
    {"Cf-Access-Jwt-Assertion": "WRONG_EMAIL"},
])
def test_admin_through_the_tunnel_needs_a_valid_jwt(admin_web, hdr):
    base, *_ = admin_web
    toks = {"BAD_SIG": sign(claims(), key="other"), "WRONG_AUD": sign(claims(aud="x")),
            "EXPIRED": sign(claims(exp=time.time() - 999)), "WRONG_EMAIL": sign(claims(email="a@b.c"))}
    hdr = {k: toks.get(v, v) for k, v in hdr.items()}
    for path in ("/admin", "/api/admin/state", "/api/admin/export", "/api/admin/logs"):
        code, _, body = get(base + path, {**TUNNEL, **hdr})
        assert code == 403, (path, hdr)
    code, _, _ = post(base + "/api/admin/key", {"provider": "anthropic", "key": KEY},
                      {**TUNNEL, **hdr, "Origin": "https://biblica.test"})
    assert code == 403 and K.get("anthropic") is None


def test_admin_through_the_tunnel_with_a_good_jwt(admin_web):
    base, svc, _ = admin_web
    h = {**TUNNEL, "Cf-Access-Jwt-Assertion": sign(claims())}
    code, hdr, body = get(base + "/admin", h)
    assert code == 200 and b"Biblica" in body and hdr["X-Frame-Options"] == "DENY"
    code, _, body = get(base + "/api/admin/state", h)
    st = json.loads(body)
    assert code == 200 and st["user"] == EMAIL and st["keys"]["anthropic"] is None
    code, _, out = post(base + "/api/admin/key", {"provider": "anthropic", "key": KEY},
                        {**h, "Origin": "https://biblica.test"})
    assert code == 200 and out["keys"]["anthropic"] == "sk-ant-…a1b2" and KEY not in json.dumps(out)


def test_admin_local_without_jwt_and_key_never_leaks(admin_web, tmp_path):
    base, svc, fc = admin_web
    code, _, out = post(base + "/api/admin/key", {"provider": "anthropic", "key": KEY})
    assert code == 200 and out["keys"]["anthropic"] == "sk-ant-…a1b2"
    code, _, out = post(base + "/api/admin/config", {"order": ["anthropic", "claude_cli"],
                                                     "cap_usd_day": 3, "ip_per_hour": 7})
    assert code == 200 and out["cap_usd_day"] == 3 and out["ip_per_hour"] == 7
    assert post(base + "/api/admin/config", {"model": "gpt-9"})[0] == 400
    code, _, data = post(base + "/api/chat", {"message": "Who is Marcus?"}, raw=True)
    evs = sse(data)
    assert evs[-1][0] == "done" and evs[-1][1]["provider"] == "anthropic"
    turn = evs[-1][1]["turn"]
    assert post(base + "/api/chat/feedback", {"turn": turn, "rating": -1, "comment": "thiếu trích dẫn"})[0] == 200
    assert post(base + "/api/chat/feedback", {"turn": "f" * 32, "rating": 1})[0] == 404
    assert post(base + "/api/chat/feedback", {"turn": turn, "rating": 5})[0] == 400
    code, _, body = get(base + "/api/admin/history?rating=down")
    rows = json.loads(body)["rows"]
    assert len(rows) == 1 and rows[0]["down"] == 1
    code, _, body = get(base + f"/api/admin/conversation?id={rows[0]['conv']}")
    t = json.loads(body)["turns"][0]
    assert t["comment"] == "thiếu trích dẫn" and "ip_hash" not in t
    code, hdr, body = get(base + "/api/admin/export")
    line = json.loads(body.decode().splitlines()[0])
    assert line["v"] == 1 and line["turns"][0]["feedback"]["rating"] == -1 and "ip_hash" not in body.decode()
    code, _, body = get(base + "/api/admin/usage?days=30")
    u = json.loads(body)
    assert u["today"]["turns"] == 1 and u["today"]["cost_usd"] > 0
    code, _, body = get(base + "/api/admin/logs?kind=events&days=1")
    assert any(r.get("action") == "key_set" for r in json.loads(body)["rows"])
    # the key appears in no response, no log, no history, no conversation file
    for path in ("/api/admin/state", "/api/admin/usage", "/api/admin/logs?kind=chat",
                 "/api/admin/logs?kind=events", "/api/admin/history", "/api/admin/export?all=1",
                 "/api/chat/info"):
        assert KEY not in get(base + path)[2].decode(), path
    for p in list((tmp_path / "logs").rglob("*")) + list((tmp_path / "state").rglob("*")) + [tmp_path / "admin.json"]:
        if p.is_file():
            assert KEY.encode() not in p.read_bytes(), p
    # the fake client got the key (it is used), and Test reports latency and cost
    fc.steps.append(text_step("the Biblica test works.", usage={"input_tokens": 20, "output_tokens": 9}))
    code, _, out = post(base + "/api/admin/test", {"provider": "anthropic"})
    assert code == 200 and out["ok"] and out["latency_s"] >= 0 and out["cost_usd"] > 0
    assert post(base + "/api/admin/key/delete", {"provider": "anthropic"})[1] and K.get("anthropic") is None


def test_history_opt_out_saves_nothing(admin_web):
    base, svc, fc = admin_web
    code, _, data = post(base + "/api/chat", {"message": "private", "save": False}, raw=True)
    evs = sse(data)
    assert evs[-1][1]["saved"] is False
    assert json.loads(get(base + "/api/admin/history")[2])["rows"] == []
    conv = json.loads((svc.state / "conversations.json").read_text())
    assert "private" not in json.dumps(conv)


def test_forget_deletes_a_conversation(admin_web):
    base, svc, fc = admin_web
    evs = sse(post(base + "/api/chat", {"message": "remember me"}, raw=True)[2])
    cid = evs[0][1]["conversation"]
    assert post(base + "/api/chat/forget", {"conversation": cid})[2] == {"forgotten": 1}
    assert svc.history.conversation(cid) == []


def test_export_channel_is_off_by_default(tmp_path):
    hist = H.History(tmp_path / "h.sqlite")
    hist.add_turn("a" * 32, "c" * 20, "q", "a")
    hist.feedback("a" * 32, 1)
    assert A.maybe_export(hist) is None
    A.save_config({"export": {"onedrive": True, "dir": str(tmp_path / "od")}})
    out = A.maybe_export(hist)
    assert out and json.loads(out.read_text().splitlines()[0])["turns"][0]["feedback"]["rating"] == 1


def test_log_retention_deletes_old_days(tmp_path):
    from datetime import date, timedelta
    d = applog.log_dir()
    old = d / f"chat-{(date.today() - timedelta(days=applog.RETAIN_DAYS + 1)).isoformat()}.jsonl"
    keep = d / f"chat-{(date.today() - timedelta(days=applog.RETAIN_DAYS - 1)).isoformat()}.jsonl"
    old.write_text("{}\n")
    keep.write_text("{}\n")
    applog._pruned.clear()
    applog.write("chat", {"x": 1})
    assert not old.exists() and keep.exists()


def calls(rec: Path) -> list[dict]:
    return [json.loads(x) for x in rec.read_text().splitlines()] if rec.exists() else []


# ---------------------------------------------------------------- P8.3n: chat readiness in /api/status

def auth_cli(tmp_path, code: int) -> tuple[Path, Path]:
    """A fake `claude` whose `auth status` exits with `code` (read from a file) and counts calls."""
    exe, n, c = tmp_path / "claude_auth.py", tmp_path / "auth_calls", tmp_path / "auth_code"
    c.write_text(str(code))
    exe.write_text("import sys, pathlib\n"
                   f"n = pathlib.Path({str(n)!r}); n.write_text(str(int(n.read_text() or 0) + 1) if n.exists() else '1')\n"
                   f"sys.exit(int(pathlib.Path({str(c)!r}).read_text()) if sys.argv[1:3] == ['auth', 'status'] else 9)\n")
    return exe, n


def test_readiness_cli_logged_in_is_cached(tmp_path):
    exe, n = auth_cli(tmp_path, 0)
    svc = service(tmp_path, exe)
    r = svc.readiness()
    assert r["provider"] == "claude_cli" and r["ready"] is True and r["cli_logged_in"] is True
    assert r["note"] == "" and [p["name"] for p in r["providers"]] == ["anthropic", "openai", "gemini", "claude_cli"]
    assert svc.readiness()["cli_logged_in"] is True and n.read_text() == "1"   # 60 s cache


def test_readiness_cli_logged_out_then_refreshed_in_background(tmp_path):
    exe, n = auth_cli(tmp_path, 1)
    svc = service(tmp_path, exe)
    r = svc.readiness()
    assert r["ready"] is False and r["cli_logged_in"] is False and "claude auth login" in r["note"]
    (tmp_path / "auth_code").write_text("0")                    # the operator logs in
    cli = svc.providers["claude_cli"]
    cli._auth = (time.time() - cli.AUTH_TTL_S - 1, False)        # cache expired
    assert svc.readiness()["cli_logged_in"] is False             # stale value, no wait
    for _ in range(100):
        if cli._auth[1] is True:
            break
        time.sleep(0.05)
    r2 = svc.readiness()          # P8.3p: a logged-out CLI is skipped in the order, then back
    assert r["providers"][-1] == {"name": "claude_cli", "ok": False, "why": "the claude CLI is not logged in"}
    assert r2["provider"] == "claude_cli" and r2["ready"] is True and r2["cli_logged_in"] is True
    assert r2["note"] == "" and r2["providers"][-1]["ok"] is True
    assert n.read_text() == "2"


def test_readiness_unknown_and_api_key(tmp_path):
    exe, _ = auth_cli(tmp_path, 7)                               # odd exit code: unknown
    fc = FakeClient([])
    svc = service(tmp_path, exe, fc)
    r = svc.readiness()
    assert r["ready"] is True and r["cli_logged_in"] is None and "not checked" in r["note"]
    K.set("anthropic", "sk-ant-test-0000000000a1b2")
    r = svc.readiness()
    assert r["provider"] == "anthropic" and r["ready"] is True and r["note"] == ""
    assert "sk-ant" not in json.dumps(r)


def test_readiness_no_cli(tmp_path, monkeypatch):
    from providers import claude_cli as CC
    svc = service(tmp_path, tmp_path / "unused")
    svc.providers["claude_cli"].claude = None
    monkeypatch.setattr(CC.OSC, "find_exe", lambda *a, **k: None)
    r = svc.readiness()
    assert r["provider"] is None and r["ready"] is False and r["cli_logged_in"] is None
    assert "not installed" in r["note"]


def test_api_status_has_chat(admin_web, monkeypatch):
    base, svc, _ = admin_web
    monkeypatch.setattr(svc.providers["claude_cli"], "_probe_auth", lambda: True)
    code, _, body = get(base + "/api/status")
    chat = json.loads(body)["chat"]
    assert chat["provider"] == "claude_cli" and chat["ready"] is True and chat["cli_logged_in"] is True
    C.configure(None)
    assert json.loads(get(base + "/api/status")[2])["chat"]["note"] == "chat is off"
    C.configure(svc)
