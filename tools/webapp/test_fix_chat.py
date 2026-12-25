# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Regression tests of the chat server's robustness: a long conversation, odd input, a lost CLI
session, Stop at a bad moment. No Claude call: the fake CLI of test_chat.py.

    uv run --with pytest pytest tools/webapp/test_fix_chat.py
"""
from __future__ import annotations

import json
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chat as C  # noqa: E402
from test_chat import calls, fake_cli, post, service, sse, web  # noqa: E402,F401

ANSWER = "Người gieo giống đi ra gieo hạt giống. " * 150          # about 6,000 characters


def test_a_question_after_long_answers_is_accepted(web):
    """The page sends the last six questions and answers with each question: in Vietnamese
    that is far over 20 kB, and every question of a long conversation was refused (413)."""
    base, svc, _, rec = web
    prior = [["Câu hỏi " * 100, ANSWER]] * 6
    code, _, data = post(base + "/api/chat", {"message": "Còn Matthêu?", "prior": prior}, raw=True)
    assert code == 200, data
    assert sse(data)[-1][0] == "done" and "New question:\nCòn Matthêu?" in calls(rec)[-1]["stdin"]
    import http.client
    for path, n in (("/api/chat", 2_000_000), ("/api/chat/stop", 30_000)):       # still bounded
        c = http.client.HTTPConnection(base.split("//")[1], timeout=5)
        c.request("POST", path, headers={"Content-Type": "application/json", "Content-Length": str(n)})
        assert c.getresponse().status == 413
        c.close()


def test_make_file_through_the_proxy_takes_a_long_document(web):
    """The CLI's make_file posts the whole document to the internal endpoint, which read only
    its first 20,000 bytes: the call failed as broken JSON."""
    base, svc, *_ = web
    code, _, out = post(base + "/api/_chat_tool", {"tool": "make_file", "arguments": {
        "format": "html", "title": "Người gieo giống", "content": "# Mc 4\n\n" + ANSWER * 6}},
        {"X-Biblica-Chat-Key": svc.key})
    assert code == 200 and out.get("url"), out
    assert svc.files.meta(out["file_id"])["content"].count("gieo hạt") == 900


@pytest.mark.parametrize("key", [None, "wrong"])
def test_the_tool_route_refuses_before_it_reads_the_body(web, key):
    """A caller without the key must not make the server read up to 1.5 MB: here the body is
    announced and never sent, so a server that reads first does not answer."""
    import http.client
    base, *_ = web
    c = http.client.HTTPConnection(base.split("//")[1], timeout=5)
    headers = {"Content-Type": "application/json", "Content-Length": "1400000"}
    if key:
        headers["X-Biblica-Chat-Key"] = key
    c.request("POST", "/api/_chat_tool", headers=headers)
    assert c.getresponse().status == 403
    c.close()


def test_half_an_emoji_does_not_break_every_conversation(tmp_path, fake_cli):
    """A lone surrogate (text cut in the middle of an emoji) made the answer fail, and then
    every later answer of every conversation, until a restart."""
    exe, rec = fake_cli
    svc = service(tmp_path, exe)
    evs = []
    svc.turn("a \ud83d b", None, None, evs.append, context={"searches": ["x\ud83d"]}, prior=[["q\ud83d", "a\ud83d"]])
    assert [e["event"] for e in evs][-1] == "done", evs[-1]
    evs = []
    svc.turn("next", None, None, evs.append)
    assert [e["event"] for e in evs][-1] == "done", evs[-1]
    assert len(json.loads((tmp_path / "state" / "conversations.json").read_text(encoding="utf-8"))) == 2


@pytest.mark.parametrize("body", [
    {"message": "q", "conversation": 1234567890123456789}, {"message": "q", "model": ["x"]},
    {"message": "q", "context": {"books": 5, "searches": 3, "verses": {"a": 1}}},
    {"message": "q", "context": {"reading": {"book": "aaaa00000001", "pdf": "²", "line": "²"}}}])
def test_odd_fields_never_hang_or_drop_the_connection(web, body, monkeypatch):
    base, *_ = web
    monkeypatch.setattr(C, "HEARTBEAT_S", 0.2)
    got = []
    th = threading.Thread(target=lambda: got.append(post(base + "/api/chat", body, raw=True)), daemon=True)
    th.start()
    th.join(10)
    assert got, "the stream never ended"
    assert got[0][0] == 200 and sse(got[0][2])[-1][0] == "done"


def test_infinite_rating_is_a_bad_request(web):
    base, *_ = web
    assert post(base + "/api/chat/feedback", {"turn": "x", "rating": float("inf")})[0] == 400


LOST = textwrap.dedent("""\
    #!{py}
    import json, os, sys
    msg = sys.stdin.read()
    with open(os.environ["FAKE_REC"], "a") as f:
        f.write(json.dumps({{"argv": sys.argv[1:], "stdin": msg}}) + "\\n")
    old, new = "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
    if old in sys.argv:
        err = "No conversation found with session ID: " + old
        if os.environ.get("FAKE_MODE") == "result":
            print(json.dumps({{"type": "result", "subtype": "error_during_execution", "is_error": True,
                              "session_id": old, "errors": [err]}}))
        else:
            sys.stderr.write(err + "\\n")
        sys.exit(1)
    print(json.dumps({{"type": "system", "subtype": "init", "session_id": new, "model": "m"}}))
    print(json.dumps({{"type": "stream_event", "event": {{"type": "content_block_delta",
                      "delta": {{"type": "text_delta", "text": "ok"}}}}}}))
    print(json.dumps({{"type": "result", "is_error": False, "session_id": new}}))
