#!/usr/bin/env python3
"""A fake `claude -p` for the updater CI (P8.5e): an answer that stays open for a while, so the
updater must wait for `/api/chat/info` active 0 before it swaps the app. "hold N" in the
question keeps the answer streaming for N seconds (default 3). Same stream-json events as the
real CLI (see tools/webapp/test_chat.py)."""
import json
import re
import sys
import time


def out(e):
    print(json.dumps(e), flush=True)


def main():
    msg = sys.stdin.read()
    m = re.search(r"hold\s+(\d+)", msg)
    hold = int(m.group(1)) if m else 3
    sid = "22222222-3333-4444-5555-666666666666"
    out({"type": "system", "subtype": "init", "session_id": sid, "model": "claude-fake-ci",
         "tools": [], "mcp_servers": [{"name": "biblica", "status": "connected"}]})
    end = time.time() + hold
    n = 0
    while time.time() < end:
        out({"type": "stream_event", "event": {"type": "content_block_delta",
                                               "delta": {"type": "text_delta", "text": f"{n} "}}})
        n += 1
        time.sleep(1)
    out({"type": "result", "subtype": "success", "is_error": False, "session_id": sid,
         "usage": {"input_tokens": 1, "output_tokens": n}, "total_cost_usd": 0.0})


if __name__ == "__main__":
    main()
