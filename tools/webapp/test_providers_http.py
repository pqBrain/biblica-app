# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "anthropic>=2.14,<3", "jsonschema>=4"]
# ///
"""Tests of P8.3p: the OpenAI, Gemini and OpenAI-compatible providers (plain HTTPS, SSE), the
Settings > AI endpoints, and the "no AI ready" / slash-command handling of the chat.

    uv run --with pytest --with requests --with pypdfium2 --with pillow --with jsonschema \
        --with anthropic pytest tools/webapp/test_providers_http.py

No real API call and no real key: a FakeTransport replays scripted SSE events and records each
request (URL, headers, body), so the tests check the wire format the vendors document
(OpenAI Responses and Chat Completions, Gemini generateContent), the tool-call round trip and
that a key travels only in a request header.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import textwrap
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import admin as A  # noqa: E402
import chat as C  # noqa: E402
import keystore as K  # noqa: E402
import server as W  # noqa: E402
from providers import http as HT  # noqa: E402
from providers import gemini_api as G  # noqa: E402
from providers import openai_api as O  # noqa: E402
from providers.base import TurnContext  # noqa: E402
from test_admin_ai import TUNNEL, get  # noqa: E402
from test_chat import post, sse  # noqa: E402

OKEY = "sk-proj-" + "Qw7" * 20 + "c3d4"
GKEY = "AIzaSy" + "Gm4" * 11 + "e5f6"


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("BIBLICA_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BIBLICA_ADMIN_CONFIG", str(tmp_path / "admin.json"))
    monkeypatch.setenv("BIBLICA_KEYSTORE", "file:" + str(tmp_path / "keys"))
    monkeypatch.setenv("BIBLICA_CHAT_HISTORY", "0")
    K.reset()
    yield
    K.reset()


# ---------------------------------------------------------------- a fake transport

class FakeStream:
    def __init__(self, events):
        self.events, self.closed = events, False

    def __iter__(self):
        for e in self.events:
            if self.closed:
                return
            yield e

    def close(self):
        self.closed = True


class FakeTransport:
    """Each sse()/json() call takes the next scripted answer: a list of SSE payloads, a dict
    (JSON answer) or an exception to raise."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def _next(self, method, url, headers, body):
        self.requests.append({"method": method, "url": url, "headers": dict(headers),
                              "body": json.loads(json.dumps(body))})
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    def sse(self, url, headers, body, timeout=120):
        return FakeStream(self._next("POST", url, headers, body))

    def json(self, method, url, headers, body=None, timeout=30):
        return self._next(method, url, headers, body)


def ctx_for(tmp_path, message="Who is Marcus?", tool_out=None, pairs=None):
    evs, calls = [], []

    def call_tool(name, args):
        calls.append((name, args))
        return tool_out or {"hits": [{"author": "Marcus, J.", "page": 179}]}
    import time
    c = TurnContext(turn="t1", message=message, model="sonnet", emit=evs.append, call_tool=call_tool,
                    cancelled=lambda: False, deadline=time.time() + 60, prompt="SYSTEM PROMPT",
                    pairs=pairs or [])
    return c, evs, calls


def no_key_anywhere(fake: FakeTransport, key: str) -> None:
    for r in fake.requests:
        assert key not in r["url"] and key not in json.dumps(r["body"]), r["url"]


# ---------------------------------------------------------------- OpenAI (Responses API)

def openai_tool_step():
    reasoning = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "ENC=="}
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "search",
            "arguments": json.dumps({"queries": ["messianic secret"], "ref": "Mk 8,27-30"})}
    return [{"type": "response.output_item.added", "item": {"type": "reasoning"}},
            {"type": "response.output_item.added", "item": {"type": "function_call", "name": "search"}},
            {"type": "response.function_call_arguments.delta", "delta": "{\"quer"},
            {"type": "response.completed", "response": {
                "status": "completed", "model": "gpt-6.2-sol", "output": [reasoning, call],
                "usage": {"input_tokens": 4000, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 3000}}}}]


