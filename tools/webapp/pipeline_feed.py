"""P4.40: the OCR pipeline's live status for the Library sources page (#/sources; P8.20 folded #/pipeline into it).

The Kaggle workers, the GitHub runner and the Mac post small JSON progress messages to a
private ntfy.sh topic (tools/worker/). `/api/pipeline` reads that topic on the server, keeps the
answer 5 minutes, and returns the parsed messages oldest first:

    {"ok": true, "fetched_at": <unix>, "events": [{"v": 1, "event": ..., "at": ...}, ...]}

On an upstream failure it returns the last good answer with `"stale": true`, or
`{"ok": false, "reason": ...}`. The topic is a secret of sorts (anyone who knows it can read
and post): it comes from the env BIBLICA_PIPELINE_TOPIC or from `build/sources/pipeline_feed.json`
(`{"topic": "..."}`) in the data root, shipped in the data release, and never appears in the
answer. Standard library only.

P8.32 (decision 0146): the answer also carries `batches`, each Kaggle batch's books by name
({"b025": {"pages": 2464, "books": [{"id", "name", "pages"}]}}), so the page names the books
instead of the batch code. It comes from `build/sources/kaggle_batches.json` (written by
`kaggle_run.py feed` on the Mac, shipped in the data release), or on the Mac from
`build/worker/kaggle/plan.json` + `build/triage/books.csv` (tools/worker/booknames.py).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path

REL = Path("build") / "sources" / "pipeline_feed.json"
BATCHES_REL = Path("build") / "sources" / "kaggle_batches.json"
PLAN_REL = Path("build") / "worker" / "kaggle" / "plan.json"
BOOKS_REL = Path("build") / "triage" / "books.csv"
BASE = "https://ntfy.sh"
SINCE = "12h"                      # ntfy keeps messages 12 h; the runner and the Mac re-post
TTL = 300                          # seconds an upstream answer is kept
TIMEOUT = 15
MAX_BYTES = 8 << 20
MAX_EVENTS = 3000
TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_lock = threading.Lock()
_cache: dict = {"topic": None, "t": 0.0, "data": None}


def topic(roots) -> str | None:
    t = (os.environ.get("BIBLICA_PIPELINE_TOPIC") or "").strip()
    if not t:
        for r in roots:
            p = Path(r) / REL
            if p.is_file():
                try:
                    t = str(json.loads(p.read_text(encoding="utf-8")).get("topic") or "").strip()
                except (OSError, ValueError, AttributeError):
                    t = ""
                if t:
                    break
    return t if t and TOPIC_RE.match(t) else None


def fetch(t: str) -> bytes:
    """The raw NDJSON of the topic's last 12 h (replaced in the tests)."""
    req = urllib.request.Request(f"{BASE}/{t}/json?poll=1&since={SINCE}",
                                 headers={"User-Agent": "biblica-web", "Accept": "application/x-ndjson"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310  fixed https host
        return r.read(MAX_BYTES)


def parse(raw: bytes) -> list[dict]:
    """ntfy lines -> the progress messages (event "message", body JSON with "v"), oldest first.
    A message without its own "at" takes the ntfy time."""
    out = []
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if not isinstance(m, dict) or m.get("event") != "message":
            continue
        try:
            d = json.loads(m.get("message") or "")
        except (ValueError, TypeError):
            continue
        if not isinstance(d, dict) or not d.get("v") or not isinstance(d.get("event"), str):
            continue
        at = d.get("at")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            at = m.get("time") if isinstance(m.get("time"), (int, float)) else 0
        d["at"] = at
        out.append(d)
    out.sort(key=lambda d: d["at"])
    return out[-MAX_EVENTS:]


def _clean_batches(d) -> dict:
    """Only the expected shape, with bounded text (the file is ours, but keep the answer small)."""
    out = {}
    if not isinstance(d, dict):
        return out
    for b, v in list(d.items())[:2000]:
        if not isinstance(b, str) or not isinstance(v, dict) or len(b) > 40:
            continue
        rows = []
        for r in (v.get("books") or [])[:200]:
            if isinstance(r, dict):
                nm = r.get("name")
                pg = r.get("pages")
                rows.append({"id": str(r.get("id") or "")[:40],
                             "name": nm[:200] if isinstance(nm, str) and nm else None,
                             "pages": pg if isinstance(pg, int) and not isinstance(pg, bool) else None})
        pg = v.get("pages")
        out[b] = {"pages": pg if isinstance(pg, int) and not isinstance(pg, bool) else None, "books": rows}
    return out


def batches(roots) -> dict:
    """batch -> its books by name: the shipped file first, else plan.json + books.csv (the Mac)."""
    for r in roots:
        f = Path(r) / BATCHES_REL
        if f.is_file():
            try:
                return _clean_batches(json.loads(f.read_text(encoding="utf-8")).get("batches"))
            except (OSError, ValueError, AttributeError):
                continue
    for r in roots:
        plan, books = Path(r) / PLAN_REL, Path(r) / BOOKS_REL
        if plan.is_file() and books.is_file():
            try:
                import sys
                w = str(Path(__file__).resolve().parents[1] / "worker")
                if w not in sys.path:
                    sys.path.append(w)
                import booknames as BN
                return _clean_batches(BN.batch_books(json.loads(plan.read_text(encoding="utf-8"))["batches"],
                                                     BN.csv_books(books)))
            except (ImportError, OSError, ValueError, KeyError, TypeError):
                continue
    return {}


def feed(roots, now: float | None = None) -> dict:
    t = topic(roots)
    if not t:
        return {"ok": False, "reason": "no feed"}
    now = time.time() if now is None else now
    with _lock:                    # one upstream call at a time; the others read its answer
        c = _cache
        if c["topic"] == t and c["data"] is not None and now - c["t"] < TTL:
            return dict(c["data"])
        try:
            events = parse(fetch(t))
        except Exception as e:  # noqa: BLE001  network, HTTP, TLS: fall back to the cache
            reason = f"upstream: {type(e).__name__}"
            if c["topic"] == t and c["data"] is not None:
                return {**c["data"], "stale": True, "reason": reason}
            return {"ok": False, "reason": reason}
        data = {"ok": True, "fetched_at": int(now), "events": events, "batches": batches(roots)}
        c.update(topic=t, t=now, data=data)
        return dict(data)


def reset() -> None:
    with _lock:
        _cache.update(topic=None, t=0.0, data=None)
