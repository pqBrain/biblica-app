"""Provider `anthropic`: the Claude Messages API through the official `anthropic` SDK (P8.3l).

One turn is a manual tool-use loop over `client.beta.messages.stream(...)`:
- the same system prompt and the same seven read-only Biblica tools (tools.json) as the CLI;
- prompt caching: a breakpoint on the system block caches tools + system (render order
  tools -> system -> messages), and top-level automatic caching caches the growing messages of
  the tool loop;
- adaptive thinking (the default of the current Sonnet), effort from admin.json (default medium);
- server-side refusal fallback (`fallbacks: "default"`, beta server-side-fallback-2026-07-01);
- tools stream their input eagerly; each input is checked against its schema before it runs
  (a bad one gets an error tool_result), and all results of one step go back in one message;
- after the per-turn cap (10 calls) every tool answers "limit reached", so the model writes
  its answer with what it has (the same rule as the CLI's proxy).

Across turns the conversation is kept as plain question / answer text (`ctx.pairs`), not the
tool and thinking blocks: cheaper, and it works when the conversation changes provider.
The key comes from keystore.get("anthropic") at each turn (a new key needs no restart).
"""
from __future__ import annotations

import json
import time

import keystore
from providers import tools as T
from providers.base import Provider, Result, TurnContext, cost
from providers.claude_cli import STATUS_OF, result_label, short_input

DEFAULT_MODEL = "claude-sonnet-5-5"
MODELS = {"sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5", "haiku": "claude-haiku-5-5"}
EFFORTS = ("low", "medium", "high")
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 32000
MAX_STEPS = 16                        # model calls in one turn (tool steps + the answer)


def classify(e: Exception) -> tuple[str, str]:
    """(error code, short safe message) for an SDK exception."""
    try:
        import anthropic as A
    except ImportError:                                       # pragma: no cover
        return "unavailable", "the anthropic package is not installed"
    name = type(e).__name__
    if isinstance(e, (A.AuthenticationError, A.PermissionDeniedError)):
        return "auth", "the API key was refused"
    if isinstance(e, A.RateLimitError):
        return "rate_limited", "the API rate limit was reached"
    if isinstance(e, A.APITimeoutError):
        return "connection", "the API did not answer in time"
    if isinstance(e, A.APIConnectionError):
        return "connection", "the API is not reachable"
    if isinstance(e, A.BadRequestError):
        msg = str(getattr(e, "message", "") or "")
        if "credit" in msg.lower() or "billing" in msg.lower():
            return "no_credit", "the API account has no credit"
        return "bad_request", f"the API refused the request ({name})"
    if isinstance(e, A.APIStatusError):
        code = getattr(e, "status_code", 0) or 0
        if code == 529 or name == "OverloadedError":
            return "overloaded", "the API is overloaded"
        if code >= 500:
            return "server", f"the API failed ({code})"
        return "bad_request", f"the API refused the request ({code})"
    return "server", f"the API call failed ({name})"


def _attr(o, k, default=None):
    return o.get(k, default) if isinstance(o, dict) else getattr(o, k, default)


