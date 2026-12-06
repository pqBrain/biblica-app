"""Providers `openai` (the Responses API) and `openai_compat` (Chat Completions at any
OpenAI-compatible base URL: OpenRouter, LM Studio, Ollama, vLLM) (P8.3p, decision 0077).

openai: POST https://api.openai.com/v1/responses, streamed (SSE), `store: false`. The current
GPT-6 models call functions only through the Responses API (Chat Completions does not support
function calling with them, developers.openai.com function-calling guide, read 2026-11-29). One
turn is a manual tool loop: every output item of a step (reasoning items with their encrypted
content, function calls) goes back in `input` unchanged and in order, followed by one
`function_call_output` per call. Reasoning effort from admin.json (low | medium | high).

openai_compat: POST <base_url>/chat/completions, streamed, `tools` in the Chat Completions
form, tool calls assembled from `delta.tool_calls` fragments by index. The key is optional
(a local LM Studio needs none). Cost is not tracked (prices differ per router).

Both: the same system prompt, the same seven read-only Biblica tools and the same tool cap as
the other providers (providers/loop.py). The key comes from keystore at each turn.
"""
from __future__ import annotations

import json
import os
import time
import uuid

import keystore
from providers import tools as T
from providers import web as W
from providers.base import Provider, Result, TurnContext, cost
from providers.http import HttpError, NetError, Transport, classify
from providers.loop import MAX_OUTPUT, MAX_STEPS, TextOut, ToolRunner, history, model_ok

OPENAI_URL = "https://api.openai.com/v1"


def openai_url() -> str:
    """The API root; BIBLICA_OPENAI_BASE_URL points it at a fake vendor in the e2e tests."""
    return os.environ.get("BIBLICA_OPENAI_BASE_URL") or OPENAI_URL

DEFAULT_MODEL = "gpt-6.2-sol"
# The short list shown in Settings (developers.openai.com/api/docs/models, read 2026-11-29);
# another id may be typed.
MODELS = ("gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-6.2-astra")
EFFORTS = ("low", "medium", "high")
TEST_PROMPT = "Say: the Biblica test works."


def _pc(cfg: dict, name: str) -> dict:
    return ((cfg.get("providers") or {}).get(name)) or {}


def _usage_of(u: dict | None) -> dict:
    """Responses usage -> {input (uncached), output, cache_read, cache_write}."""
    u = u or {}
    inp = int(u.get("input_tokens") or u.get("prompt_tokens") or 0)
    cached = int(((u.get("input_tokens_details") or u.get("prompt_tokens_details") or {})
                  .get("cached_tokens")) or 0)
    out = int(u.get("output_tokens") or u.get("completion_tokens") or 0)
    return {"input": max(0, inp - cached), "output": out, "cache_read": cached, "cache_write": 0}


def _add(total: dict, u: dict) -> None:
    for k, v in u.items():
        total[k] = total.get(k, 0) + v