""")


@pytest.mark.parametrize("mode", ["stderr", "result"])
def test_a_conversation_whose_cli_session_is_gone_goes_on(tmp_path, fake_cli, monkeypatch, mode):
    """The CLI forgets old sessions (and a new machine never had them): each question of the
    conversation then failed for ever. It starts a new session from the kept questions."""
    exe, rec = fake_cli
    svc = service(tmp_path, exe)
    cid = "lost-session-0123456789"
    svc.turn("first question", cid, None, lambda e: None)
    exe.write_text(LOST.format(py=sys.executable))
    monkeypatch.setenv("FAKE_MODE", mode)
    evs = []
    svc.turn("second", cid, None, evs.append)
    assert evs[-1]["event"] == "done", evs[-1]
    last = calls(rec)[-1]
    assert "--resume" not in last["argv"] and "first question" in last["stdin"] and last["stdin"].endswith("second")
    svc.turn("third", cid, None, evs.append)
    last = calls(rec)[-1]
    assert last["argv"][last["argv"].index("--resume") + 1].startswith("99999999") and last["stdin"] == "third"


def test_stop_before_the_provider_starts_says_stopped(tmp_path, fake_cli):
    """Stop pressed while the provider is being chosen answered "no AI is ready"."""
    exe, rec = fake_cli
    svc = service(tmp_path, exe)
    status, turn = svc.provider_status, []

    def slow(cfg=None):
        while not turn:
            time.sleep(0.01)
        svc.stop(turn[0])
        return status(cfg)
    svc.provider_status = slow
    t = svc.start("q", None, None)
    turn.append(t.id)
    t.thread.join(10)
    assert t.events[-1][1].get("code") == "stopped", t.events[-1]
    assert calls(rec) == []


def test_file_pages_are_drawn_one_at_a_time(tmp_path, monkeypatch):
    """PDFium is not thread-safe: the Reader asks for several pages of a file at once, and
    pages then failed at random (or could take the server down)."""
    pdfium = pytest.importorskip("pypdfium2")
    pytest.importorskip("PIL")
    import chat_files as CF
    f = CF.ChatFiles(tmp_path)
    fid = f.make({"format": "pdf", "title": "x", "content": "a\n\n---\n\nb\n\n---\n\nc"})["file_id"]
    now, most, m = [0], [0], threading.Lock()
    real = pdfium.PdfDocument

    class Slow(real):
        def __init__(self, *a, **k):
            with m:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.05)
            super().__init__(*a, **k)

        def close(self, *a, **k):
            with m:
                now[0] -= 1
            return super().close(*a, **k)
    monkeypatch.setattr(pdfium, "PdfDocument", Slow)
    out = []
    ts = [threading.Thread(target=lambda n=n: out.append(f.page_png(fid, n, 300))) for n in (1, 2, 3)]
    ts.append(threading.Thread(target=lambda: out.append(f.preview(fid))))
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    assert len(out) == 4 and all(out) and most[0] == 1


def test_an_answer_without_a_word_is_an_error(tmp_path, fake_cli):
    """A model that only called tools and wrote nothing left an empty bubble, without a reason."""
    exe, rec = fake_cli
    exe.write_text(LOST.format(py=sys.executable).replace('"text": "ok"', '"text": " "'))
    svc = service(tmp_path, exe)
    evs = []
    svc.turn("q", "empty-answer-0123456789", None, evs.append)
    assert evs[-1]["event"] == "error" and evs[-1]["code"] == "no_text", evs[-1]
    assert svc.convs.get("empty-answer-0123456789") is None         # nothing to remember