def openai_text_step(*parts, status="completed", why=None):
    evs = [{"type": "response.output_text.delta", "delta": p} for p in parts]
    resp = {"status": status, "model": "gpt-6.2-sol",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "".join(parts)}]}],
            "usage": {"input_tokens": 5000, "output_tokens": 300, "input_tokens_details": {"cached_tokens": 4000}}}
    if why:
        resp["incomplete_details"] = {"reason": why}
    evs.append({"type": "response.completed" if status == "completed" else "response.incomplete", "response": resp})
    return evs


def test_openai_tool_round_trip(tmp_path):
    K.set("openai", OKEY)
    fake = FakeTransport(openai_tool_step(), openai_text_step("Il ", "segreto [M](biblica:abc@1)"))
    ctx, evs, calls = ctx_for(tmp_path, pairs=[["earlier q", "earlier a"]])
    res = O.OpenAiApi(fake).run(ctx, {"providers": {"openai": {"effort": "low"}}, "tool_cap": 10})
    assert res.error is None and res.text == "Il segreto [M](biblica:abc@1)"
    assert calls == [("search", {"queries": ["messianic secret"], "ref": "Mk 8,27-30"})]
    r1, r2 = fake.requests
    assert r1["url"] == "https://api.openai.com/v1/responses" and r1["headers"]["Authorization"] == f"Bearer {OKEY}"
    b = r1["body"]
    assert b["model"] == "gpt-6.2-sol" and b["instructions"] == "SYSTEM PROMPT" and b["stream"] is True
    assert b["store"] is False and b["reasoning"] == {"effort": "low"}
    assert b["input"][:2] == [{"role": "user", "content": "earlier q"}, {"role": "assistant", "content": "earlier a"}]
    assert {t["name"] for t in b["tools"]} >= {"search", "read", "cite"} and b["tools"][0]["type"] == "function"
    # the step's output items go back unchanged and in order, then the tool result
    tail = r2["body"]["input"][-3:]
    assert tail[0]["type"] == "reasoning" and tail[0]["encrypted_content"] == "ENC=="
    assert tail[1]["call_id"] == "call_1" and tail[2]["type"] == "function_call_output"
    assert tail[2]["call_id"] == "call_1" and json.loads(tail[2]["output"])["hits"][0]["page"] == 179
    names = [e["event"] for e in evs]
    assert "tool" in names and "tool_done" in names and names.count("delta") >= 2
    assert res.usage == {"input": 2000, "output": 400, "cache_read": 7000, "cache_write": 0}
    assert res.billed and res.cost_usd and res.cost_usd > 0 and res.model_id == "gpt-6.2-sol"
    no_key_anywhere(fake, OKEY)


def test_openai_errors_are_classified(tmp_path):
    K.set("openai", OKEY)
    for exc, code in [(HT.HttpError(401, "invalid_api_key", "Incorrect API key provided: sk-pr***"), "auth"),
                      (HT.HttpError(429, "insufficient_quota", "You exceeded your current quota"), "no_credit"),
                      (HT.HttpError(429, "rate_limit_exceeded", "Rate limit reached"), "rate_limited"),
                      (HT.HttpError(404, "model_not_found", ""), "bad_request"),
                      (HT.HttpError(503, "server_is_overloaded", ""), "overloaded"),
                      (HT.NetError(), "connection")]:
        ctx, _, _ = ctx_for(tmp_path)
        res = O.OpenAiApi(FakeTransport(exc)).run(ctx, {})
        assert res.error == code and OKEY not in res.message, (exc, res)
    ctx, _, _ = ctx_for(tmp_path)
    res = O.OpenAiApi(FakeTransport(openai_text_step("cut", status="incomplete", why="max_output_tokens"))).run(ctx, {})
    assert res.error == "max_tokens" and res.text == "cut"


def test_openai_tool_cap_answers_limit(tmp_path):
    K.set("openai", OKEY)
    fake = FakeTransport(*[openai_tool_step() for _ in range(3)], openai_text_step("done"))
    ctx, evs, calls = ctx_for(tmp_path)
    res = O.OpenAiApi(fake).run(ctx, {"tool_cap": 2})
    assert res.error is None and len(calls) == 2 and res.extra["calls"] == 3
    last_out = json.loads(fake.requests[3]["body"]["input"][-1]["output"])
    assert "tool limit reached" in last_out["error"]


