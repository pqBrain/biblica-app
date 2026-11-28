"""Ask chatbot for the Biblica web UI (P8.3d, decision 0052).

The Ask page chats with the library through the Claude CLI on this Mac (`claude -p`, the owner's
subscription; default model Sonnet). Each user turn starts one CLI process:

    claude -p --model sonnet --output-format stream-json --verbose --include-partial-messages
           --tools "" --allowedTools mcp__biblica__search,... --disallowedTools Bash,Edit,...
           --permission-mode dontAsk --strict-mcp-config --mcp-config <chat mcp.json>
           --setting-sources "" --disable-slash-commands --system-prompt <chat_prompt.md>
           [--resume <cli session id>]

The user's text goes on stdin, never in argv. The process runs in an empty working directory
with no built-in tool at all (`--tools ""`): it can only call the read-only Biblica MCP tools.
Book text is untrusted (prompt injection); that tool restriction is the guard, not the prompt.

The MCP server the CLI starts is tools/webapp/chat_mcp.py, a light stdio proxy: it serves the
same tool definitions as tools/biblica_mcp.py but forwards each call to this web server
(POST /api/_chat_tool, loopback only, a per-process secret), so the models already warm in the
web server answer and no CLI start loads bge-m3 again.

Endpoints (wired by small hooks in server.py)
    POST /api/chat          {message, conversation?, model?, cmid?} -> text/event-stream
                            events: meta, queue, status, tool, tool_done, delta, done, error;
                            each with `id:` = its sequence number in the turn
    GET  /api/chat/stream   ?turn=<id>&after=<seq> (or conversation=&cmid=): replay a kept turn
                            from event after+1, then follow it to the end (P8.3i)
    GET  /api/chat/turns    ?conversation=<id>: the conversation's kept turns
    POST /api/chat/stop     {turn} or {conversation, cmid}: stop a running or waiting turn
    GET  /api/chat/info     model, limits, queue length, `active` turns

P8.3i (resilience): a turn runs in its own thread and keeps its events (class Turn) for
TURN_KEEP_S after it ends; a browser that loses the stream reconnects and replays what it
missed, and a browser leaving never stops the CLI (only Stop does). A message for a
conversation that is still answering waits behind it (then resumes its CLI session) instead of
failing with "still answering". The same (conversation, cmid) again attaches to the existing
turn, so a retried POST never starts a second answer. The MCP proxy caps tool calls per turn
(TOOL_CAP) and tool results give the progress line its book label (tool_done).
    POST /api/_chat_tool    internal (loopback + secret): {name, args, kwargs} -> tool JSON

Limits: MAX_RUNNING CLI processes at once (4), a queue of MAX_QUEUED turns with the position
shown, TURN_TIMEOUT_S per answer (180 s). No per-user usage cap (owner, 2026-11-27).
Each turn is one line in build/chat/log.jsonl (time, IP, question length, tools, seconds,
first-token time, tokens, model; at most 200 characters of the answer).
"""
from __future__ import annotations

import hmac
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
import oscompat as OSC  # noqa: E402
PROMPT_FILE = HERE / "chat_prompt.md"
PROXY = HERE / "chat_mcp.py"

MODELS = {"sonnet", "opus", "haiku"}
DEFAULT_MODEL = os.environ.get("BIBLICA_CHAT_MODEL", "sonnet")
MAX_RUNNING = int(os.environ.get("BIBLICA_CHAT_MAX", "4"))
MAX_QUEUED = int(os.environ.get("BIBLICA_CHAT_QUEUE", "40"))
TURN_TIMEOUT_S = int(os.environ.get("BIBLICA_CHAT_TIMEOUT", "180"))
MAX_MESSAGE = 4000                  # characters in one user message
HEARTBEAT_S = 5
TURN_KEEP_S = int(os.environ.get("BIBLICA_CHAT_KEEP", "1800"))   # finished turns stay readable
MAX_TURNS_KEPT = 300
MAX_EVENTS = 50_000                 # per turn (an answer of 5,500 characters is ~1,500 events)
MAX_PER_CONV = 3                    # a running turn plus the questions queued behind it
TOOL_CAP = int(os.environ.get("BIBLICA_CHAT_TOOL_CAP", "10"))     # tool calls per turn (proxy)

# The only tools the CLI may call: the read-only Biblica MCP tools.
MCP_TOOLS = ("search", "read", "positions", "word_study", "passage_map", "bible_text", "cite")
ALLOWED_TOOLS = [f"mcp__biblica__{t}" for t in MCP_TOOLS]
# Every built-in tool, denied by name as well (`--tools ""` already removes them all).
DENIED_TOOLS = ["Bash", "BashOutput", "KillShell", "Edit", "MultiEdit", "Write", "Read", "Glob",
                "Grep", "LS", "WebFetch", "WebSearch", "Task", "Agent", "NotebookEdit",
                "NotebookRead", "TodoWrite", "ExitPlanMode", "SlashCommand", "Skill",
                "PowerShell", "Monitor", "ToolSearch", "Workflow"]