class OpenAiApi(Provider):
    name = "openai"
    label = "OpenAI"
    paid = True

    def __init__(self, transport=None):
        self.transport = transport or Transport()

    def available(self, cfg: dict) -> tuple[bool, str]:
        return (True, "") if keystore.get("openai") else (False, "no API key")

    def models(self, cfg: dict) -> list[str]:
        return list(MODELS)

    def model_id(self, ctx_model: str | None, cfg: dict) -> str:
        m = _pc(cfg, "openai").get("model")
        return m if m and model_ok(m) else DEFAULT_MODEL

    def _headers(self, key: str) -> dict:
        return {"Authorization": f"Bearer {key}"}

    def _tools(self, web: bool = True) -> list[dict]:
        return [{"type": "function", "name": t["name"], "description": t["description"],
                 "parameters": t["input_schema"], "strict": False} for t in T.tools(web)]

    def run(self, ctx: TurnContext, cfg: dict) -> Result:
        key = keystore.get("openai")
        if not key:
            return Result(error="no_key", message="no API key")
        model = self.model_id(ctx.model, cfg)
        effort = _pc(cfg, "openai").get("effort")
        effort = effort if effort in EFFORTS else "medium"
        items: list = []
        for q, a in history(ctx):
            items += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        items.append({"role": "user", "content": ctx.message})
        out, runner = TextOut(ctx), ToolRunner(ctx, cfg)
        usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
        model_used, steps = model, 0
        err: tuple[str | None, str] = (None, "")
        while steps < MAX_STEPS:
            steps += 1
            if ctx.cancelled():
                err = ("stopped", "stopped")
                break
            if ctx.left() <= 0:
                err = ("timeout", "")
                break
            body = {"model": model, "instructions": ctx.prompt, "input": items, "tools": self._tools(W.enabled(cfg)),
                    "stream": True, "store": False, "max_output_tokens": MAX_OUTPUT,
                    "reasoning": {"effort": effort}, "include": ["reasoning.encrypted_content"]}
            final = None
            try:
                stream = self.transport.sse(f"{openai_url()}/responses", self._headers(key), body,
                                            timeout=max(10.0, min(120.0, ctx.left())))
                ctx.on_cancel.append(stream.close)
                for ev in stream:
                    if ctx.cancelled() or ctx.left() <= 0:
                        break
                    et = ev.get("type") or ev.get("_event")
                    if et == "response.output_text.delta":
                        out.add(ev.get("delta") or "")
                    elif et == "response.output_item.added":
                        it = ev.get("item") or {}
                        if it.get("type") == "function_call":
                            ctx.emit({"event": "status", "phase": "tool", "tool": it.get("name")})
                        elif it.get("type") == "reasoning":
                            ctx.emit({"event": "status", "phase": "thinking"})
                    elif et in ("response.completed", "response.incomplete", "response.failed"):
                        final = ev.get("response") or {}
                    elif et == "error":
                        e = ev.get("error") if isinstance(ev.get("error"), dict) else ev
                        raise HttpError(500 if "server" in str(e.get("type", "")) else 400,
                                        str(e.get("code") or e.get("type") or ""), str(e.get("message") or ""))
                stream.close()
            except (HttpError, NetError) as e:
                err = ("stopped", "stopped") if ctx.cancelled() else classify(e, self.label)
                break
            if ctx.cancelled():
                err = ("stopped", "stopped")
                break
            if ctx.left() <= 0:
                err = ("timeout", "")
                break
            if final is None:
                err = ("server", f"{self.label} ended the answer without finishing it")
                break
            _add(usage, _usage_of(final.get("usage")))
            model_used = final.get("model") or model_used
            status = final.get("status")
            if status == "failed":
                e = final.get("error") or {}
                err = classify(HttpError(500, str(e.get("code") or ""), str(e.get("message") or "")), self.label)
                break
            output = list(final.get("output") or [])
            calls = [i for i in output if i.get("type") == "function_call"]
            if status == "incomplete":
                why = (final.get("incomplete_details") or {}).get("reason") or ""
                if why == "content_filter":
                    err = ("refusal", "the model declined to answer this question")
                else:
                    err = ("max_tokens", "the answer was cut at the length limit")
                break
            if any(i.get("type") == "refusal" or any(c.get("type") == "refusal" for c in i.get("content") or [])
                   for i in output if isinstance(i, dict)) and not out.text:
                err = ("refusal", "the model declined to answer this question")
                break
            if not calls:
                break
            items += output
            for c in calls:
                res, _ = runner(c.get("name") or "", c.get("arguments") or "{}")
                items.append({"type": "function_call_output", "call_id": c.get("call_id"),
                              "output": json.dumps(res, ensure_ascii=False)})
            out.tools_done()
        return Result(text=out.text, error=err[0], message=err[1], usage=usage,
                      cost_usd=cost(model_used, usage), billed=True, model_id=model_used,
                      extra={"steps": steps, "calls": runner.calls})

    def test(self, cfg: dict) -> dict:
        key = keystore.get("openai")
        if not key:
            return {"ok": False, "error": "no API key", "code": "no_key"}
        model = self.model_id(None, cfg)
        t0 = time.time()
        try:
            j = self.transport.json("POST", f"{openai_url()}/responses", self._headers(key),
                                    {"model": model, "input": TEST_PROMPT, "store": False,
                                     "instructions": "Answer in one short sentence.",
                                     "max_output_tokens": 1024, "reasoning": {"effort": "low"}})
        except (HttpError, NetError) as e:
            code, msg = classify(e, self.label)
            return {"ok": False, "error": msg, "code": code, "latency_s": round(time.time() - t0, 2)}
        usage = _usage_of(j.get("usage"))
        reply = "".join(c.get("text") or "" for i in j.get("output") or [] if i.get("type") == "message"
                        for c in i.get("content") or [] if c.get("type") == "output_text")
        m = j.get("model") or model
        return {"ok": True, "model": m, "latency_s": round(time.time() - t0, 2), "usage": usage,
                "cost_usd": cost(m, usage), "reply": reply[:200]}