def test_openai_bad_tool_arguments_get_an_error_result(tmp_path):
    K.set("openai", OKEY)
    step = openai_tool_step()
    step[-1]["response"]["output"][1]["arguments"] = "{not json"
    fake = FakeTransport(step, openai_text_step("ok"))
    ctx, evs, calls = ctx_for(tmp_path)
    O.OpenAiApi(fake).run(ctx, {})
    assert calls == [] and "not valid JSON" in fake.requests[1]["body"]["input"][-1]["output"]


def test_openai_test_button(tmp_path):
    K.set("openai", OKEY)
    fake = FakeTransport({"model": "gpt-6.2-sol", "output": [{"type": "message", "content": [
        {"type": "output_text", "text": "The Biblica test works."}]}], "usage": {"input_tokens": 20, "output_tokens": 8}})
    out = O.OpenAiApi(fake).test({})
    assert out["ok"] and out["reply"] == "The Biblica test works." and out["cost_usd"] > 0
    assert fake.requests[0]["body"]["store"] is False
    out = O.OpenAiApi(FakeTransport(HT.HttpError(401, "invalid_api_key", ""))).test({})
    assert out == {**out, "ok": False, "code": "auth"}


# ---------------------------------------------------------------- Gemini (generateContent)

def gemini_tool_step():
    return [{"candidates": [{"content": {"role": "model", "parts": [
        {"functionCall": {"name": "search", "args": {"queries": ["αὐτομάτη"], "ref": "Mk 4,28"}, "id": "fc-1"},
         "thoughtSignature": "SIG-A"}]}, "finishReason": "STOP"}],
             "usageMetadata": {"promptTokenCount": 3000, "candidatesTokenCount": 40, "thoughtsTokenCount": 60,
                               "cachedContentTokenCount": 1000}, "modelVersion": "gemini-3.8-flash"}]


def gemini_text_step(*parts, finish="STOP"):
    evs = [{"candidates": [{"content": {"role": "model", "parts": [{"text": p}]}}]} for p in parts]
    evs[-1]["candidates"][0]["finishReason"] = finish
    evs[-1]["usageMetadata"] = {"promptTokenCount": 4000, "candidatesTokenCount": 200}
    return evs


def test_gemini_schema_conversion():
    from providers import tools as T
    s = G.to_gemini_schema(next(t for t in T.tools() if t["name"] == "search")["input_schema"])
    blob = json.dumps(s)
    assert '"default"' not in blob and '"anyOf"' not in blob and "additionalProperties" not in blob
    assert s["properties"]["queries"] == {"items": {"type": "string"}, "type": "array", "nullable": True}
    assert s["properties"]["k"] == {"type": "integer"}
    # a property named "title" (cite) is kept: only schema keywords are dropped
    cite = G.to_gemini_schema({"type": "object", "properties": {"title": {"type": "string", "title": "Title"}}})
    assert cite == {"type": "object", "properties": {"title": {"type": "string"}}}