# The tool functions the proxy may ask this process to run (tools/biblica_mcp.py).
TOOL_FUNCS = {"tool_search", "tool_read", "tool_positions", "tool_word_study",
              "tool_passage_map", "tool_bible_text", "tool_cite"}
MODEL_FUNCS = {"tool_search", "tool_positions", "tool_word_study"}   # need the search lock

STATUS_OF = {"search": "searching", "positions": "positions", "read": "reading",
             "word_study": "word_study", "passage_map": "passage_map", "bible_text": "bible_text",
             "cite": "citing"}


def log_path() -> Path:
    return Path(os.environ.get("BIBLICA_CHAT_LOG") or ROOT / "build" / "chat" / "log.jsonl")


def state_dir() -> Path:
    """Private folder for the MCP config (holds the secret) and the conversation map."""
    d = Path(os.environ.get("BIBLICA_CHAT_STATE") or OSC.cache_root() / "biblica" / "chat")
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def work_dir() -> Path:
    """The CLI's working directory: an empty folder (no file the CLI could be told to open).
    Fixed path, so `--resume` finds the session after a server restart."""
    d = Path(os.environ.get("BIBLICA_CHAT_CWD") or OSC.cache_root() / "biblica" / "chat-cwd")
    d.mkdir(parents=True, exist_ok=True)
    for p in d.iterdir():              # keep it empty
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)
    return d


# The "About the library" section (who owns it) is local, not in the code (P8.5b: the code repo
# is public). It lives in ~/.config/biblica/chat_about.md next to web.json (BIBLICA_CHAT_ABOUT
# moves it); without it the prompt carries this neutral section.
DEFAULT_ABOUT = """# About the library

The library is a private research collection. If a user asks who owns it, say only that it is a
private library and that you have no further details; add no citation for it.
"""


def about_file() -> Path:
    v = os.environ.get("BIBLICA_CHAT_ABOUT")
    return Path(v).expanduser() if v else Path.home() / ".config" / "biblica" / "chat_about.md"


def about_section() -> str:
    try:
        text = about_file().read_text(encoding="utf-8")
    except OSError:
        return DEFAULT_ABOUT
    return text if text.strip() else DEFAULT_ABOUT


def system_prompt(mcp_instructions: str = "") -> str:
    text = PROMPT_FILE.read_text(encoding="utf-8")
    text = text.replace("{{ABOUT_LIBRARY}}\n", about_section())
    return text.replace("{{MCP_INSTRUCTIONS}}", mcp_instructions.strip())


# ---------------------------------------------------------------- the CLI command

def build_argv(model: str, mcp_config: Path, prompt: str, resume: str | None = None,
               claude: str | None = None) -> list[str]:
    """The CLI argv. The user's message is NOT in it (it goes on stdin)."""
    if model not in MODELS:
        raise ValueError(f"model must be one of {sorted(MODELS)}")
    argv = [claude or find_claude(),
            "-p", "--model", model,
            "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--tools", "",
            "--allowedTools", ",".join(ALLOWED_TOOLS),
            "--disallowedTools", ",".join(DENIED_TOOLS),
            "--permission-mode", "dontAsk",
            "--strict-mcp-config", "--mcp-config", str(mcp_config),
            "--setting-sources", "",
            "--disable-slash-commands",
            "--system-prompt", prompt]
    if resume:
        if not re.fullmatch(r"[0-9a-f-]{36}", resume):
            raise ValueError("bad session id")
        argv += ["--resume", resume]
    return argv


def find_claude() -> str:
    """The CLI: BIBLICA_CHAT_CLAUDE, else PATH, else the native installer's place (a launchd
    agent's PATH often lacks ~/.local/bin)."""
    return OSC.find_exe("claude", "BIBLICA_CHAT_CLAUDE") or "claude"


