# /// script
# requires-python = ">=3.11"
# ///
"""Time Ask Biblica answers on a fixed question set (P8.3i): tool calls, first text, total.

    uv run tools/webapp/chat_bench.py --base http://127.0.0.1:8771 --label before
    uv run tools/webapp/chat_bench.py --base http://127.0.0.1:8771 --label after

Posts each question to /api/chat (one real `claude -p` turn each, the owner's subscription),
reads the Server-Sent Events, and writes build/chat/bench-<label>.json with one row per
question: tool calls (and which), seconds to the first text, total seconds, answer length,
citation count, error. The last question is a follow-up in the conversation of the first.
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

QUESTIONS = [
    ("greek", "αὐτομάτη in Mk 4:28: how is it explained?", None),
    ("vietnamese", "Các nhà chú giải giải thích thế nào về \"bí mật Đấng Messia\" trong Mc 8,27-30?", None),
    ("dissent", "Who disagrees that the rock in Mt 16:18 is Peter himself?", None),
    ("factual", "What does ἐφφαθά in Mk 7:34 mean, according to the commentaries?", None),
    ("followup", "Does any of them connect it to the Sabbath year of Lev 25:5, 11?", "greek"),
]


def ask(base: str, message: str, conversation: str | None) -> dict:
    req = urllib.request.Request(base + "/api/chat", method="POST", data=json.dumps(
        {"message": message, "conversation": conversation,
         "cmid": secrets.token_urlsafe(12)}).encode(),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"})
    t0 = time.time()
    row = {"tools": [], "ttft_s": None, "s": None, "error": None, "text": "", "conversation": None}
    with urllib.request.urlopen(req, timeout=400) as r:
        buf = b""
        while True:
            chunk = r.read1(65536) if hasattr(r, "read1") else r.read(1024)
            if not chunk:
                break
            buf += chunk
            while b"\n\n" in buf:
                block, buf = buf.split(b"\n\n", 1)
                ev, data = None, None
                for ln in block.decode().split("\n"):
                    if ln.startswith("event: "):
                        ev = ln[7:]
                    elif ln.startswith("data: "):
                        data = json.loads(ln[6:])
                if not ev or data is None:
                    continue
                if ev == "meta":
                    row["conversation"] = data.get("conversation")
                elif ev == "tool":
                    row["tools"].append(data.get("name"))
                elif ev == "delta":
                    if row["ttft_s"] is None and data.get("text", "").strip():
                        row["ttft_s"] = round(time.time() - t0, 1)
                    row["text"] += data.get("text", "")
                elif ev == "error":
                    row["error"] = data.get("message")
    row["s"] = round(time.time() - t0, 1)
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8771")
    ap.add_argument("--label", required=True)
    ap.add_argument("--only", help="comma-separated question keys")
    a = ap.parse_args()
    convs: dict[str, str] = {}
    rows = []
    only = set(a.only.split(",")) if a.only else None
    for key, q, follow in QUESTIONS:
        if only and key not in only:
            continue
        r = ask(a.base, q, convs.get(follow) if follow else None)
        convs[key] = r["conversation"]
        text = r.pop("text")
        r.update({"key": key, "question": q, "n_tools": len(r["tools"]), "answer_chars": len(text),
                  "citations": len(re.findall(r"\]\(biblica:", text)), "answer_head": text[:300]})
        rows.append(r)
        print(json.dumps({k: r[k] for k in ("key", "n_tools", "ttft_s", "s", "citations", "error")},
                         ensure_ascii=False), flush=True)
    out = ROOT / "build" / "chat" / f"bench-{a.label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