def test_gemini_tool_round_trip_keeps_thought_signatures(tmp_path):
    K.set("gemini", GKEY)
    fake = FakeTransport(gemini_tool_step(), gemini_text_step("La ", "terra [M](biblica:x@2)"))
    ctx, evs, calls = ctx_for(tmp_path, pairs=[["q0", "a0"]])
    res = G.GeminiApi(fake).run(ctx, {"providers": {"gemini": {"model": "gemini-4-carbon", "effort": "high"}}})
    assert res.error is None and res.text == "La terra [M](biblica:x@2)"
    assert calls == [("search", {"queries": ["αὐτομάτη"], "ref": "Mk 4,28"})]
    r1, r2 = fake.requests
    assert r1["url"] == ("https://generativelanguage.googleapis.com/v1beta/models/gemini-4-carbon"
                         ":streamGenerateContent?alt=sse")
    assert r1["headers"] == {"x-goog-api-key": GKEY}
    b = r1["body"]
    assert b["systemInstruction"] == {"parts": [{"text": "SYSTEM PROMPT"}]}
    assert b["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "high"}
    assert b["contents"][0] == {"role": "user", "parts": [{"text": "q0"}]} and b["contents"][1]["role"] == "model"
    assert len(b["tools"][0]["functionDeclarations"]) == 11         # 7 library + 2 web tools (P8.8) + make_file, file_content (P8.9)
    model_turn, user_turn = r2["body"]["contents"][-2:]
    assert model_turn["role"] == "model" and model_turn["parts"][0]["thoughtSignature"] == "SIG-A"
    fr = user_turn["parts"][0]["functionResponse"]
    assert user_turn["role"] == "user" and fr["name"] == "search" and fr["id"] == "fc-1"
    assert fr["response"]["hits"][0]["author"] == "Marcus, J."
    assert res.usage == {"input": 6000, "output": 300, "cache_read": 1000, "cache_write": 0}
    assert res.cost_usd and res.cost_usd > 0
    no_key_anywhere(fake, GKEY)


def test_gemini_retries_without_thinking_level(tmp_path):
    K.set("gemini", GKEY)
    fake = FakeTransport(HT.HttpError(400, "INVALID_ARGUMENT", "thinking_level is not supported for this model"),
                         gemini_text_step("ok"))
    ctx, _, _ = ctx_for(tmp_path)
    res = G.GeminiApi(fake).run(ctx, {})
    assert res.error is None and res.text == "ok"
    assert "thinkingConfig" not in fake.requests[1]["body"]["generationConfig"]


def test_gemini_errors_and_refusal(tmp_path):
    K.set("gemini", GKEY)
    for exc, code in [(HT.HttpError(400, "INVALID_ARGUMENT API_KEY_INVALID", "API key not valid."), "auth"),
                      (HT.HttpError(429, "RESOURCE_EXHAUSTED", "Quota exceeded"), "rate_limited"),
                      (HT.HttpError(403, "PERMISSION_DENIED", ""), "auth")]:
        ctx, _, _ = ctx_for(tmp_path)
        assert G.GeminiApi(FakeTransport(exc)).run(ctx, {}).error == code
    ctx, _, _ = ctx_for(tmp_path)
    blocked = [{"promptFeedback": {"blockReason": "SAFETY"}}]
    assert G.GeminiApi(FakeTransport(blocked)).run(ctx, {}).error == "refusal"


def test_gemini_test_button(tmp_path):
    K.set("gemini", GKEY)
    fake = FakeTransport({"candidates": [{"content": {"parts": [{"text": "The Biblica test works."}]}}],
                          "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 6},
                          "modelVersion": "gemini-3.8-flash"})
    out = G.GeminiApi(fake).test({})
    assert out["ok"] and out["model"] == "gemini-3.8-flash" and "tools" not in fake.requests[0]["body"]
    assert fake.requests[0]["url"].endswith("/models/gemini-3.8-flash:generateContent")


# ---------------------------------------------------------------- OpenAI-compatible (Chat Completions)

def compat_tool_step():
    return [{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "type": "function",
                                                    "function": {"name": "read", "arguments": "{\"book\": "}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "\"abc\"}"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 1, "function": {"name": "cite", "arguments": "{\"book\":\"abc\"}"}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
            {"choices": [], "usage": {"prompt_tokens": 900, "completion_tokens": 30}}]


def test_compat_assembles_fragmented_tool_calls(tmp_path):
    cfg = {"providers": {"openai_compat": {"base_url": "http://127.0.0.1:1234/v1", "model": "local-model"}}}
    fake = FakeTransport(compat_tool_step(),
                         [{"choices": [{"delta": {"content": "Risposta"}}]}, {"choices": [{"delta": {}, "finish_reason": "stop"}]}])
    ctx, evs, calls = ctx_for(tmp_path)
    p = O.OpenAiCompat(fake)
    assert p.available(cfg) == (True, "") and p.available({}) == (False, "no base URL")
    res = p.run(ctx, cfg)
    assert res.error is None and res.text == "Risposta" and calls == [("read", {"book": "abc"}), ("cite", {"book": "abc"})]
    r1, r2 = fake.requests
    assert r1["url"] == "http://127.0.0.1:1234/v1/chat/completions" and "Authorization" not in r1["headers"]
    assert r1["body"]["messages"][0] == {"role": "system", "content": "SYSTEM PROMPT"}
    assert r1["body"]["tools"][0]["type"] == "function" and "parameters" in r1["body"]["tools"][0]["function"]
    a, t1, t2 = r2["body"]["messages"][-3:]
    assert a["role"] == "assistant" and [c["function"]["name"] for c in a["tool_calls"]] == ["read", "cite"]
    assert a["tool_calls"][0]["id"] == "c1" and a["tool_calls"][1]["id"].startswith("call_")
    assert t1 == {**t1, "role": "tool", "tool_call_id": "c1"} and t2["tool_call_id"] == a["tool_calls"][1]["id"]
    assert res.usage["input"] == 900 and res.cost_usd is None and not res.billed


# ---------------------------------------------------------------- SSE parsing and errors

class Raw:
    def __init__(self, lines):
        self.lines = [x.encode() for x in lines]

    def __iter__(self):
        return iter(self.lines)

    def close(self):
        pass


def test_sse_parser():
    raw = Raw([": keep-alive\n", "event: response.output_text.delta\n",
               'data: {"type": "response.output_text.delta", "delta": "a"}\n', "\n",
               'data: {"x":\n', 'data: 1}\n', "\n", "data: not json\n", "\n", "data: [DONE]\n", "\n",
               'data: {"after": "done"}\n', "\n"])
    out = list(HT.SseStream(raw))
    assert out == [{"type": "response.output_text.delta", "delta": "a", "_event": "response.output_text.delta"},
                   {"x": 1}]


def test_error_body_parsing():
    e = HT._error_of(400, json.dumps({"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT",
                                               "details": [{"reason": "API_KEY_INVALID"}]}}).encode())
    assert HT.classify(e, "Gemini") == ("auth", "Gemini refused the API key")
    e = HT._error_of(429, json.dumps({"error": {"message": "quota", "type": "insufficient_quota", "code": None}}).encode())
    assert HT.classify(e, "OpenAI")[0] == "no_credit"
    assert HT.classify(HT._error_of(500, b"<html>"), "X")[0] == "server"


def test_transport_against_a_local_server():
    """The real urllib transport: SSE through HTTP, an HTTP error with a JSON body."""
    from http.server import BaseHTTPRequestHandler
    seen = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            seen["auth"] = self.headers.get("Authorization")
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if body.get("fail"):
                b = json.dumps({"error": {"message": "Incorrect API key", "code": "invalid_api_key"}}).encode()
                self.send_response(401)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for i in range(3):
                self.wfile.write(f'data: {{"n": {i}}}\n\n'.encode())
            self.wfile.write(b"data: [DONE]\n\n")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/x"
    try:
        tr = HT.Transport()
        assert [e["n"] for e in tr.sse(url, {"Authorization": "Bearer k"}, {})] == [0, 1, 2]
        assert seen["auth"] == "Bearer k"
        with pytest.raises(HT.HttpError) as ei:
            tr.sse(url, {}, {"fail": True})
        assert ei.value.status == 401 and HT.classify(ei.value, "OpenAI")[0] == "auth"
        with pytest.raises(HT.NetError):
            tr.json("POST", "http://127.0.0.1:1/none", {}, {}, timeout=2)
    finally:
        srv.shutdown()


# ---------------------------------------------------------------- the chat service

NOLOGIN = textwrap.dedent("""\
    #!{py}
    import json, sys
    sys.stdin.read()
    if sys.argv[1:3] == ["auth", "status"]:
        sys.exit(1)
    def out(e):
        print(json.dumps(e), flush=True)
    out({{"type": "system", "subtype": "init", "session_id": "s", "model": "claude-sonnet-test", "mcp_servers": []}})
    out({{"type": "assistant", "message": {{"model": "<synthetic>", "content": [
        {{"type": "text", "text": "Not logged in \\u00b7 Please run /login"}}]}}, "error": "authentication_failed"}})
    out({{"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in \\u00b7 Please run /login"}})
""")


def svc_with(tmp_path, transport, cli_script=NOLOGIN):
    exe = tmp_path / "claude_fake.py"
    exe.write_text(cli_script.format(py=sys.executable))
    exe.chmod(0o755)
    for d in ("state", "cwd"):
        (tmp_path / d).mkdir(exist_ok=True)
    return C.ChatService(run_tool=lambda n, a, k: {"hits": [], "tool": n}, port=8770, mcp_instructions="RULES",
                         claude=str(exe), state=tmp_path / "state", cwd=tmp_path / "cwd", http_transport=transport)


def turn(svc, msg):
    evs = []
    rec = svc.turn(msg, None, None, evs.append)
    return [e for e in evs if e.get("event") != "ping"], rec


def test_cli_not_logged_in_gives_the_setup_message_not_the_raw_text(tmp_path):
    svc = svc_with(tmp_path, FakeTransport())
    evs, rec = turn(svc, "αὐτομάτη in Mk 4:28: how is it explained?")
    assert not any(e["event"] == "delta" for e in evs), evs            # "Not logged in" never shown as an answer
    assert evs[-1]["event"] == "error" and evs[-1]["code"] == "no_provider"
    assert "Cài đặt > AI" in evs[-1]["message"] and "/login" not in evs[-1]["message"]
    assert rec["error"] == "no_provider"
    # the CLI is now known to be logged out: the next turn skips it without starting it
    assert svc.providers["claude_cli"].available({}) == (False, "the claude CLI is not logged in")
    evs, _ = turn(svc, "again")
    assert evs[-1]["code"] == "no_provider"


def test_slash_commands_are_not_sent_to_a_model(tmp_path):
    fake = FakeTransport()
    svc = svc_with(tmp_path, fake)
    for cmd in ("/login", "/help", "/model opus"):
        evs, rec = turn(svc, cmd)
        assert evs == [{"event": "error", "code": "command", "message": C.COMMAND_MSG}] and rec["error"] == "command"
    assert fake.requests == []
    assert not C.SLASH_RX.fullmatch("Mt 16,18 / Mk 8,29: who is the rock?")


def test_a_gemini_key_answers_when_the_cli_is_logged_out(tmp_path):
    K.set("gemini", GKEY)
    fake = FakeTransport(gemini_text_step("Risposta"))
    svc = svc_with(tmp_path, fake)
    evs, rec = turn(svc, "q")
    assert evs[-1]["event"] == "done" and evs[-1]["provider"] == "gemini" and rec["provider"] == "gemini"
    assert "".join(e["text"] for e in evs if e["event"] == "delta") == "Risposta"
    info = svc.info()
    assert info["provider"] == "gemini" and info["model"] == "gemini-3.8-flash"


def test_openai_falls_back_to_gemini_on_a_refused_key(tmp_path):
    K.set("openai", OKEY)
    K.set("gemini", GKEY)
    fake = FakeTransport(HT.HttpError(401, "invalid_api_key", "Incorrect API key"), gemini_text_step("ok"))
    svc = svc_with(tmp_path, fake)
    evs, rec = turn(svc, "q")
    assert evs[-1]["provider"] == "gemini" and {"p": "openai", "why": "auth"} in rec["tried"]
    assert any(e.get("phase") == "fallback" for e in evs)


# ---------------------------------------------------------------- keys and the admin endpoints

def test_keystore_file_permissions_and_names(tmp_path):
    K.set("openai", OKEY)
    K.set("gemini", GKEY)
    K.set("openai_compat", "lm-studio")
    d = tmp_path / "keys"
    if os.name != "nt":
        assert stat.S_IMODE(d.stat().st_mode) == 0o700
        for f in d.iterdir():
            assert stat.S_IMODE(f.stat().st_mode) == 0o600, f
    assert K.masked("openai") == "sk-proj…c3d4" and K.masked("gemini") == "AIz…e5f6"
    with pytest.raises(ValueError):
        K.set("openai", "not-an-openai-key-but-long-enough")
    with pytest.raises(ValueError):
        K.set("gemini", "short")


def test_admin_config_per_provider(tmp_path):
    out = A.update_config({"provider_cfg": {"provider": "gemini", "model": "gemini-4-carbon", "effort": "low"}})
    assert out["providers"]["gemini"] == {"model": "gemini-4-carbon", "effort": "low"}
    for bad in ({"provider": "gemini", "model": "x y"}, {"provider": "nope"}, {"provider": "openai", "effort": "max"},
                {"provider": "openai_compat", "base_url": "ftp://x"}, {"provider": "anthropic", "model": "gpt-6"}):
        with pytest.raises(ValueError):
            A.update_config({"provider_cfg": bad})
    out = A.update_config({"provider_cfg": {"provider": "openai_compat", "base_url": "http://127.0.0.1:1234/v1/",
                                            "model": "qwen3"}})
    assert out["providers"]["openai_compat"]["base_url"] == "http://127.0.0.1:1234/v1"
    assert A.order(out) == ["anthropic", "openai", "gemini", "openai_compat", "claude_cli"]
    A.update_config({"order": ["claude_cli"]})
    A.add_to_order("gemini")                                  # a key saved for a provider not in the order
    assert A.order(A.load_config()) == ["gemini", "claude_cli"]


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path / "lib"))
    (tmp_path / "lib").mkdir()
    W.M.reset()
    app = W.App(preload=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.make_handler(app, None, ("biblica.test",)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fake = FakeTransport()
    svc = svc_with(tmp_path, fake)
    C.configure(svc)
    yield f"http://127.0.0.1:{srv.server_address[1]}", svc, fake
    C.configure(None)
    srv.shutdown()
    W.M.reset()


def test_key_endpoints_are_403_through_the_tunnel(web):
    base, _, _ = web
    for path, body in (("/api/admin/key", {"provider": "openai", "key": OKEY}),
                       ("/api/admin/config", {"provider_cfg": {"provider": "gemini", "model": "gemini-4-carbon"}}),
                       ("/api/admin/test", {"provider": "openai"}),
                       ("/api/admin/key/delete", {"provider": "openai"})):
        code, _, _ = post(base + path, body, {**TUNNEL, "Origin": "https://biblica.test"})
        assert code == 403, path
    assert get(base + "/api/admin/state", TUNNEL)[0] == 403
    assert K.get("openai") is None


def test_settings_ai_flow_local(web, tmp_path):
    base, svc, fake = web
    code, _, st = post(base + "/api/admin/key", {"provider": "openai", "key": OKEY})
    assert code == 200 and st["keys"]["openai"] == "sk-proj…c3d4" and OKEY not in json.dumps(st)
    assert st["provider_models"]["openai"][0] == "gpt-6.2-sol" and "gemini" in st["provider_cfg"]
    fake.answers.append({"model": "gpt-6.2-sol", "output": [], "usage": {"input_tokens": 9, "output_tokens": 3}})
    code, _, out = post(base + "/api/admin/test", {"provider": "openai"})
    assert code == 200 and out["ok"] and out["model"] == "gpt-6.2-sol"
    fake.answers.append(HT.HttpError(401, "invalid_api_key", f"Incorrect API key provided: {OKEY}"))
    code, _, out = post(base + "/api/admin/test", {"provider": "openai"})
    assert code == 200 and out["ok"] is False and out["code"] == "auth" and OKEY not in json.dumps(out)
    # the answer path: /api/chat with OpenAI, the key in no response, log or state file
    fake.answers.append(openai_text_step("Risposta"))
    code, _, data = post(base + "/api/chat", {"message": "q"}, raw=True)
    assert sse(data)[-1][1]["provider"] == "openai"
    for path in ("/api/admin/state", "/api/admin/logs?kind=chat", "/api/admin/logs?kind=events", "/api/chat/info"):
        assert OKEY not in get(base + path)[2].decode(), path
    for p in list((tmp_path / "logs").rglob("*")) + list((tmp_path / "state").rglob("*")) + [tmp_path / "admin.json"]:
        if p.is_file():
            assert OKEY.encode() not in p.read_bytes(), p
    assert post(base + "/api/admin/key/delete", {"provider": "openai"})[0] == 200 and K.get("openai") is None