def cli_env() -> dict:
    """The CLI's environment: this user's (for the subscription login), minus Biblica secrets."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("BIBLICA_WEB_TOKEN", "BIBLICA_MCP_TOKEN")) and k not in (
               "ANTHROPIC_API_KEY",)}           # the owner's subscription, not an API key
    env.update({"MCP_TIMEOUT": "60000", "MCP_TOOL_TIMEOUT": "120000",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"})
    return env


def write_mcp_config(port: int, key: str, path: Path | None = None) -> Path:
    uv = OSC.find_exe("uv") or "uv"
    cfg = {"mcpServers": {"biblica": {
        "command": uv, "args": ["run", "--quiet", "--script", str(PROXY)],
        "env": {"UV_OFFLINE": "1", "BIBLICA_CHAT_URL": f"http://127.0.0.1:{port}/api/_chat_tool",
                "BIBLICA_CHAT_KEY": key, "BIBLICA_CHAT_TOOL_CAP": str(TOOL_CAP)}}}}
    p = path or state_dir() / "mcp.json"
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=1)
    return p


# ---------------------------------------------------------------- stream parsing

def short_input(name: str, inp: dict) -> str:
    """A short human label of a tool call's input, for the status line."""
    if not isinstance(inp, dict):
        return ""
    if name in ("search", "positions"):
        qs = inp.get("queries") or ([inp["query"]] if inp.get("query") else []) or (
            [inp["claim"]] if inp.get("claim") else [])
        s = " | ".join(str(q) for q in qs[:3])
        if inp.get("ref"):
            s = (s + " " if s else "") + f"[{inp['ref']}]"
        return s[:160]
    if name == "read":
        if inp.get("chunk_id") is not None:
            return f"passage {inp['chunk_id']}"
        return f"{inp.get('book', '')} p. {inp.get('printed_page') or inp.get('pdf_page') or ''}".strip()[:160]
    for k in ("ref", "word", "book"):
        if inp.get(k):
            return str(inp[k])[:160]
    return ""


def result_label(name: str, content) -> str:
    """A short label of a tool result for the progress line (P8.3i): which book and page was
    read, how many passages a search found and from whom."""
    if isinstance(content, list):
        content = "".join(x.get("text", "") for x in content if isinstance(x, dict))
    try:
        d = json.loads(content) if isinstance(content, str) else content
    except ValueError:
        return ""
    if not isinstance(d, dict):
        return ""
    if d.get("error"):
        return str(d["error"])[:120]
    if isinstance(d.get("cite"), str) and d["cite"]:
        return d["cite"][:160]
    hits = d.get("hits")
    if isinstance(hits, list):
        names: list[str] = []
        for h in hits:
            a = str((h or {}).get("author") or "").split(";")[0].split(",")[0].strip()
            if a and a not in names:
                names.append(a)
        return f"{len(hits)} passages" + (": " + ", ".join(names[:4]) if names else "")
    b = d.get("book")
    if isinstance(b, dict) and (b.get("author") or b.get("title")):
        return ", ".join(str(x) for x in (b.get("author"), b.get("title")) if x)[:160]
    for k in ("positions", "books", "results"):
        if isinstance(d.get(k), list):
            return f"{len(d[k])} {k}"
    return ""


class StreamParser:
    """Turns stream-json lines of `claude -p` into UI events (dicts with an `event` key)."""

    def __init__(self):
        self.session_id: str | None = None
        self.model: str | None = None
        self.mcp_status: str | None = None
        self.tools: list[str] = []
        self.text_parts: list[str] = []
        self.result: dict | None = None
        self.denied: list[str] = []
        self._tool_names: dict[str, str] = {}

    def feed(self, line: str) -> list[dict]:
        line = line.strip()
        if not line.startswith("{"):
            return []
        try:
            e = json.loads(line)
        except ValueError:
            return []
        t = e.get("type")
        out: list[dict] = []
        if t == "system" and e.get("subtype") == "init":
            self.session_id = e.get("session_id") or self.session_id
            self.model = e.get("model") or self.model
            for s in e.get("mcp_servers") or []:
                if s.get("name") == "biblica":
                    self.mcp_status = s.get("status")
            out.append({"event": "status", "phase": "thinking", "model": self.model,
                        "mcp": self.mcp_status})
        elif t == "stream_event":
            ev = e.get("event") or {}
            if ev.get("type") == "content_block_delta":
                d = ev.get("delta") or {}
                if d.get("type") == "text_delta" and d.get("text"):
                    self.text_parts.append(d["text"])
                    out.append({"event": "delta", "text": d["text"]})
            elif ev.get("type") == "content_block_start":
                cb = ev.get("content_block") or {}
                if cb.get("type") == "tool_use":
                    out.append({"event": "status", "phase": "tool",
                                "tool": cb.get("name", "").split("__")[-1]})
        elif t == "assistant":
            msg = e.get("message") or {}
            self.model = msg.get("model") or self.model
            for c in msg.get("content") or []:
                if c.get("type") == "tool_use":
                    name = (c.get("name") or "").split("__")[-1]
                    self._tool_names[c.get("id")] = name
                    self.tools.append(name)
                    out.append({"event": "tool", "name": name,
                                "phase": STATUS_OF.get(name, "tool"),
                                "detail": short_input(name, c.get("input") or {})})
                elif c.get("type") == "text" and not self.text_parts and c.get("text"):
                    # no partial messages (older CLI): send the whole block at once
                    out.append({"event": "delta", "text": c["text"]})
                    self.text_parts.append(c["text"])
        elif t == "user":
            for c in (e.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    name = self._tool_names.get(c.get("tool_use_id"), "")
                    if c.get("is_error"):
                        body = c.get("content")
                        if isinstance(body, list):
                            body = " ".join(x.get("text", "") for x in body if isinstance(x, dict))
                        if "permission" in str(body).lower() or "not allowed" in str(body).lower():
                            self.denied.append(name)
                    done = {"event": "tool_done", "name": name, "detail": result_label(name, c.get("content"))}
                    if c.get("is_error"):
                        done["error"] = True
                    out.append(done)
                    out.append({"event": "status", "phase": "thinking", "after": name})
                    # a new text block may follow: separate it from the previous one
                    if self.text_parts and not self.text_parts[-1].endswith("\n\n"):
                        self.text_parts.append("\n\n")
                        out.append({"event": "delta", "text": "\n\n"})
        elif t == "result":
            self.result = e
            self.session_id = e.get("session_id") or self.session_id
            for d in e.get("permission_denials") or []:
                self.denied.append(str(d.get("tool_name")))
        return out

    @property
    def text(self) -> str:
        return "".join(self.text_parts)

    def usage(self) -> dict:
        u = (self.result or {}).get("usage") or {}
        return {k: u.get(k) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                      "cache_creation_input_tokens") if u.get(k) is not None}


