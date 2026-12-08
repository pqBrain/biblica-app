"""Structured logs of the web app (P8.3l): one JSONL file per day and kind, kept RETAIN_DAYS.

    <logs>/chat-YYYY-MM-DD.jsonl     one line per chat turn (chat.py)
    <logs>/events-YYYY-MM-DD.jsonl   server errors, admin actions, updater events (event())
    <logs>/access-YYYY-MM-DD.jsonl   who asked for what (email, method, path; access.py, P8.16)

<logs> is BIBLICA_LOG_DIR, else BIBLICA_DATA/logs (the Windows PC), else build/chat (this Mac).
A turn line: t, conv, turn, provider, model, s (latency), ttft_s, tools [{name, ms, error}],
tokens {input, output, cache_read, cache_write}, cost_usd, error, ip_hash, lang, ui. Never the
raw IP (ip_hash = HMAC-SHA256 with a local salt, 16 hex) and never an API key: `scrub()` drops
anything that looks like one before a line is written.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RETAIN_DAYS = int(os.environ.get("BIBLICA_LOG_DAYS", "90"))
KINDS = ("chat", "events", "access")
RETAIN_BY_KIND = {"access": 30}              # P8.16: the access log (email, path, time) is kept a month
MAX_BYTES = {"access": 3_000_000}            # ... and one day's file stops growing at 3 MB
KEY_RX = re.compile(r"sk-[A-Za-z0-9_\-]{8,}|AIza[0-9A-Za-z_\-]{20,}")
_lock = threading.Lock()
_pruned: dict[str, str] = {}


def log_dir() -> Path:
    v = os.environ.get("BIBLICA_LOG_DIR")
    if v:
        d = Path(v)
    elif os.environ.get("BIBLICA_DATA"):
        d = Path(os.environ["BIBLICA_DATA"]) / "logs"
    else:
        d = ROOT / "build" / "chat"
    d.mkdir(parents=True, exist_ok=True)
    return d


def path(kind: str, day: date | None = None) -> Path:
    return log_dir() / f"{kind}-{(day or date.today()).isoformat()}.jsonl"


def scrub(obj):
    """A copy of obj with every string that looks like an API key replaced."""
    if isinstance(obj, str):
        return KEY_RX.sub("[key]", obj)
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def _salt() -> bytes:
    p = log_dir() / ".salt"
    try:
        return bytes.fromhex(p.read_text().strip())
    except (OSError, ValueError):
        s = secrets.token_bytes(32)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(s.hex())
        return s


def ip_hash(ip: str) -> str:
    if not ip:
        return ""
    return hmac.new(_salt(), ip.encode(), hashlib.sha256).hexdigest()[:16]


def prune(kind: str) -> None:
    """Delete this kind's files older than RETAIN_DAYS (once a day per process)."""
    today = date.today().isoformat()
    if _pruned.get(kind) == today:
        return
    _pruned[kind] = today
    cut = date.today() - timedelta(days=RETAIN_BY_KIND.get(kind, RETAIN_DAYS))
    for p in log_dir().glob(f"{kind}-*.jsonl"):
        try:
            if date.fromisoformat(p.stem[len(kind) + 1:]) < cut:
                p.unlink()
        except (ValueError, OSError):
            continue


def write(kind: str, rec: dict) -> None:
    rec = scrub(dict(rec))
    rec.setdefault("t", datetime.now().astimezone().isoformat(timespec="seconds"))
    try:
        p = path(kind)
        cap = MAX_BYTES.get(kind)
        if cap and p.exists() and p.stat().st_size >= cap:
            return
        with _lock, p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        prune(kind)
    except OSError:
        pass


def event(kind: str, **fields) -> None:
    """One line in events-<day>.jsonl: kind = server_error | admin | updater | provider | ..."""
    write("events", {"kind": kind, **fields})


def read(kind: str, days: int = 1, limit: int = 5000) -> list[dict]:
    """The newest `limit` lines of the last `days` days, oldest first."""
    out: list[dict] = []
    for i in range(days - 1, -1, -1):
        p = path(kind, date.today() - timedelta(days=i))
        try:
            with p.open(encoding="utf-8") as f:
                for ln in f:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
        except OSError:
            continue
    return out[-limit:]


class Spend:
    """Today's API spend in USD, summed from today's chat log (shared by a warm second
    instance; re-read when the file changes)."""

    def __init__(self):
        self.key, self.total = None, 0.0

    def today(self) -> float:
        p = path("chat")
        try:
            st = p.stat()
            key = (p.name, st.st_size, st.st_mtime_ns)
        except OSError:
            return 0.0
        if key != self.key:
            tot = 0.0
            for r in read("chat", 1, 10**6):
                try:
                    tot += float(r.get("cost_usd") or 0) if r.get("billed") else 0.0
                except (TypeError, ValueError):
                    pass
            self.key, self.total = key, tot
        return self.total


class RateLimit:
    """At most `n` questions per IP hash per rolling hour."""

    def __init__(self):
        self.hits: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def take(self, who: str, n: int) -> bool:
        if n <= 0 or not who:
            return True
        now = time.time()
        with self.lock:
            h = [t for t in self.hits.get(who, []) if now - t < 3600]
            if len(h) >= n:
                self.hits[who] = h
                return False
            h.append(now)
            self.hits[who] = h
            return True
