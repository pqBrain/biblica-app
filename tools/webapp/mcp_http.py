"""The library as an MCP server over Streamable HTTP, inside the web server (stdlib only).

For an MCP client on the same machine that is not the chat (OpenMausBot on the VM). The web
server already holds the models, so this adds a second listener instead of a second process:
loopback only, its own port (never the one behind the tunnel), and a bearer token on every
request. Off unless both are set:

    BIBLICA_MCP_HTTP_PORT=8772           # on the VM 8771 is where new versions are tried
    BIBLICA_MCP_TOKEN_FILE=/path/to/token     # at least 32 characters, readable by the server

Passages in a result carry links into the web app (`add_links`): `page_link` opens the Reader at
the page (through /open, because a sign-in page drops what follows `#`), `pdf_link` the whole PDF. Both need the site's own sign-in. The base address is
BIBLICA_MCP_LINK_BASE, else https:// and the first public host; without either, no links.

The seven library tools, plus those of mcp_extra.py (names, citations, catalog, compare, the
allowlisted Catholic web sources and files; decision 0164). Each
POST carries one JSON-RPC message and gets a JSON reply; there is no session and no SSE stream.
"""
from __future__ import annotations

import hmac
import json
import os
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

import mcp_app as A
import mcp_extra as X
import applog
from chat import BUSY, STARTING
from providers import tools as T

PATH = "/mcp"
MAX_BODY = 1_000_000                # make_file carries a whole document (UTF-8, escaped)
MAX_CALLS = 2                       # tool calls at once: the models run on the CPU
PROTOCOL = "2025-06-18"
CALL_WAIT_S = 20                    # for a free slot, before the call answers that it is busy
LINK_NOTE = ("\n\nLinks: put a passage's `page_link` next to its citation; give its `pdf_link` (the PDF "
             "at that page) when asked for the file. Copy links exactly, never write one.")

def link_base(public: tuple[str, ...] = (), env=None) -> str | None:
    env = os.environ if env is None else env
    base = env.get("BIBLICA_MCP_LINK_BASE") or next(
        (f"https://{h}" for h in public if "*" not in h), None)
    return base.rstrip("/") if base else None


def pdf_link(base: str, book: str, page: int | None) -> str:
    """The PDF, at `page` when one is cited. `page` goes through /open as a query, which a
    sign-in keeps, and becomes the viewer's #page= fragment after it."""
    if page is None:
        return f"{base}/api/pdf?{urlencode({'book': book})}"
    return f"{base}/open?{urlencode({'book': book, 'pdf': page, 'as': 'pdf'})}"


def add_links(out, base: str | None, books: dict, book=None):
    """A copy of a tool result with links added to every passage or book in it. A nested entry
    without its own `book_id` belongs to the book above it. A book that is not a PDF (EPUB, DOCX,
    open texts) gets the Reader link only."""
    if not base:
        return out
    if isinstance(out, list):
        return [add_links(x, base, books, book) for x in out]
    if not isinstance(out, dict):
        return out
    inner = out.get("book")
    own = out.get("book_id") or (inner.get("book_id") if isinstance(inner, dict) else None)
    book = own or book
    res = {k: add_links(v, base, books, book) if k != "book" else v for k, v in out.items()}
    b = books.get(book) if isinstance(book, str) else None
    if b is None or not ("book_id" in out or "pdf_page" in out or "pdf_pages" in out):
        return res
    pdf = out.get("pdf_page", out.get("pdf_pages"))     # a chunk read whole: 7 or "7-8"
    pdf = pdf[0] if isinstance(pdf, list) and pdf else pdf
    if isinstance(pdf, str) and pdf.split("-")[0].isdigit():
        pdf = int(pdf.split("-")[0])
    where = {"book": book}
    cid = out.get("chunk_id", out.get("id"))             # the passage: /open highlights it
    if isinstance(cid, int) and ("pdf_page" in out or "pdf_pages" in out):
        where["chunk"] = cid
    if isinstance(pdf, int):
        where["pdf"] = pdf
    elif isinstance(out.get("line"), int):
        where["line"] = out["line"]
    res["page_link"] = f"{base}/open?{urlencode(where)}"
    if str(b.meta.get("source") or "").lower().endswith(".pdf"):
        res["pdf_link"] = pdf_link(base, book, pdf if isinstance(pdf, int) else None)
    return res


def check(spec: dict, args) -> str | None:
    """None when `args` fit the schema of an extra tool, else a short reason."""
    if not isinstance(args, dict):
        return "arguments must be an object"
    if unknown := set(args) - set(spec["input_schema"].get("properties", {})):
        return f"unknown arguments: {', '.join(sorted(unknown))}"
    try:
        import jsonschema
    except ImportError:                      # pragma: no cover  (a dependency of server.py)
        return None
    try:
        jsonschema.validate(args, spec["input_schema"])
    except jsonschema.ValidationError as e:
        return f"invalid arguments: {e.message[:200]}"
    return None