# ---------------------------------------------------------------- queue

class TurnQueue:
    """At most `limit` turns run at once; the others wait in order and can see their position."""

    def __init__(self, limit: int = MAX_RUNNING, max_waiting: int = MAX_QUEUED):
        self.limit, self.max_waiting = limit, max_waiting
        self.cv = threading.Condition()
        self.running: set[str] = set()
        self.waiting: list[str] = []

    def position(self, turn: str) -> int:
        with self.cv:
            return self.waiting.index(turn) + 1 if turn in self.waiting else 0

    def enter(self, turn: str) -> bool:
        with self.cv:
            if len(self.waiting) >= self.max_waiting:
                return False
            self.waiting.append(turn)
            return True

    def wait(self, turn: str, timeout: float) -> bool:
        """Wait up to `timeout` for a slot; True once running. Call after enter()."""
        with self.cv:
            end = time.monotonic() + timeout
            while True:
                if turn not in self.waiting:
                    return False                    # cancelled
                if self.waiting[0] == turn and len(self.running) < self.limit:
                    self.waiting.pop(0)
                    self.running.add(turn)
                    self.cv.notify_all()
                    return True
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self.cv.wait(left)

    def leave(self, turn: str) -> None:
        with self.cv:
            self.running.discard(turn)
            if turn in self.waiting:
                self.waiting.remove(turn)
            self.cv.notify_all()

    def stats(self) -> dict:
        with self.cv:
            return {"running": len(self.running), "waiting": len(self.waiting), "limit": self.limit}


# ---------------------------------------------------------------- the service

class Conversations:
    """conversation id (random, given to the browser) -> CLI session id. Kept on disk so a
    restart keeps the memory of the conversation; old entries expire after 30 days."""

    TTL = 30 * 86400

    def __init__(self, path: Path):
        self.path, self.lock = path, threading.Lock()
        try:
            self.map = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.map = {}

    def _reload(self) -> None:
        """Merge what another instance (the warm second server of a restart) wrote."""
        try:
            disk = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for k, v in disk.items():
            if k not in self.map or v.get("last", 0) > self.map[k].get("last", 0):
                self.map[k] = v

    def get(self, cid: str) -> dict | None:
        with self.lock:
            if cid not in self.map:
                self._reload()
            return self.map.get(cid)

    def put(self, cid: str, session: str) -> None:
        with self.lock:
            self._reload()
            now = time.time()
            e = self.map.get(cid) or {"created": now, "turns": 0}
            e.update({"session": session, "last": now, "turns": e.get("turns", 0) + 1})
            self.map[cid] = e
            self.map = {k: v for k, v in self.map.items() if now - v.get("last", now) < self.TTL}
            tmp = self.path.with_suffix(f".{os.getpid()}.tmp")    # two instances during a restart
            tmp.write_text(json.dumps(self.map), encoding="utf-8")
            os.chmod(tmp, 0o600)
            OSC.replace(tmp, self.path)


