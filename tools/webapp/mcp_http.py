"""The library as an MCP server over Streamable HTTP, inside the web server (stdlib only).

For an MCP client on the same machine that is not the chat (OpenMausBot on the VM). The web
server already holds the models, so this adds a second listener instead of a second process:
loopback only, its own port (never the one behind the tunnel), and a bearer token on every
request. Off unless both are set:

    BIBLICA_MCP_HTTP_PORT=8771
    BIBLICA_MCP_TOKEN_FILE=/path/to/token     # at least 32 characters, readable by the server

Only the seven read-only library tools are listed and run (no web tools, no file tools). Each
POST carries one JSON-RPC message and gets a JSON reply; there is no session and no SSE stream.
"""
from __future__ import annotations

import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from providers import tools as T

PATH = "/mcp"
MAX_BODY = 100_000
MAX_CALLS = 2                       # tool calls at once: the models run on the CPU
PROTOCOL = "2025-06-18"


def handle(msg: dict, run) -> dict | None:
    """The reply to one JSON-RPC message (None for a notification). `run(name, args)` answers a
    validated tool call."""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params")
    params = params if isinstance(params, dict) else {}
    if mid is None:
        return None
    if method == "initialize":
        res = {"protocolVersion": params.get("protocolVersion") or PROTOCOL,
               "capabilities": {"tools": {"listChanged": False}},
               "serverInfo": {"name": "biblica", "version": "1"},
               "instructions": T.instructions()}
    elif method == "ping":
        res = {}
    elif method == "tools/list":
        res = {"tools": [{"name": t["name"], "description": t["description"],
                          "inputSchema": t["input_schema"],
                          "annotations": {"readOnlyHint": True}}
                         for t in T.tools(web=False) if t["name"] in T.NAMES]}
    elif method == "tools/call":
        name, args = str(params.get("name") or ""), params.get("arguments") or {}
        bad = T.validate(name, args) if name in T.NAMES else f"unknown tool {name!r}"
        try:
            out = {"error": bad} if bad else run(name, args)
        except Exception as e:  # noqa: BLE001  the model sees that the call failed
            out = {"error": f"the library could not answer: {type(e).__name__}"}
        res = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
               "isError": bool(isinstance(out, dict) and out.get("error"))}
    else:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def make_handler(token: str, run):
    calls = threading.BoundedSemaphore(MAX_CALLS)

    def limited(name: str, args: dict):
        with calls:
            return run(name, args)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 120

        def log_message(self, *_a) -> None:      # no request lines in the log
            pass

        def reply(self, code: int, obj=None, **headers) -> None:
            data = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode()
            if code >= 400:
                self.close_connection = True     # the body may be unread
            self.send_response(code)
            if data:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers.items():
                self.send_header(k.replace("_", "-"), v)
            self.end_headers()
            self.wfile.write(data)

        def allowed(self) -> bool:
            got = (self.headers.get("Authorization") or "").encode("latin-1", "replace")
            if not hmac.compare_digest(got, f"Bearer {token}".encode()):
                self.reply(401, {"error": "unauthorized"}, WWW_Authenticate="Bearer")
            elif self.headers.get("Origin"):     # browsers send it; MCP clients here do not
                self.reply(403, {"error": "forbidden"})
            elif self.path != PATH:
                self.reply(404, {"error": "no such endpoint"})
            else:
                return True
            return False

        def do_GET(self) -> None:
            if self.allowed():
                self.reply(405, {"error": "use POST"}, Allow="POST")

        do_DELETE = do_GET

        def do_POST(self) -> None:
            if not self.allowed():
                return
            try:
                n = int(self.headers.get("Content-Length") or -1)
            except ValueError:
                n = -1
            if not 0 <= n <= MAX_BODY:
                return self.reply(413, {"error": "bad or too large request"})
            try:
                msg = json.loads(self.rfile.read(n))
            except ValueError:
                msg = None
            if not isinstance(msg, dict):
                return self.reply(400, {"jsonrpc": "2.0", "id": None,
                                        "error": {"code": -32700, "message": "parse error"}})
            out = handle(msg, limited)
            if out is None:
                return self.reply(202)
            self.reply(200, out)

    return Handler


def start(run, env=None, log=print) -> ThreadingHTTPServer | None:
    """Start the listener in a background thread when the environment asks for it. A bad or
    missing setting leaves it off and says why; it never stops the web server."""
    env = os.environ if env is None else env
    port, file = env.get("BIBLICA_MCP_HTTP_PORT"), env.get("BIBLICA_MCP_TOKEN_FILE")
    if not port and not file:
        return None
    try:
        token = Path(file or "").read_text(encoding="utf-8").strip()
        if len(token) < 32:
            raise ValueError("the token is shorter than 32 characters")
        srv = ThreadingHTTPServer(("127.0.0.1", int(port or "")), make_handler(token, run))
    except (OSError, ValueError) as e:
        log(f"MCP listener is off: {e if isinstance(e, ValueError) else type(e).__name__}")
        return None
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, name="mcp-http", daemon=True).start()
    log(f"MCP: http://127.0.0.1:{srv.server_address[1]}{PATH} (bearer token required)")
    return srv
