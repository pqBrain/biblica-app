"""Stdio MCP server for the Ask chatbot's Claude CLI provider: the Biblica tools, answered by
the web server (P8.3d; stdlib only since P8.3l).

`claude -p` (started by providers/claude_cli.py) launches this script, with the web server's own
Python, as its only MCP server. It speaks MCP's JSON-RPC over stdio (one JSON message per line:
initialize, tools/list, tools/call, ping) with the tool definitions of providers/tools.json,
which gen_tools.py writes from tools/biblica_mcp.py's FastMCP server: the same names, schemas,
descriptions and instructions Claude Desktop sees. Each call is POSTed to the web server's
internal endpoint (BIBLICA_CHAT_URL, loopback only, header X-Biblica-Chat-Key =
BIBLICA_CHAT_KEY), where the models are already warm. No third-party package, so it runs from
the installed app on Windows as well (no uv, no `mcp` package).

Read-only by construction: only the seven read-only tools are listed and forwarded, and the web
server refuses any other name. After BIBLICA_CHAT_TOOL_CAP calls (one CLI turn starts one
proxy, so this counts the turn) the tools answer without searching.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from providers import tools as T  # noqa: E402

URL = os.environ.get("BIBLICA_CHAT_URL", "http://127.0.0.1:8770/api/_chat_tool")
KEY = os.environ.get("BIBLICA_CHAT_KEY", "")
TIMEOUT = 110
CAP = int(os.environ.get("BIBLICA_CHAT_TOOL_CAP") or 0)
CALLS = [0]
LIMIT_MSG = ("tool limit reached ({n} calls in this answer): do not call more tools; answer now "
             "with the passages you have already read, citing them, and say briefly what you "
             "could not check")
PROTOCOL = "2025-06-18"


def forward(name: str, arguments: dict) -> dict:
    CALLS[0] += 1
    if CAP and CALLS[0] > CAP:
        return {"error": LIMIT_MSG.format(n=CAP)}
    data = json.dumps({"tool": name, "arguments": arguments}).encode()
    req = urllib.request.Request(URL, data=data, method="POST", headers={
        "Content-Type": "application/json", "X-Biblica-Chat-Key": KEY})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read() or b"{}")
    except Exception as e:  # noqa: BLE001  the model sees the error and can say so
        return {"error": f"the library is not reachable: {type(e).__name__}"}


def handle(msg: dict) -> dict | None:
    """The reply to one JSON-RPC message (None for a notification)."""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None                                  # notifications/initialized and the like
    if method == "initialize":
        res = {"protocolVersion": params.get("protocolVersion") or PROTOCOL,
               "capabilities": {"tools": {"listChanged": False}},
               "serverInfo": {"name": "biblica", "version": "1"},
               "instructions": T.instructions()}
    elif method == "ping":
        res = {}
    elif method == "tools/list":
        res = {"tools": [{"name": t["name"], "description": t["description"],
                          "inputSchema": t["input_schema"]} for t in T.tools()]}
    elif method == "tools/call":
        name, args = str(params.get("name") or ""), params.get("arguments") or {}
        bad = T.validate(name, args)
        out = {"error": bad} if bad else forward(name, args)
        res = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
               "isError": bool(bad)}
        if isinstance(out, dict) and not bad:
            res["structuredContent"] = out
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def main() -> int:
    stdin = open(sys.stdin.fileno(), encoding="utf-8", errors="replace", closefd=False)
    stdout = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False, newline="\n")
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            msgs = msg if isinstance(msg, list) else [msg]
            replies = [r for r in (handle(m) for m in msgs if isinstance(m, dict)) if r]
            out = replies if isinstance(msg, list) else (replies[0] if replies else None)
        if out:
            stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