class Turn:
    """One answer: its events kept server-side in order (P8.3i), so a browser whose connection
    dropped (iOS Safari, a phone locked, the tunnel) comes back with
    GET /api/chat/stream?turn=<id>&after=<seq> and gets every event it missed, once. The CLI
    runs to the end whether or not a browser is listening; only Stop ends it early."""

    def __init__(self, tid: str, cid: str, cmid: str | None = None):
        self.id, self.cid, self.cmid = tid, cid, cmid
        self.events: list[tuple[int, dict]] = []
        self.cv = threading.Condition()
        self.done = False
        self.started, self.ended = time.time(), None
        self.rec: dict = {}
        self.thread: threading.Thread | None = None

    def emit(self, ev: dict) -> None:
        if ev.get("event") == "ping":
            return                                  # heartbeats belong to each connection
        with self.cv:
            if len(self.events) < MAX_EVENTS or ev.get("event") != "delta":
                self.events.append((len(self.events) + 1, dict(ev)))
            else:                                   # never seen: keep the text, in the last delta
                seq, last = self.events[-1]
                if last.get("event") == "delta":
                    last["text"] = last.get("text", "") + ev.get("text", "")
            self.cv.notify_all()

    def finish(self) -> None:
        with self.cv:
            self.done, self.ended = True, time.time()
            self.cv.notify_all()

    @property
    def last_seq(self) -> int:
        with self.cv:
            return len(self.events)

    def follow(self, after: int = 0, wait: float = HEARTBEAT_S):
        """Yield (seq, event) for every event after `after`, waiting for new ones; (None, None)
        when nothing came for `wait` seconds (the caller sends a heartbeat). Ends once the turn
        is done and everything has been yielded."""
        i = max(0, int(after or 0))
        while True:
            with self.cv:
                if i >= len(self.events) and not self.done:
                    self.cv.wait(wait)
                batch, done = self.events[i:], self.done
            if batch:
                for seq, ev in batch:
                    yield seq, dict(ev)
                i = batch[-1][0]
            elif done:
                return
            else:
                yield None, None

    def summary(self) -> dict:
        return {"turn": self.id, "cmid": self.cmid, "done": self.done, "seq": self.last_seq,
                "started": round(self.started, 1)}


