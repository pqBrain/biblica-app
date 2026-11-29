"""The provider interface (P8.3l).

A provider answers one turn. It gets a TurnContext and sends UI events through ctx.emit:

    {"event": "status", "phase": "thinking" | "tool" | ..., ...}
    {"event": "tool", "name", "phase", "detail"}         a tool call starts
    {"event": "tool_done", "name", "detail", "error"?}  its result (label for the progress line)
    {"event": "delta", "text"}                           answer text
    {"event": "usage", ...}                              (optional) tokens so far

It returns a Result; chat.py turns it into the final `done` or `error` event, the log line and
the history row. Tool calls go through ctx.call_tool(name, arguments), which applies the
per-turn cap and records name and timing, so every provider gets the same limit.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

PRICING = Path(__file__).resolve().parent / "pricing.json"

# Errors after which the next provider of the order may try, if no text was sent yet.
FALLBACK_ERRORS = {"unavailable", "auth", "rate_limited", "connection", "server", "bad_request",
                   "cli_error", "cap", "no_key", "overloaded", "no_credit"}


@dataclass
class Result:
    text: str = ""
    error: str | None = None          # None | timeout | stopped | refusal | <FALLBACK_ERRORS>
    message: str = ""                 # short, safe for the UI (never a key)
    state: dict = field(default_factory=dict)   # provider memory of the conversation
    usage: dict = field(default_factory=dict)   # input, output, cache_read, cache_write
    cost_usd: float | None = None
    billed: bool = False              # real money (API), not a subscription
    model_id: str | None = None
    extra: dict = field(default_factory=dict)   # provider-specific log fields


@dataclass
class TurnContext:
    turn: str
    message: str
    model: str                        # UI alias: sonnet | opus | haiku
    emit: object                      # callable(dict)
    call_tool: object                 # callable(name, arguments) -> dict
    cancelled: object                 # callable() -> bool
    deadline: float                   # time.time() limit
    prompt: str                       # the system prompt
    state: dict = field(default_factory=dict)    # this provider's memory of the conversation
    pairs: list = field(default_factory=list)    # earlier [question, answer] of the conversation
    on_cancel: list = field(default_factory=list)  # callables a Stop runs (close a stream)
    first_text: list = field(default_factory=list)  # time of the first delta (set by chat.py)
    tool_log: list = field(default_factory=list)   # [{name, ms, error}] (set by call_tool)

    def left(self) -> float:
        return self.deadline - time.time()


class Provider:
    name = "base"
    paid = False

    def available(self, cfg: dict) -> tuple[bool, str]:
        return False, "not implemented"

    def models(self, cfg: dict) -> list[str]:
        return []

    def run(self, ctx: TurnContext, cfg: dict) -> Result:
        raise NotImplementedError

    def test(self, cfg: dict) -> dict:
        """One short question without tools: {ok, latency_s, cost_usd, model, error?}."""
        return {"ok": False, "error": "not implemented"}


def prices() -> dict:
    return json.loads(PRICING.read_text(encoding="utf-8"))


def cost(model_id: str | None, usage: dict) -> float | None:
    """USD for a usage dict (input, output, cache_read, cache_write tokens)."""
    table = prices()["models"]
    p = table.get(model_id or "")
    if p is None:
        for k, v in table.items():               # a dated or prefixed id of a listed model
            if model_id and model_id.startswith(k):
                p = v
                break
    if p is None:
        return None
    m = 1e6
    return round(usage.get("input", 0) * p["input"] / m + usage.get("output", 0) * p["output"] / m
                 + usage.get("cache_read", 0) * p["cache_read"] / m
                 + usage.get("cache_write", 0) * p["cache_write"] / m, 6)
