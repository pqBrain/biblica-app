# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.9,<2"]
# ///
"""Stdio MCP server for the Ask chatbot (P8.3d): the Biblica tools, answered by the web server.

`claude -p` (started by tools/webapp/chat.py) launches this script as its only MCP server. It
builds the very same FastMCP server as tools/biblica_mcp.py (same tool names, signatures,
docstrings and instructions), but each tool function is replaced by a forwarder that POSTs the
call to the web server's internal endpoint (BIBLICA_CHAT_URL, loopback only, header
X-Biblica-Chat-Key = BIBLICA_CHAT_KEY). The models stay loaded once, in the web server; this
process imports no torch and starts in about a second.

Read-only by construction: the forwarded functions are the seven read-only tool functions
listed in chat.TOOL_FUNCS, and the web server refuses any other name.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import biblica_mcp as B  # noqa: E402  (stdlib-only at import time; the models are never loaded here)

FUNCS = ("tool_search", "tool_read", "tool_positions", "tool_word_study", "tool_passage_map",
         "tool_bible_text", "tool_cite")
URL = os.environ.get("BIBLICA_CHAT_URL", "http://127.0.0.1:8770/api/_chat_tool")
KEY = os.environ.get("BIBLICA_CHAT_KEY", "")
TIMEOUT = 110
# P8.3i: one CLI turn starts one proxy, so this counts the turn's tool calls. After the cap the
# tools answer without searching, and the model writes its answer with what it already has.
CAP = int(os.environ.get("BIBLICA_CHAT_TOOL_CAP") or 0)
CALLS = [0]
LIMIT_MSG = ("tool limit reached ({n} calls in this answer): do not call more tools; answer now "
             "with the passages you have already read, citing them, and say briefly what you "
             "could not check")


def forwarder(name: str):
    def call(*args, **kwargs):
        CALLS[0] += 1
        if CAP and CALLS[0] > CAP:
            return {"error": LIMIT_MSG.format(n=CAP)}
        data = json.dumps({"name": name, "args": list(args), "kwargs": kwargs}).encode()
        req = urllib.request.Request(URL, data=data, method="POST", headers={
            "Content-Type": "application/json", "X-Biblica-Chat-Key": KEY})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read() or b"{}")
        except Exception as e:  # noqa: BLE001  the model sees the error and can say so
            return {"error": f"the library is not reachable: {type(e).__name__}"}
    call.__name__ = name
    return call


def main() -> int:
    for n in FUNCS:
        setattr(B, n, forwarder(n))
    B.build_server().run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