class ChatService:
    def __init__(self, run_tool=None, port: int = 8770, mcp_instructions: str = "",
                 claude: str | None = None, state: Path | None = None, cwd: Path | None = None):
        self.key = secrets.token_urlsafe(32)
        self.port = port
        self.run_tool = run_tool
        self.claude = claude
        self.state = state or state_dir()
        self.cwd = cwd or work_dir()
        self.mcp_config = write_mcp_config(port, self.key, self.state / f"mcp-{port}.json")   # one per instance
        self.prompt = system_prompt(mcp_instructions)
        self.queue = TurnQueue()
        self.convs = Conversations(self.state / "conversations.json")
        self.procs: dict[str, subprocess.Popen] = {}
        self.cancelled: set[str] = set()
        self.turns: dict[str, Turn] = {}        # turn id -> Turn (kept TURN_KEEP_S after the end)
        self.pending: dict[str, list[str]] = {}  # conversation -> its unfinished turns, in order
        self.lock = threading.Lock()

    # -- internal tool endpoint (the MCP proxy) --

    def check_key(self, got: str | None) -> bool:
        return bool(got) and hmac.compare_digest(got.encode(), self.key.encode())

    def tool(self, body: dict) -> dict:
        name = str((body or {}).get("name") or "")
        if name not in TOOL_FUNCS or self.run_tool is None:
            return {"error": f"unknown tool {name!r}"}
        args = body.get("args") or []
        kwargs = body.get("kwargs") or {}
        if not isinstance(args, list) or not isinstance(kwargs, dict):
            return {"error": "bad arguments"}
        return self.run_tool(name, args, kwargs)

    # -- turns --

    def info(self) -> dict:
        with self.lock:
            active = sum(1 for t in self.turns.values() if not t.done)
        return {"model": DEFAULT_MODEL, "models": sorted(MODELS), "max_running": MAX_RUNNING,
                "timeout_s": TURN_TIMEOUT_S, "max_message": MAX_MESSAGE, "tool_cap": TOOL_CAP,
                "keep_s": TURN_KEEP_S, "active": active, **self.queue.stats()}

    def _prune(self) -> None:
        """Drop finished turns older than TURN_KEEP_S, and the oldest finished ones above
        MAX_TURNS_KEPT. Call with self.lock held."""
        now = time.time()
        for tid in [k for k, t in self.turns.items() if t.done and now - (t.ended or now) > TURN_KEEP_S]:
            del self.turns[tid]
        extra = len(self.turns) - MAX_TURNS_KEPT
        if extra > 0:
            for tid in [k for k, t in sorted(self.turns.items(), key=lambda kv: kv[1].started)
                        if t.done][:extra]:
                del self.turns[tid]

    def find(self, turn: str | None = None, conversation: str | None = None,
             cmid: str | None = None) -> Turn | None:
        """A kept turn by its id, or by (conversation, client message id)."""
        with self.lock:
            self._prune()
            if turn:
                return self.turns.get(str(turn))
            if conversation and cmid:
                for t in self.turns.values():
                    if t.cid == conversation and t.cmid == cmid:
                        return t
        return None

    def conversation(self, cid: str) -> list[dict]:
        """The kept turns of a conversation (oldest first), for a page that reopens."""
        with self.lock:
            self._prune()
            ts = sorted((t for t in self.turns.values() if t.cid == cid), key=lambda t: t.started)
        return [t.summary() for t in ts]

    def stop(self, turn: str) -> bool:
        with self.lock:
            t = self.turns.get(turn)
            p = self.procs.get(turn)
            if (t is None and p is None) or (t is not None and t.done):
                return False
            self.cancelled.add(turn)
        if p is None:
            self.queue.leave(turn)
        with self.queue.cv:
            self.queue.cv.notify_all()
        if t is not None:
            with t.cv:
                t.cv.notify_all()
        for o in list(self.turns.values()):         # wake a turn waiting behind this one
            with o.cv:
                o.cv.notify_all()
        if p is not None and p.poll() is None:
            OSC.kill_tree(p)
            return True
        return p is None

    def start(self, message: str, conversation: str | None, model: str | None, ip: str = "",
              cmid: str | None = None) -> Turn:
        """Start one turn in its own thread and return it at once; read it with Turn.follow().
        The same (conversation, cmid) again (a client retrying a POST whose answer it never
        saw) returns the turn already running or kept, not a second answer."""
        message = (message or "").strip()
        model = model if model in MODELS else DEFAULT_MODEL
        if cmid is not None and not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", str(cmid)):
            cmid = None
        if conversation and not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", str(conversation)):
            conversation = None
        cid = conversation or secrets.token_urlsafe(18)
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "ip": ip, "q_len": len(message),
               "model": model, "tools": [], "s": None, "ttft_s": None}
        bad = None
        if not message:
            bad = {"event": "error", "code": "empty", "message": "empty message"}
        elif len(message) > MAX_MESSAGE:
            bad = {"event": "error", "code": "too_long", "message": f"message longer than {MAX_MESSAGE} characters"}
        with self.lock:
            self._prune()
            if conversation and cmid and not bad:
                for t in self.turns.values():
                    if t.cid == cid and t.cmid == cmid:
                        return t                    # the retry of a POST: attach to it
            t = Turn(uuid.uuid4().hex, cid, cmid)
            if not bad and len(self.pending.get(cid, [])) >= MAX_PER_CONV:
                bad = {"event": "error", "code": "busy",
                       "message": "this conversation already has questions waiting; wait for the answer"}
            if bad:
                t.emit(bad)
                t.rec = {**rec, "error": bad["code"]}
                t.finish()
                return t
            self.turns[t.id] = t
            self.pending.setdefault(cid, []).append(t.id)
        t.thread = threading.Thread(target=self._body, args=(t, message, model, rec), daemon=True)
        t.thread.start()
        return t

    def turn(self, message: str, conversation: str | None, model: str | None, emit, ip: str = "",
             cmid: str | None = None) -> dict:
        """Run one turn and send its events to `emit` until it ends (a synchronous reader of
        start(); used by the tests and the bench). Returns the log record."""
        t = self.start(message, conversation, model, ip, cmid)
        try:
            for _, ev in t.follow(0, HEARTBEAT_S):
                emit(ev if ev is not None else {"event": "ping"})
        except OSError:
            pass
        return t.rec

    def _body(self, t: Turn, message: str, model: str, rec: dict) -> None:
        t0 = t.started
        emit, cid, turn = t.emit, t.cid, t.id
        rec.update({"conv": cid[:6], "turn": turn[:8]})
        try:
            with self.lock:
                order = self.pending.get(cid, [])
                prev = self.turns.get(order[order.index(turn) - 1]) if order.index(turn) > 0 else None
            known = None if prev else self.convs.get(cid)
            emit({"event": "meta", "conversation": cid, "turn": turn, "model": model,
                  "resumed": bool(known) or prev is not None, "cmid": t.cmid})
            if prev is not None:
                # another question of this conversation is still answering: wait for it, then
                # resume its CLI session (P8.3i; this used to fail with "still answering")
                emit({"event": "queue", "position": 0, "behind": prev.id})
                rec["behind"] = prev.id[:8]
                while True:
                    with self.lock:
                        order = self.pending.get(cid, [])
                        ahead = order[:order.index(turn)] if turn in order else []
                    if not ahead:
                        break
                    if turn in self.cancelled:
                        emit({"event": "error", "code": "stopped", "message": "stopped"})
                        rec["error"] = "stopped_waiting"
                        return
                    if time.time() - t0 > TURN_TIMEOUT_S * 3:
                        emit({"event": "error", "code": "timeout", "message": "waited too long for the previous answer"})
                        rec["error"] = "wait_timeout"
                        return
                    first = self.turns.get(ahead[0])
                    if first is None:
                        time.sleep(0.2)
                        continue
                    with first.cv:
                        if not first.done:
                            first.cv.wait(HEARTBEAT_S)
                known = self.convs.get(cid)
                rec["waited_s"] = round(time.time() - t0, 1)
            rec["resumed"] = bool(known)
            if not self.queue.enter(turn):
                emit({"event": "error", "code": "full", "message": "too many questions are waiting; try again in a minute"})
                rec["error"] = "queue_full"
                return
            pos = self.queue.position(turn)
            if pos > 1 or self.queue.stats()["running"] >= self.queue.limit:
                emit({"event": "queue", "position": pos})
            while not self.queue.wait(turn, HEARTBEAT_S):
                if turn in self.cancelled or self.queue.position(turn) == 0:
                    emit({"event": "error", "code": "stopped", "message": "stopped"})
                    rec["error"] = "stopped_in_queue"
                    return
                if time.time() - t0 > TURN_TIMEOUT_S * 3:
                    emit({"event": "error", "code": "timeout", "message": "waited too long in the queue"})
                    rec["error"] = "queue_timeout"
                    return
                emit({"event": "queue", "position": self.queue.position(turn)})
            rec["queued_s"] = round(time.time() - t0, 1)
            emit({"event": "status", "phase": "starting", "model": model})
            res = self._run(turn, message, model, known.get("session") if known else None, emit, rec, t0)
            if res.get("session") and not res.get("error"):
                self.convs.put(cid, res["session"])
            elif res.get("session") and res.get("error") == "stopped" and res.get("text"):
                self.convs.put(cid, res["session"])
        except Exception as e:  # noqa: BLE001  a bug must not leave the conversation locked
            rec["error"] = f"internal: {type(e).__name__}"
            emit({"event": "error", "code": "internal", "message": f"{type(e).__name__}: {e}"})
        finally:
            self.queue.leave(turn)
            with self.lock:
                order = self.pending.get(cid, [])
                if turn in order:
                    order.remove(turn)
                if not order:
                    self.pending.pop(cid, None)
                self.cancelled.discard(turn)
                self.procs.pop(turn, None)
            rec["s"] = round(time.time() - t0, 1)
            t.rec = rec
            write_log(rec)
            t.finish()

    def _run(self, turn, message, model, resume, emit, rec, t0) -> dict:
        argv = build_argv(model, self.mcp_config, self.prompt, resume, self.claude)
        p = subprocess.Popen(OSC.script_argv(argv), cwd=self.cwd, env=cli_env(), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace", bufsize=1,
                             **OSC.popen_group_kwargs())
        with self.lock:
            self.procs[turn] = p
            if turn in self.cancelled:
                OSC.kill_tree(p)
        lines: queue.Queue = queue.Queue()
        err_tail: list[str] = []

        def pump():
            for ln in p.stdout:
                lines.put(ln)
            lines.put(None)

        def drain():
            for ln in p.stderr:
                err_tail.append(ln)
                del err_tail[:-40]

        threading.Thread(target=pump, daemon=True).start()
        threading.Thread(target=drain, daemon=True).start()
        try:
            p.stdin.write(message)
            p.stdin.close()
        except OSError:
            pass
        sp = StreamParser()
        deadline = t0 + TURN_TIMEOUT_S + rec.get("queued_s", 0)
        error = None
        try:
            while True:
                left = deadline - time.time()
                if left <= 0:
                    error = "timeout"
                    break
                try:
                    ln = lines.get(timeout=min(HEARTBEAT_S, left))
                except queue.Empty:
                    continue
                if ln is None:
                    break
                for ev in sp.feed(ln):
                    if ev["event"] == "delta" and rec["ttft_s"] is None:
                        rec["ttft_s"] = round(time.time() - t0, 1)
                    emit(ev)
        finally:
            if p.poll() is None:
                OSC.kill_tree(p)
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                pass
        if turn in self.cancelled:
            error = "stopped"
        rec.update({"tools": sp.tools, "tokens": sp.usage(), "mcp": sp.mcp_status,
                    "answer_chars": len(sp.text), "answer_head": sp.text[:200],
                    "model_id": sp.model, "denied": sp.denied or None})
        r = sp.result or {}
        if error is None and (not r or r.get("is_error")):
            msg = r.get("result") or "".join(err_tail)[-500:] or f"the CLI exited with code {p.returncode}"
            if resume and not sp.session_id and "No conversation found" in msg:
                msg = "the conversation could not be resumed; start a new one"
            error = "cli_error"
            rec["cli_error"] = str(msg)[:300]
        rec["error"] = error
        rec["cost_usd_api_equiv"] = r.get("total_cost_usd")
        try:
            if error in (None,):
                emit({"event": "done", "model": sp.model or model, "seconds": round(time.time() - t0, 1),
                      "ttft_s": rec["ttft_s"], "tools": sp.tools, "tokens": sp.usage()})
            elif error == "timeout":
                emit({"event": "error", "code": "timeout", "message": f"no complete answer in {TURN_TIMEOUT_S} s"})
            elif error == "stopped":
                emit({"event": "error", "code": "stopped", "message": "stopped"})
            elif error == "cli_error":
                emit({"event": "error", "code": "cli", "message": rec["cli_error"]})
        except OSError:
            pass
        return {"session": sp.session_id, "error": error, "text": sp.text}