class _Caller(threading.local):
    """The MCP call this thread serves: how long it may still queue, what it waited, and
    whether its client is still there."""

    check = None
    deadline = 0.0
    lock_s = 0.0

    def left(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

    def gone(self) -> bool:
        return bool(self.check and self.check())

    def waited(self, seconds: float) -> None:
        self.lock_s += seconds


CALLER = _Caller()
GONE = "the client gave up before the call could start"


def hung_up(sock) -> bool:
    """The other end closed the connection (nothing to read but the end of it)."""
    try:
        if not select.select([sock], [], [], 0)[0]:
            return False
        return sock.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def handle(msg: dict, run, extra: list[dict] | None = None) -> dict | None:
    """The reply to one JSON-RPC message (None for a notification). `run(name, args)` answers a
    validated tool call."""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params")
    extra = X.specs(False) if extra is None else extra
    by = {t["name"]: t for t in extra}
    listed = [t for t in T.tools(web=False) if t["name"] in T.NAMES] + extra
    params = params if isinstance(params, dict) else {}
    if mid is None:
        return None
    if method == "initialize":
        res = {"protocolVersion": params.get("protocolVersion") or PROTOCOL,
               "capabilities": {"tools": {"listChanged": False}, "resources": {"listChanged": False}},
               "serverInfo": {"name": "biblica", "version": "1"},
               "instructions": T.instructions() + LINK_NOTE + X.GUIDE}
    elif method == "ping":
        res = {}
    elif method == "tools/list":
        res = {"tools": [{"name": t["name"], "description": t["description"]
                          + (LINK_NOTE if t["name"] in ("search", "read", "positions") else ""),
                          "inputSchema": t["input_schema"],
                          "annotations": {"readOnlyHint": t["name"] != "make_file",
                                          **({"title": t["title"]} if "title" in t else {})},
                          **({"title": t["title"]} if "title" in t else {}),
                          **({"_meta": t["_meta"]} if "_meta" in t else {})}
                         for t in listed]}
    elif method == "resources/list":
        res = {"resources": A.resources()}
    elif method == "resources/read":
        res = A.read_resource(str(params.get("uri") or ""))
        if res is None:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": "no such resource"}}
    elif method == "tools/call":
        name, args = str(params.get("name") or ""), params.get("arguments") or {}
        if name in T.NAMES or (name in X.CHAT_TOOLS and name in by):
            bad = T.validate(name, args)
        else:
            bad = check(by[name], args) if name in by else f"unknown tool {name!r}"
        try:
            out = {"error": bad} if bad else run(name, args)
        except Exception as e:  # noqa: BLE001  the model sees that the call failed
            out = {"error": f"the library could not answer: {type(e).__name__}"}
        failed = bool(isinstance(out, dict) and out.get("error"))
        if name == "page_image" and not failed:       # the image goes to the view, not into text
            res = {"content": [{"type": "text", "text": "page image"}], "structuredContent": out,
                   "isError": False}
        else:
            res = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                   "isError": failed}
            if name == "show_page" and not failed:
                res["structuredContent"] = out
    else:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": f"no method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def make_handler(token: str, run, extra: list[dict] | None = None):
    calls = threading.BoundedSemaphore(MAX_CALLS)

    def limited(name: str, args: dict):
        if name in X.CHAT_TOOLS + A.TOOLS_APP:      # no models: a slow web page must not hold a search
            return run(name, args)
        t0 = time.monotonic()
        CALLER.deadline, CALLER.lock_s = t0 + CALL_WAIT_S, 0.0
        slot_s, out = 0.0, None
        try:
            if not calls.acquire(timeout=CALL_WAIT_S):
                slot_s = time.monotonic() - t0
                out = {"error": BUSY}
                return out
            try:
                slot_s = time.monotonic() - t0
                out = {"error": GONE} if CALLER.gone() else run(name, args)
                return out
            finally:
                calls.release()
        finally:                              # how long calls queue, for the next slow day
            error = out.get("error") if isinstance(out, dict) else None
            applog.write("mcp", {"tool": name, "slot_s": round(slot_s, 2), "lock_s": round(CALLER.lock_s, 2),
                                 "total_s": round(time.monotonic() - t0, 2),
                                 "end": {None: "ok" if out is not None else "failed", BUSY: "busy",
                                         STARTING: "starting", GONE: "gone"}.get(error, "error")})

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
            CALLER.check = lambda: hung_up(self.connection)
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
            out = handle(msg, limited, extra)
            if out is None:
                return self.reply(202)
            self.reply(200, out)

    return Handler


class Listener(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128          # the default, 5, resets connections that arrive together


def start(run, env=None, log=print, extra: list[dict] | None = None) -> ThreadingHTTPServer | None:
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
        srv = Listener(("127.0.0.1", int(port or "")), make_handler(token, run, extra))
    except (OSError, ValueError, OverflowError) as e:     # OverflowError: port > 65535
        log(f"MCP listener is off: {e if isinstance(e, ValueError) else type(e).__name__}")
        return None
    threading.Thread(target=srv.serve_forever, name="mcp-http", daemon=True).start()
    log(f"MCP: http://127.0.0.1:{srv.server_address[1]}{PATH} (bearer token required)")
    return srv
