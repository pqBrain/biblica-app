"""Provider `claude_cli`: one `claude -p` process per turn on the owner's subscription
(P8.3d, decision 0052; moved here in P8.3l, unchanged in behaviour).

    claude -p --model sonnet --output-format stream-json --verbose --include-partial-messages
           --tools "" --allowedTools mcp__biblica__search,... --disallowedTools Bash,Edit,...
           --permission-mode dontAsk --strict-mcp-config --mcp-config <chat mcp.json>
           --setting-sources "" --disable-slash-commands --system-prompt <prompt>
           [--resume <cli session id>]

The user's text goes on stdin, never in argv. The CLI runs in an empty working directory with
no built-in tool (`--tools ""`): it can only call the read-only Biblica MCP tools, served by
chat_mcp.py (stdlib only) started with this server's own Python, so it works the same from the
installed app on Windows (claude.exe of the native installer; `claude.cmd` from npm would pass
the system prompt through cmd.exe and is not used). Stop kills the whole process tree
(oscompat.kill_tree: process group on POSIX, taskkill /T on Windows).
"""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEBAPP = HERE.parent
sys.path.insert(0, str(WEBAPP.parent))
import oscompat as OSC  # noqa: E402
from providers.base import Provider, Result, TurnContext  # noqa: E402

PROXY = WEBAPP / "chat_mcp.py"
MODELS = {"sonnet", "opus", "haiku"}
MCP_TOOLS = ("search", "read", "positions", "word_study", "passage_map", "bible_text", "cite",
             "catholic_search", "web_read", "make_file", "file_content")
ALLOWED_TOOLS = [f"mcp__biblica__{t}" for t in MCP_TOOLS]
# The prompt and tool descriptions name tools bare (make_file); in the CLI they are
# mcp__biblica__<name>, and a model that calls the bare name gets "No such tool available"
# (seen live 2026-12-06 with make_file). This note goes at the end of the CLI's system prompt.
NAMES_NOTE = ("\n\n# Tool names here\nIn this app every tool carries the prefix mcp__biblica__: call "
              + ", ".join(ALLOWED_TOOLS) + ". A bare name such as make_file does not exist; use "
              "mcp__biblica__make_file.")
# P8.8: the CLI's own WebSearch (links and snippets only) when web lookup is on; pages are read
# with the allowlisted web_read, never with WebFetch
WEB_BUILTIN = "WebSearch"
DENIED_TOOLS = ["Bash", "BashOutput", "KillShell", "Edit", "MultiEdit", "Write", "Read", "Glob",
                "Grep", "LS", "WebFetch", "WebSearch", "Task", "Agent", "NotebookEdit",
                "NotebookRead", "TodoWrite", "ExitPlanMode", "SlashCommand", "Skill",
                "PowerShell", "Monitor", "ToolSearch", "Workflow"]
STATUS_OF = {"search": "searching", "positions": "positions", "read": "reading",
             "word_study": "word_study", "passage_map": "passage_map", "bible_text": "bible_text",
             "cite": "citing", "catholic_search": "web", "web_read": "web_read", "WebSearch": "web",
             "web_search": "web", "make_file": "make_file", "file_content": "file_content"}


def find_claude() -> str:
    """BIBLICA_CHAT_CLAUDE, else PATH, else the native installer's place (claude.exe on
    Windows; a launchd agent's PATH often lacks ~/.local/bin)."""
    return OSC.find_exe("claude", "BIBLICA_CHAT_CLAUDE") or "claude"


def build_argv(model: str, mcp_config: Path, prompt: str, resume: str | None = None,
               claude: str | None = None, web: bool = False) -> list[str]:
    """The CLI argv. The user's message is NOT in it (it goes on stdin). `web` (P8.8) lets the
    CLI use its WebSearch tool as well; every other built-in tool stays off."""
    if model not in MODELS:
        raise ValueError(f"model must be one of {sorted(MODELS)}")
    web_mcp = [f"mcp__biblica__{t}" for t in ("catholic_search", "web_read")]
    allowed = [t for t in ALLOWED_TOOLS if web or t not in web_mcp] + ([WEB_BUILTIN] if web else [])
    denied = [t for t in DENIED_TOOLS if not (web and t == WEB_BUILTIN)] + ([] if web else web_mcp)
    argv = [claude or find_claude(),
            "-p", "--model", model,
            "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--tools", WEB_BUILTIN if web else "",
            "--allowedTools", ",".join(allowed),
            "--disallowedTools", ",".join(denied),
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


def cli_env() -> dict:
    """The CLI's environment: this user's (for the subscription login), minus Biblica secrets
    and any API key (the subscription, not an API key, pays for this provider)."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("BIBLICA_WEB_TOKEN", "BIBLICA_MCP_TOKEN", "BIBLICA_KEYSTORE"))
           and k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    env.update({"MCP_TIMEOUT": "60000", "MCP_TOOL_TIMEOUT": "120000",
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"})
    return env


def write_mcp_config(port: int, key: str, path: Path, tool_cap: int = 10) -> Path:
    """The CLI's MCP config: chat_mcp.py run by this Python (stdlib only, so no uv needed)."""
    cfg = {"mcpServers": {"biblica": {
        "command": sys.executable, "args": ["-X", "utf8", str(PROXY)],
        "env": {"BIBLICA_CHAT_URL": f"http://127.0.0.1:{port}/api/_chat_tool",
                "BIBLICA_CHAT_KEY": key, "BIBLICA_CHAT_TOOL_CAP": str(tool_cap),
                "PYTHONIOENCODING": "utf-8"}}}}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=1)
    return path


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
    if name in ("catholic_search", "WebSearch", "web_search"):
        return str(inp.get("query") or "")[:160]
    if name == "web_read":
        return str(inp.get("url") or "").removeprefix("https://")[:160]
    if name == "make_file":
        return f"{inp.get('format', '')}: {inp.get('title', '')}"[:160]
    if name == "read":
        if inp.get("chunk_id") is not None:
            return f"passage {inp['chunk_id']}"
        return f"{inp.get('book', '')} p. {inp.get('printed_page') or inp.get('pdf_page') or ''}".strip()[:160]
    for k in ("ref", "word", "book"):
        if inp.get(k):
            return str(inp[k])[:160]
    return ""