LOG_LOCK = threading.Lock()


def write_log(rec: dict) -> None:
    rec = dict(rec)
    if rec.get("answer_head"):
        rec["answer_head"] = rec["answer_head"][:200]
    p = log_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with LOG_LOCK, p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- HTTP glue (server.py hooks)

SERVICE: ChatService | None = None


def configure(service: ChatService) -> None:
    global SERVICE
    SERVICE = service


def make_tool_runner(M, lock: threading.Lock, ready: threading.Event | None = None, wait_s: float = 60):
    """run_tool for the internal endpoint: the MCP functions of this process (models warm)."""

    def run(name: str, args: list, kwargs: dict) -> dict:
        fn = getattr(M, name)
        if name in MODEL_FUNCS:
            if ready is not None and not ready.wait(wait_s):
                return {"error": "the search models are still loading; try again in 20 s"}
            with lock:
                return fn(*args, **kwargs)
        return fn(*args, **kwargs)
    return run


def owns(path: str) -> bool:
    return path in ("/api/chat", "/api/chat/stop", "/api/chat/info", "/api/chat/stream",
                    "/api/chat/turns", "/api/_chat_tool")


def stream_turn(h, t: Turn, after: int = 0) -> None:
    """Send a turn's events as Server-Sent Events (`id:` = the event's sequence number), from
    `after` on, until it ends. A browser that goes away only ends this connection: the turn
    keeps running and stays readable for TURN_KEEP_S (P8.3i)."""
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream; charset=utf-8")
    h.send_header("Cache-Control", "no-store, no-transform")
    h.send_header("X-Accel-Buffering", "no")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Connection", "close")
    h.end_headers()
    h.close_connection = True
    try:
        # a first comment at once: some proxies hold a response until its first bytes
        h.wfile.write(b": open\n\n")
        h.wfile.flush()
        for seq, ev in t.follow(after, HEARTBEAT_S):
            if ev is None:
                chunk = b": ping\n\n"
            else:
                name = ev.pop("event")
                chunk = f"id: {seq}\nevent: {name}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
            h.wfile.write(chunk)
            h.wfile.flush()
    except OSError:
        pass                                        # the browser went: the turn goes on