class OpenAiCompat(Provider):
    """Chat Completions at a configured base URL (admin.json providers.openai_compat.base_url)."""

    name = "openai_compat"
    label = "OpenAI-compatible"
    paid = True                     # may bill (OpenRouter); its cost is not known here

    def __init__(self, transport=None):
        self.transport = transport or Transport()

    @staticmethod
    def base(cfg: dict) -> str:
        return str(_pc(cfg, "openai_compat").get("base_url") or "").rstrip("/")

    def available(self, cfg: dict) -> tuple[bool, str]:
        if not self.base(cfg):
            return False, "no base URL"
        if not _pc(cfg, "openai_compat").get("model"):
            return False, "no model"
        return True, ""

    def models(self, cfg: dict) -> list[str]:
        m = _pc(cfg, "openai_compat").get("model")
        return [m] if m else []

    def model_id(self, ctx_model: str | None, cfg: dict) -> str:
        return str(_pc(cfg, "openai_compat").get("model") or "")

    def _headers(self) -> dict:
        key = keystore.get("openai_compat")
        return {"Authorization": f"Bearer {key}"} if key else {}

    def _tools(self, web: bool = True) -> list[dict]:
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                  "parameters": t["input_schema"]}} for t in T.tools(web)]

    def run(self, ctx: TurnContext, cfg: dict) -> Result:
        base, model = self.base(cfg), self.model_id(ctx.model, cfg)
        if not base or not model:
            return Result(error="unavailable", message="no base URL or model")
        msgs: list = [{"role": "system", "content": ctx.prompt}]
        for q, a in history(ctx):
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        msgs.append({"role": "user", "content": ctx.message})
        out, runner = TextOut(ctx), ToolRunner(ctx, cfg)
        usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
        model_used, steps = model, 0
        err: tuple[str | None, str] = (None, "")
        while steps < MAX_STEPS:
            steps += 1
            if ctx.cancelled():
                err = ("stopped", "stopped")
                break
            if ctx.left() <= 0:
                err = ("timeout", "")
                break
            body = {"model": model, "messages": msgs, "tools": self._tools(W.enabled(cfg)), "stream": True,
                    "stream_options": {"include_usage": True}}
            calls: dict[int, dict] = {}
            step_text: list[str] = []
            finish = None
            try:
                stream = self.transport.sse(f"{base}/chat/completions", self._headers(), body,
                                            timeout=max(10.0, min(180.0, ctx.left())))
                ctx.on_cancel.append(stream.close)
                for ev in stream:
                    if ctx.cancelled() or ctx.left() <= 0:
                        break
                    if ev.get("error"):
                        e = ev["error"] if isinstance(ev["error"], dict) else {"message": str(ev["error"])}
                        raise HttpError(int(e.get("code") or 500) if str(e.get("code") or "").isdigit() else 500,
                                        str(e.get("type") or ""), str(e.get("message") or ""))
                    if ev.get("usage"):
                        _add(usage, _usage_of(ev["usage"]))
                    model_used = ev.get("model") or model_used
                    for ch in ev.get("choices") or []:
                        d = ch.get("delta") or {}
                        if d.get("content"):
                            step_text.append(d["content"])
                            out.add(d["content"])
                        for tc in d.get("tool_calls") or []:
                            i = int(tc.get("index") or 0)
                            c = calls.setdefault(i, {"id": None, "name": "", "arguments": ""})
                            if tc.get("id"):
                                c["id"] = tc["id"]
                            f = tc.get("function") or {}
                            if f.get("name") and not c["name"]:
                                c["name"] = f["name"]
                                ctx.emit({"event": "status", "phase": "tool", "tool": f["name"]})
                            if f.get("arguments"):
                                c["arguments"] += f["arguments"]
                        if ch.get("finish_reason"):
                            finish = ch["finish_reason"]
                stream.close()
            except (HttpError, NetError) as e:
                err = ("stopped", "stopped") if ctx.cancelled() else classify(e, self.label)
                break
            if ctx.cancelled():
                err = ("stopped", "stopped")
                break
            if ctx.left() <= 0:
                err = ("timeout", "")
                break
            if finish == "length":
                err = ("max_tokens", "the answer was cut at the length limit")
                break
            if finish == "content_filter":
                err = ("refusal", "the model declined to answer this question")
                break
            if not calls:
                break
            ordered = [calls[i] for i in sorted(calls)]
            for c in ordered:
                c["id"] = c["id"] or f"call_{uuid.uuid4().hex[:12]}"
            msgs.append({"role": "assistant", "content": "".join(step_text) or None,
                         "tool_calls": [{"id": c["id"], "type": "function",
                                         "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                                        for c in ordered]})
            for c in ordered:
                res, _ = runner(c["name"], c["arguments"] or "{}")
                msgs.append({"role": "tool", "tool_call_id": c["id"],
                             "content": json.dumps(res, ensure_ascii=False)})
            out.tools_done()
        return Result(text=out.text, error=err[0], message=err[1], usage=usage, cost_usd=None,
                      billed=False, model_id=model_used, extra={"steps": steps, "calls": runner.calls})

    def test(self, cfg: dict) -> dict:
        base, model = self.base(cfg), self.model_id(None, cfg)
        if not base or not model:
            return {"ok": False, "error": "no base URL or model", "code": "unavailable"}
        t0 = time.time()
        try:
            j = self.transport.json("POST", f"{base}/chat/completions", self._headers(),
                                    {"model": model, "max_tokens": 256, "messages": [
                                        {"role": "system", "content": "Answer in one short sentence."},
                                        {"role": "user", "content": TEST_PROMPT}]}, timeout=60)
        except (HttpError, NetError) as e:
            code, msg = classify(e, self.label)
            return {"ok": False, "error": msg, "code": code, "latency_s": round(time.time() - t0, 2)}
        ch = (j.get("choices") or [{}])[0]
        reply = str(((ch.get("message") or {}).get("content")) or "")
        return {"ok": True, "model": j.get("model") or model, "latency_s": round(time.time() - t0, 2),
                "usage": _usage_of(j.get("usage")), "cost_usd": None, "reply": reply[:200]}
