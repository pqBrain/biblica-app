"""Chat history and feedback on the serving machine (P8.3l): <logs>/chat_history.sqlite (WAL).

Each answered turn whose browser did not turn history off is one row of `turns` (question,
answer, the cited biblica: links, provider, model, latency, cost); thumbs up/down and an
optional comment go to `feedback`, keyed by turn id. The admin pages list, search and filter
them; `export()` writes the JSONL described in docs/chat-export.md (no IP hash in it).
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path

import applog

SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (
  turn TEXT PRIMARY KEY, conv TEXT NOT NULL, t REAL NOT NULL, question TEXT NOT NULL,
  answer TEXT NOT NULL, cited TEXT NOT NULL DEFAULT '[]', provider TEXT, model TEXT,
  latency_s REAL, cost_usd REAL, error TEXT, lang TEXT, ui TEXT, ip_hash TEXT);
CREATE INDEX IF NOT EXISTS turns_conv ON turns(conv, t);
CREATE INDEX IF NOT EXISTS turns_t ON turns(t);
CREATE TABLE IF NOT EXISTS feedback (
  turn TEXT PRIMARY KEY, rating INTEGER NOT NULL, comment TEXT NOT NULL DEFAULT '', t REAL NOT NULL);
"""
CITE_RX = re.compile(r"\(biblica:([A-Za-z0-9_.\-]+)@([0-9]+)")
EXPORT_VERSION = 1


def cited(answer: str) -> list[str]:
    """The `book@chunk` targets of the answer's biblica: links, in order, once each."""
    out: list[str] = []
    for m in CITE_RX.finditer(answer or ""):
        k = f"{m.group(1)}@{m.group(2)}"
        if k not in out:
            out.append(k)
    return out


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or applog.log_dir() / "chat_history.sqlite"
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    def add_turn(self, turn: str, conv: str, question: str, answer: str, **kw) -> None:
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO turns (turn, conv, t, question, answer, cited, provider,"
                " model, latency_s, cost_usd, error, lang, ui, ip_hash)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (turn, conv, kw.get("t") or time.time(), question, answer, json.dumps(cited(answer)),
                 kw.get("provider"), kw.get("model"), kw.get("latency_s"), kw.get("cost_usd"),
                 kw.get("error"), kw.get("lang"), kw.get("ui"), kw.get("ip_hash")))
            self.db.commit()

    def has_turn(self, turn: str) -> bool:
        with self.lock:
            return self.db.execute("SELECT 1 FROM turns WHERE turn=?", (turn,)).fetchone() is not None

    def answer(self, turn: str) -> dict | None:
        """The finished answer of one turn, for a browser that lost the stream."""
        with self.lock:
            r = self.db.execute("SELECT conv, answer, provider, model, latency_s FROM turns"
                                " WHERE turn=? AND error IS NULL AND answer != ''", (turn,)).fetchone()
        return dict(r) if r else None

    def feedback(self, turn: str, rating: int, comment: str = "") -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO feedback (turn, rating, comment, t) VALUES (?,?,?,?)",
                            (turn, 1 if rating > 0 else -1, (comment or "")[:1000], time.time()))
            self.db.commit()

    def forget_conversation(self, conv: str) -> int:
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT turn FROM turns WHERE conv=?", (conv,))]
            self.db.executemany("DELETE FROM feedback WHERE turn=?", [(i,) for i in ids])
            self.db.execute("DELETE FROM turns WHERE conv=?", (conv,))
            self.db.commit()
            return len(ids)

    # -- admin --

    def conversations(self, q: str = "", rating: str = "", days: int = 30, limit: int = 100,
                      offset: int = 0) -> list[dict]:
        """One row per conversation (newest first): first question, turns, feedback counts."""
        where, args = ["t.t >= ?"], [time.time() - days * 86400]
        if q:
            where.append("(t.question LIKE ? OR t.answer LIKE ? OR f.comment LIKE ?)")
            args += [f"%{q}%"] * 3
        if rating == "up":
            where.append("f.rating = 1")
        elif rating == "down":
            where.append("f.rating = -1")
        elif rating == "any":
            where.append("f.rating IS NOT NULL")
        sql = ("SELECT t.conv, MIN(t.t) AS first, MAX(t.t) AS last, COUNT(*) AS turns,"
               " SUM(f.rating = 1) AS up, SUM(f.rating = -1) AS down,"
               " (SELECT question FROM turns x WHERE x.conv = t.conv ORDER BY x.t LIMIT 1) AS question,"
               " GROUP_CONCAT(DISTINCT t.provider) AS providers"
               " FROM turns t LEFT JOIN feedback f ON f.turn = t.turn"
               f" WHERE {' AND '.join(where)} GROUP BY t.conv ORDER BY last DESC LIMIT ? OFFSET ?")
        with self.lock:
            rows = self.db.execute(sql, [*args, limit, offset]).fetchall()
        return [dict(r) for r in rows]

    def conversation(self, conv: str, with_ip: bool = False) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT t.*, f.rating, f.comment FROM turns t LEFT JOIN feedback f ON f.turn = t.turn"
                " WHERE t.conv=? ORDER BY t.t", (conv,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["cited"] = json.loads(d.get("cited") or "[]")
            if not with_ip:
                d.pop("ip_hash", None)
            out.append(d)
        return out

    def stats(self, days: int = 30) -> dict:
        since = time.time() - days * 86400
        with self.lock:
            r = self.db.execute(
                "SELECT COUNT(*) AS turns, COUNT(DISTINCT conv) AS conversations,"
                " (SELECT COUNT(*) FROM feedback WHERE rating=1 AND t>=?) AS up,"
                " (SELECT COUNT(*) FROM feedback WHERE rating=-1 AND t>=?) AS down"
                " FROM turns WHERE t>=?", (since, since, since)).fetchone()
        return dict(r)

    def export(self, only_feedback: bool = True, days: int = 3650):
        """Yield one JSON line per conversation (format: docs/chat-export.md). No IP hash."""
        since = time.time() - days * 86400
        with self.lock:
            convs = [r[0] for r in self.db.execute(
                "SELECT DISTINCT t.conv FROM turns t LEFT JOIN feedback f ON f.turn=t.turn"
                " WHERE t.t>=?" + (" AND f.rating IS NOT NULL" if only_feedback else "")
                + " ORDER BY t.conv", (since,))]
        for c in convs:
            turns = self.conversation(c)
            yield json.dumps({
                "v": EXPORT_VERSION, "conversation": c,
                "turns": [{"turn": t["turn"], "t": round(t["t"], 1), "question": t["question"],
                           "answer": t["answer"], "cited": t["cited"], "provider": t["provider"],
                           "model": t["model"], "latency_s": t["latency_s"], "error": t["error"],
                           "lang": t["lang"], "ui": t["ui"],
                           "feedback": ({"rating": t["rating"], "comment": t["comment"] or ""}
                                        if t["rating"] is not None else None)}
                          for t in turns]}, ensure_ascii=False)