def handle_get(h, path: str, qs: dict | None = None) -> bool:
    qs = qs or {}
    if path not in ("/api/chat/info", "/api/chat/stream", "/api/chat/turns"):
        return False
    if SERVICE is None:
        h.jsend(503, {"error": "the chat is not available on this server"})
    elif path == "/api/chat/info":
        h.jsend(200, SERVICE.info())
    elif path == "/api/chat/turns":
        cid = str(qs.get("conversation") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", cid):
            h.jsend(400, {"error": "give conversation"})
        else:
            h.jsend(200, {"conversation": cid, "turns": SERVICE.conversation(cid)})
    else:
        t = SERVICE.find(qs.get("turn"), qs.get("conversation"), qs.get("cmid"))
        if t is None:
            h.jsend(404, {"error": "this answer is no longer on the server", "code": "gone"})
            return True
        try:
            after = max(0, int(qs.get("after") or 0))
        except ValueError:
            after = 0
        stream_turn(h, t, after)
    return True


def handle_post(h, path: str, body) -> bool:
    """POST hooks. `h` is the server's request handler (jsend, wfile, public, client_ip)."""
    if not owns(path) or path in ("/api/chat/info", "/api/chat/stream", "/api/chat/turns"):
        return False
    if SERVICE is None:
        h.jsend(503, {"error": "the chat is not available on this server"})
        return True
    if path == "/api/_chat_tool":
        if h.public or h.client_address[0] not in ("127.0.0.1", "::1") \
                or not SERVICE.check_key(h.headers.get("X-Biblica-Chat-Key")):
            h.jsend(403, {"error": "forbidden"})
            return True
        try:
            out = SERVICE.tool(body if isinstance(body, dict) else {})
        except Exception as e:  # noqa: BLE001  the CLI sees the error text
            out = {"error": f"{type(e).__name__}: {e}"}
        h.jsend(200, out)
        return True
    body = body if isinstance(body, dict) else {}
    if path == "/api/chat/stop":
        tid = str(body.get("turn") or "")
        if not tid and body.get("conversation") and body.get("cmid"):   # stopped before its meta
            t = SERVICE.find(None, str(body["conversation"]), str(body["cmid"]))
            tid = t.id if t else ""
        h.jsend(200, {"stopped": SERVICE.stop(tid) if tid else False})
        return True
    # /api/chat: start the turn, then stream it (Server-Sent Events over the POST response)
    t = SERVICE.start(str(body.get("message") or ""), body.get("conversation") or None,
                      body.get("model") or None, ip=h.client_ip(), cmid=body.get("cmid") or None)
    stream_turn(h, t, 0)
    return True