def result_label(name: str, content) -> str:
    """A short label of a tool result for the progress line (P8.3i)."""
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
    if isinstance(d.get("results"), list) and "query" in d:          # catholic_search (P8.8)
        return f"{len(d['results'])} Catholic sources"[:160]
    if d.get("url") and d.get("format") and d.get("name"):            # make_file (P8.9)
        return str(d["name"])[:160]
    if d.get("file_id") and "content" in d:                            # file_content (P8.9b)
        return str(d.get("title") or d["file_id"])[:160]
    if d.get("url") and "text" in d:                                   # web_read (P8.8)
        return str(d.get("title") or d["url"])[:160]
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
        self.tool_log: list[dict] = []
        self.text_parts: list[str] = []
        self.result: dict | None = None
        self.denied: list[str] = []
        self._tool_names: dict[str, str] = {}
        self._tool_t0: dict[str, float] = {}
        self.synthetic = False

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
            if msg.get("model") == "<synthetic>" or e.get("error"):
                # the CLI's own notice ("Not logged in · Please run /login"), not the model's
                # answer: never shown as answer text; the result line carries it (P8.3p)
                self.synthetic = True
                return out
            self.model = msg.get("model") or self.model
            for c in msg.get("content") or []:
                if c.get("type") == "tool_use":
                    name = (c.get("name") or "").split("__")[-1]
                    self._tool_names[c.get("id")] = name
                    self._tool_t0[c.get("id")] = time.time()
                    self.tools.append(name)
                    out.append({"event": "tool", "name": name,
                                "phase": STATUS_OF.get(name, "tool"),
                                "detail": short_input(name, c.get("input") or {})})
                elif c.get("type") == "text" and not self.text_parts and c.get("text"):
                    out.append({"event": "delta", "text": c["text"]})
                    self.text_parts.append(c["text"])
        elif t == "user":
            for c in (e.get("message") or {}).get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    tid = c.get("tool_use_id")
                    name = self._tool_names.get(tid, "")
                    t0 = self._tool_t0.pop(tid, None)
                    self.tool_log.append({"name": name, "ms": round((time.time() - t0) * 1000) if t0 else None,
                                          "error": bool(c.get("is_error"))})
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


# ---------------------------------------------------------------- the provider