class AnthropicApi(Provider):
    name = "anthropic"
    paid = True

    def __init__(self, client_factory=None):
        self.client_factory = client_factory    # tests: a fake client; else the SDK

    def _client(self, key: str):
        if self.client_factory is not None:
            return self.client_factory(key)
        import anthropic
        return anthropic.Anthropic(api_key=key, timeout=120.0, max_retries=2)

    def available(self, cfg: dict) -> tuple[bool, str]:
        if self.client_factory is None:
            import importlib.util          # find, not import: the SDK takes seconds to import cold
            if importlib.util.find_spec("anthropic") is None:
                return False, "the anthropic package is not installed"
        if not keystore.get("anthropic"):
            return False, "no API key"
        return True, ""

    def models(self, cfg: dict) -> list[str]:
        return sorted(set(MODELS.values()))

    def model_id(self, ctx_model: str | None, cfg: dict) -> str:
        pc = (cfg.get("providers") or {}).get("anthropic") or {}
        if pc.get("model"):
            return pc["model"]
        return MODELS.get(ctx_model or "", DEFAULT_MODEL)

    def _request(self, cfg: dict, model: str, system: str, messages: list, with_tools=True) -> dict:
        pc = (cfg.get("providers") or {}).get("anthropic") or {}
        effort = pc.get("effort") if pc.get("effort") in EFFORTS else "medium"
        req = {"model": model, "max_tokens": MAX_TOKENS,
               "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
               "messages": messages, "cache_control": {"type": "ephemeral"},
               "thinking": {"type": "adaptive"}, "output_config": {"effort": effort}}
        if with_tools:
            from providers import web as W
            web = W.enabled(cfg)
            req["tools"] = [{"name": t["name"], "description": t["description"],
                             "input_schema": t["input_schema"], "eager_input_streaming": True}
                            for t in T.tools(web)]
            if web and model in WEB_SEARCH_MODELS:
                # P8.8: Anthropic's own search, held to the Catholic sites by allowed_domains
                req["tools"].append({"type": "web_search_20260209", "name": "web_search",
                                     "max_uses": WEB_SEARCH_USES, "allowed_domains": W.domains(cfg)[:64]})
        if pc.get("fallbacks", True) and model in ("claude-sonnet-5-5", "claude-opus-5-5"):
            req["betas"] = [FALLBACK_BETA]
            req["fallbacks"] = "default"
        return req

    def run(self, ctx: TurnContext, cfg: dict) -> Result:
        key = keystore.get("anthropic")
        if not key:
            return Result(error="no_key", message="no API key")
        model = self.model_id(ctx.model, cfg)
        client = self._client(key)
        messages: list = []
        for q, a in ctx.pairs[-10:]:
            messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a or "…"}]
        messages.append({"role": "user", "content": ctx.message})
        usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
        text: list[str] = []
        model_used = model
        calls = 0
        cap = int(cfg.get("tool_cap") or 10)
        json_retries = 0
        web_searches = 0
        steps = 0
        err: tuple[str | None, str] = (None, "")
        nb = [False]                    # a new text block follows tool results: separate it
        while steps < MAX_STEPS:
            steps += 1
            if ctx.cancelled():
                err = ("stopped", "stopped")
                break
            if ctx.left() <= 0:
                err = ("timeout", "")
                break
            req = self._request(cfg, model, ctx.prompt, messages)
            try:
                with client.beta.messages.stream(**req) as stream:
                    ctx.on_cancel.append(stream.close)
                    for ev in stream:
                        if ctx.cancelled() or ctx.left() <= 0:
                            break
                        et = _attr(ev, "type")
                        if et == "content_block_delta":
                            d = _attr(ev, "delta")
                            if _attr(d, "type") == "text_delta" and _attr(d, "text"):
                                if text and not text[-1].endswith("\n\n") and nb[0]:
                                    text.append("\n\n")
                                    ctx.emit({"event": "delta", "text": "\n\n"})
                                nb[0] = False
                                text.append(_attr(d, "text"))
                                ctx.emit({"event": "delta", "text": _attr(d, "text")})
                        elif et == "content_block_start":
                            cb = _attr(ev, "content_block")
                            if _attr(cb, "type") == "tool_use":
                                ctx.emit({"event": "status", "phase": "tool", "tool": _attr(cb, "name")})
                            elif _attr(cb, "type") == "server_tool_use":
                                ctx.emit({"event": "tool", "name": "web_search", "phase": "web", "detail": ""})
                            elif _attr(cb, "type") == "web_search_tool_result":
                                res = _attr(cb, "content")
                                ctx.emit({"event": "tool_done", "name": "web_search",
                                          "detail": f"{len(res)} results" if isinstance(res, list) else "no result",
                                          **({} if isinstance(res, list) else {"error": True})})
                            elif _attr(cb, "type") == "thinking":
                                ctx.emit({"event": "status", "phase": "thinking"})
                    if ctx.cancelled():
                        err = ("stopped", "stopped")
                        break
                    if ctx.left() <= 0:
                        err = ("timeout", "")
                        break
                    final = stream.get_final_message()
                json_retries = 0
            except ValueError:
                # tool input JSON the SDK could not parse: re-issue this step (bounded)
                json_retries += 1
                if json_retries > 2:
                    err = ("server", "the model sent a tool input that could not be read")
                    break
                continue
            except Exception as e:  # noqa: BLE001  SDK errors are classified, never shown raw
                if ctx.cancelled():
                    err = ("stopped", "stopped")
                else:
                    err = classify(e)
                break
            u = _attr(final, "usage")
            usage["input"] += _attr(u, "input_tokens", 0) or 0
            usage["output"] += _attr(u, "output_tokens", 0) or 0
            usage["cache_read"] += _attr(u, "cache_read_input_tokens", 0) or 0
            usage["cache_write"] += _attr(u, "cache_creation_input_tokens", 0) or 0
            web_searches += _attr(_attr(u, "server_tool_use"), "web_search_requests", 0) or 0
            model_used = _attr(final, "model") or model_used
            stop = _attr(final, "stop_reason")
            content = list(_attr(final, "content") or [])
            if stop == "refusal":
                err = ("refusal", "the model declined to answer this question")
                break
            if stop == "pause_turn":
                messages.append({"role": "assistant", "content": content})
                continue
            uses = [b for b in content if _attr(b, "type") == "tool_use"]
            if not uses:
                if stop == "max_tokens":
                    err = ("max_tokens", "the answer was cut at the length limit")
                break
            if stop == "max_tokens":
                err = ("max_tokens", "a tool call was cut at the length limit")
                break
            results = []
            for b in uses:
                name, inp, bid = _attr(b, "name"), _attr(b, "input"), _attr(b, "id")
                ctx.emit({"event": "tool", "name": name, "phase": STATUS_OF.get(name, "tool"),
                          "detail": short_input(name, inp if isinstance(inp, dict) else {})})
                calls += 1
                if calls > cap:
                    out = {"error": LIMIT_MSG.format(n=cap)}
                    is_err = False
                else:
                    bad = T.validate(name, inp)
                    out = {"error": bad} if bad else ctx.call_tool(name, inp)
                    is_err = bool(bad)
                done = {"event": "tool_done", "name": name, "detail": result_label(name, out)}
                if is_err or (isinstance(out, dict) and out.get("error")):
                    done["error"] = True
                ctx.emit(done)
                results.append({"type": "tool_result", "tool_use_id": bid, "is_error": is_err,
                                "content": json.dumps(out, ensure_ascii=False)})
            ctx.emit({"event": "status", "phase": "thinking"})
            nb[0] = True
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user", "content": results})
        c = cost(model_used, usage)
        if c is not None and web_searches:
            c = round(c + web_searches * WEB_SEARCH_USD, 6)
        return Result(text="".join(text), error=err[0], message=err[1], usage=usage, cost_usd=c,
                      billed=True, model_id=model_used, extra={"steps": steps, "calls": calls,
                                                               **({"web_searches": web_searches} if web_searches else {})})

    def test(self, cfg: dict) -> dict:
        key = keystore.get("anthropic")
        if not key:
            return {"ok": False, "error": "no API key"}
        model = self.model_id(None, cfg)
        t0 = time.time()
        try:
            client = self._client(key)
            req = self._request({**cfg, "providers": {**(cfg.get("providers") or {}), "anthropic": {
                **((cfg.get("providers") or {}).get("anthropic") or {}), "effort": "low"}}},
                model, "Answer in one short sentence.",
                [{"role": "user", "content": "Say: the Biblica test works."}], with_tools=False)
            req["max_tokens"] = 1024
            req.pop("cache_control", None)
            req["system"] = "Answer in one short sentence."
            with client.beta.messages.stream(**req) as stream:
                first = None
                for ev in stream:
                    if first is None and _attr(ev, "type") == "content_block_delta":
                        first = time.time() - t0
                final = stream.get_final_message()
        except Exception as e:  # noqa: BLE001
            code, msg = classify(e)
            return {"ok": False, "error": msg, "code": code, "latency_s": round(time.time() - t0, 2)}
        u = _attr(final, "usage")
        usage = {"input": _attr(u, "input_tokens", 0) or 0, "output": _attr(u, "output_tokens", 0) or 0,
                 "cache_read": _attr(u, "cache_read_input_tokens", 0) or 0,
                 "cache_write": _attr(u, "cache_creation_input_tokens", 0) or 0}
        reply = "".join(_attr(b, "text", "") or "" for b in (_attr(final, "content") or [])
                        if _attr(b, "type") == "text")
        return {"ok": True, "model": _attr(final, "model") or model, "latency_s": round(time.time() - t0, 2),
                "first_token_s": round(first, 2) if first else None, "usage": usage,
                "cost_usd": cost(_attr(final, "model") or model, usage), "reply": reply[:200]}


WEB_SEARCH_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-sonnet-5", "claude-opus-5",
                     "claude-fable-5-2", "claude-opus-4-8", "claude-sonnet-4-6")
WEB_SEARCH_USES = 2
WEB_SEARCH_USD = 0.01                # per search (USD 10 per 1,000)

LIMIT_MSG = ("tool limit reached ({n} calls in this answer): do not call more tools; answer now "
             "with the passages you have already read, citing them, and say briefly what you "
             "could not check")
