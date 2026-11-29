"""What the HTTP providers (openai, gemini, openai_compat) share in a turn (P8.3p).

- `ToolRunner`: one tool call of the model -> the UI events (tool, tool_done), the per-turn cap
  (after `cap` calls every tool answers LIMIT_MSG so the model writes its answer), schema check,
  ctx.call_tool; the same rules as the Anthropic provider.
- `TextOut`: answer text to the UI, with a paragraph break when new text follows tool results.
- `history()`: earlier [question, answer] pairs of the conversation, trimmed like anthropic_api.
- `model_ok()`: a model id the admin may type (the short list is a suggestion, not a whitelist).
"""
from __future__ import annotations

import json
import re

from providers import tools as T
from providers.claude_cli import STATUS_OF, result_label, short_input

LIMIT_MSG = ("tool limit reached ({n} calls in this answer): do not call more tools; answer now "
             "with the passages you have already read, citing them, and say briefly what you "
             "could not check")
MODEL_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,99}")
MAX_STEPS = 16                       # model calls in one turn (tool steps + the answer)
MAX_OUTPUT = 32000


def model_ok(m: str) -> bool:
    return bool(MODEL_RX.fullmatch(m or ""))


def history(ctx, n: int = 10) -> list[tuple[str, str]]:
    return [(q, a or "…") for q, a in ctx.pairs[-n:]]


class ToolRunner:
    def __init__(self, ctx, cfg: dict):
        self.ctx = ctx
        self.cap = int(cfg.get("tool_cap") or 10)
        self.calls = 0

    def __call__(self, name: str, raw_args) -> tuple[dict, bool]:
        """Run one call; returns (result object for the model, is_error)."""
        ctx = self.ctx
        args = raw_args
        bad = None
        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args or "{}")
            except ValueError:
                args, bad = {}, "the arguments were not valid JSON"
        if args is None:
            args = {}
        ctx.emit({"event": "tool", "name": name, "phase": STATUS_OF.get(name, "tool"),
                  "detail": short_input(name, args if isinstance(args, dict) else {})})
        self.calls += 1
        if self.calls > self.cap:
            out, is_err = {"error": LIMIT_MSG.format(n=self.cap)}, False
        else:
            bad = bad or T.validate(name, args)
            out = {"error": bad} if bad else ctx.call_tool(name, args)
            is_err = bool(bad)
        done = {"event": "tool_done", "name": name, "detail": result_label(name, out)}
        if is_err or (isinstance(out, dict) and out.get("error")):
            done["error"] = True
        ctx.emit(done)
        return out, is_err


class TextOut:
    def __init__(self, ctx):
        self.ctx = ctx
        self.parts: list[str] = []
        self.after_tools = False

    def add(self, s: str) -> None:
        if not s:
            return
        if self.after_tools and self.parts and not self.parts[-1].endswith("\n\n"):
            self.parts.append("\n\n")
            self.ctx.emit({"event": "delta", "text": "\n\n"})
        self.after_tools = False
        self.parts.append(s)
        self.ctx.emit({"event": "delta", "text": s})

    def tools_done(self) -> None:
        self.after_tools = True
        self.ctx.emit({"event": "status", "phase": "thinking"})

    @property
    def text(self) -> str:
        return "".join(self.parts)