class ClaudeCli(Provider):
    name = "claude_cli"
    paid = False

    def __init__(self, mcp_config: Path, cwd: Path, claude: str | None = None, procs=None,
                 lock=None):
        self.mcp_config, self.cwd, self.claude = mcp_config, cwd, claude
        self.procs = procs if procs is not None else {}
        self.lock = lock or threading.Lock()

    def available(self, cfg: dict) -> tuple[bool, str]:
        exe = self.claude or OSC.find_exe("claude", "BIBLICA_CHAT_CLAUDE")
        if not exe:
            return False, "the claude CLI is not installed"
        if self.logged_in_cached() is False:
            return False, NOT_LOGGED_IN
        return True, ""

    def logged_in_cached(self) -> bool | None:
        """The last known login state (from /api/status or a failed turn), never waiting and
        never probing while it is unknown or logged in: only a stale "not logged in" is
        re-checked in the background, so a login done since is picked up within a minute."""
        with self.lock:
            cur, busy = self._auth, self._auth_busy
            stale = cur is not None and cur[1] is False and time.time() - cur[0] > self.AUTH_TTL_S
            if stale and not busy:
                self._auth_busy = True
        if stale and not busy:
            threading.Thread(target=self._refresh_auth, daemon=True, name="claude-auth-status").start()
        return cur[1] if cur else None

    # -- login state (`claude auth status`: exit 0 logged in, 1 not), for /api/status --

    AUTH_TTL_S = 60
    _auth: tuple[float, bool | None] | None = None      # (checked at, logged in)
    _auth_busy = False

    def _probe_auth(self) -> bool | None:
        exe = self.claude or OSC.find_exe("claude", "BIBLICA_CHAT_CLAUDE")
        if not exe:
            return None
        try:
            r = subprocess.run(OSC.script_argv([exe, "auth", "status"]), env=cli_env(),
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return {0: True, 1: False}.get(r.returncode)

    def _refresh_auth(self) -> None:
        v = None
        try:
            v = self._probe_auth()
        finally:
            with self.lock:
                self._auth = (time.time(), v)
                self._auth_busy = False

    def logged_in(self, wait: bool = False) -> bool | None:
        """Whether the CLI is logged in; None when unknown (no CLI, timeout, odd exit code).
        Cached AUTH_TTL_S. The first call checks inline; later stale reads return the cached
        value and refresh in the background, so /api/status never waits a second for it."""
        with self.lock:
            cur, busy = self._auth, self._auth_busy
            stale = cur is None or time.time() - cur[0] > self.AUTH_TTL_S
            if stale and not busy:
                self._auth_busy = True
        if stale and not busy:
            if cur is None or wait:
                self._refresh_auth()
            else:
                threading.Thread(target=self._refresh_auth, daemon=True,
                                 name="claude-auth-status").start()
        with self.lock:
            return self._auth[1] if self._auth else None

    def models(self, cfg: dict) -> list[str]:
        return sorted(MODELS)

    def run(self, ctx: TurnContext, cfg: dict) -> Result:
        resume = ctx.state.get("session")
        message = ctx.message
        if not resume and ctx.pairs:            # the conversation began with another provider
            message = earlier_text(ctx.pairs) + message
        model = ctx.model if ctx.model in MODELS else "sonnet"
        from providers import web as W
        argv = build_argv(model, self.mcp_config, ctx.prompt + NAMES_NOTE, resume, self.claude, web=W.enabled(cfg))
        p = subprocess.Popen(OSC.script_argv(argv), cwd=self.cwd, env=cli_env(), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace", bufsize=1,
                             **OSC.popen_group_kwargs())
        with self.lock:
            self.procs[ctx.turn] = p
        ctx.on_cancel.append(lambda: OSC.kill_tree(p))
        if ctx.cancelled():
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
        errs = threading.Thread(target=drain, daemon=True)
        errs.start()
        try:
            p.stdin.write(message)
            p.stdin.close()
        except OSError:
            pass
        sp = StreamParser()
        error = None
        try:
            while True:
                left = ctx.left()
                if left <= 0:
                    error = "timeout"
                    break
                try:
                    ln = lines.get(timeout=min(5, left))
                except queue.Empty:
                    continue
                if ln is None:
                    break
                for ev in sp.feed(ln):
                    ctx.emit(ev)
        finally:
            if p.poll() is None:
                OSC.kill_tree(p)
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                pass
            with self.lock:
                self.procs.pop(ctx.turn, None)
        if ctx.cancelled():
            error = "stopped"
        ctx.tool_log.extend(sp.tool_log)
        r = sp.result or {}
        msg = ""
        if resume and error is None and not sp.text and (not r or r.get("is_error")):
            errs.join(1)
            if "No conversation found" in f"{r.get('result')} {r.get('errors')} {''.join(err_tail)}":
                ctx.state = {}                  # the CLI no longer has it: a new session, from the pairs
                return self.run(ctx, cfg)
        if error is None and (not r or r.get("is_error")):
            msg = r.get("result") or "".join(err_tail)[-500:] or f"the CLI exited with code {p.returncode}"
            error = "cli_error"
            if not sp.text and LOGIN_RX.search(str(msg)):
                error, msg = "auth", NOT_LOGGED_IN
                with self.lock:
                    self._auth = (time.time(), False)     # skip the CLI until it is logged in
        u = sp.usage()
        usage = {"input": u.get("input_tokens", 0), "output": u.get("output_tokens", 0),
                 "cache_read": u.get("cache_read_input_tokens", 0),
                 "cache_write": u.get("cache_creation_input_tokens", 0)}
        keep = sp.session_id and (error is None or (error == "stopped" and sp.text))
        return Result(text=sp.text, error=error, message=str(msg)[:300],
                      state={"session": sp.session_id} if keep else {},
                      usage=usage, cost_usd=r.get("total_cost_usd"), billed=False,
                      model_id=sp.model,
                      extra={"mcp": sp.mcp_status, "denied": sp.denied or None, "tools": sp.tools})

    def test(self, cfg: dict) -> dict:
        ok, why = self.available(cfg)
        return {"ok": ok, "error": why or None, "note": "subscription: tested by a chat turn"}


NOT_LOGGED_IN = "the claude CLI is not logged in"
LOGIN_RX = re.compile(r"not logged in|please run /login|invalid api key|/login", re.I)


def earlier_text(pairs: list) -> str:
    """Earlier questions and answers as plain text, for a provider that did not see them."""
    parts = ["Earlier in this conversation (another assistant answered):\n"]
    for q, a in pairs[-6:]:
        parts.append(f"\nUser: {q}\nAssistant: {a[:3000]}\n")
    parts.append("\nNew question:\n")
    return "".join(parts)
