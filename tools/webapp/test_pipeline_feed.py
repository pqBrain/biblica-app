# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Tests of the live pipeline status API (tools/webapp/pipeline_feed.py, /api/pipeline, P4.40).
The upstream ntfy fetch is replaced by a fake; nothing goes to the network.

Run: uv run --with pytest pytest tools/webapp/test_pipeline_feed.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline_feed as P  # noqa: E402

TOPIC = "biblica-test-0123abcd"


def line(msg, t=100, event="message"):
    return json.dumps({"id": "x", "time": t, "event": event, "topic": TOPIC,
                       "message": msg if isinstance(msg, str) else json.dumps(msg)})


RAW = "\n".join([
    line("", event="open"),
    line({"v": 1, "event": "beat", "worker": "kaggle", "batch": "b003", "pages_done": 50, "at": 300}),
    line({"v": 1, "event": "start", "worker": "kaggle", "batch": "b003", "pages_done": 0, "at": 200}),
    line("not json"),
    line({"event": "beat", "at": 250}),                       # no "v": skipped
    line({"v": 1, "event": "runner", "current": "b003", "queue": []}, t=260),   # no "at": ntfy time
    line({"v": 1, "event": "keepalive"}, event="keepalive"),
    "garbage line",
]).encode()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    P.reset()
    monkeypatch.delenv("BIBLICA_PIPELINE_TOPIC", raising=False)
    yield
    P.reset()


@pytest.fixture
def upstream(monkeypatch):
    s = {"calls": 0, "raw": RAW, "fail": False}

    def fake(t):
        s["calls"] += 1
        assert t == TOPIC
        if s["fail"]:
            raise OSError("network down for " + t)
        return s["raw"]
    monkeypatch.setattr(P, "fetch", fake)
    return s


def test_parse_keeps_progress_messages_oldest_first():
    ev = P.parse(RAW)
    assert [e["event"] for e in ev] == ["start", "runner", "beat"]
    assert [e["at"] for e in ev] == [200, 260, 300]


def test_no_topic(tmp_path, upstream):
    assert P.feed([tmp_path]) == {"ok": False, "reason": "no feed"}
    assert upstream["calls"] == 0


def test_topic_from_file_and_cache(tmp_path, upstream):
    p = tmp_path / P.REL
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"topic": TOPIC}))
    d = P.feed([tmp_path / "none", tmp_path], now=1000)
    assert d["ok"] and d["fetched_at"] == 1000 and len(d["events"]) == 3
    assert TOPIC not in json.dumps(d)
    P.feed([tmp_path], now=1000 + P.TTL - 1)
    assert upstream["calls"] == 1                       # within 5 min: from the cache
    P.feed([tmp_path], now=1000 + P.TTL + 1)
    assert upstream["calls"] == 2


def test_env_wins_and_bad_topic_refused(tmp_path, monkeypatch, upstream):
    monkeypatch.setenv("BIBLICA_PIPELINE_TOPIC", TOPIC)
    assert P.feed([tmp_path])["ok"]
    P.reset()
    monkeypatch.setenv("BIBLICA_PIPELINE_TOPIC", "../etc/passwd")
    assert P.feed([tmp_path]) == {"ok": False, "reason": "no feed"}


def test_upstream_failure_stale_then_error(tmp_path, monkeypatch, upstream):
    monkeypatch.setenv("BIBLICA_PIPELINE_TOPIC", TOPIC)
    good = P.feed([tmp_path], now=1000)
    upstream["fail"] = True
    d = P.feed([tmp_path], now=1000 + P.TTL + 5)
    assert d["stale"] is True and d["events"] == good["events"] and d["fetched_at"] == 1000
    assert TOPIC not in json.dumps(d)                    # the error text names the URL: not passed on
    P.reset()
    d = P.feed([tmp_path], now=5000)
    assert d["ok"] is False and d["reason"].startswith("upstream") and TOPIC not in json.dumps(d)



def test_batches_by_book_name(tmp_path, monkeypatch, upstream):
    """P8.32 (decision 0146): the answer names each batch's books; the shipped file wins."""
    monkeypatch.setenv("BIBLICA_PIPELINE_TOPIC", TOPIC)
    plan = tmp_path / P.PLAN_REL
    plan.parent.mkdir(parents=True)
    plan.write_text(json.dumps({"batches": {"b003": {"books": ["37175081bd51", "3856856dfa9f"], "pages": 290,
                                                      "state": "staged"}}}))
    books = tmp_path / P.BOOKS_REL
    books.parent.mkdir(parents=True)
    books.write_text("book_id,file,kind,author,title,year,pages\n"
                     '37175081bd51,"Trexler, R., The Journey of the Magi (1997).pdf",pdf,"Trexler, R.",'
                     "The Journey of the Magi. Meanings in History,1997,290\n"
                     "3856856dfa9f,All.docx,docx,,All,,\n")
    d = P.feed([tmp_path], now=1000)
    assert d["batches"] == {"b003": {"pages": 290, "books": [
        {"id": "37175081bd51", "name": "Trexler, The Journey of the Magi (1997)", "pages": 290}]}}
    shipped = tmp_path / P.BATCHES_REL
    shipped.parent.mkdir(parents=True)
    shipped.write_text(json.dumps({"v": 1, "batches": {"b009": {"pages": 5, "books": [
        {"id": "x", "name": "<b>A</b>" + "x" * 300, "pages": "7"}]}, "bad": [1]}}))
    assert P.batches([tmp_path]) == {"b009": {"pages": 5, "books": [{"id": "x", "name": ("<b>A</b>" + "x" * 300)[:200],
                                                                     "pages": None}]}}
    assert P.batches([tmp_path / "none"]) == {}
