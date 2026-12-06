"""Provider `gemini`: Google's Gemini API over plain HTTPS (P8.3p, decision 0077).

POST https://generativelanguage.googleapis.com/v1beta/models/<model>:streamGenerateContent?alt=sse
with the key in the `x-goog-api-key` header (never in the URL). This is the generateContent API:
Google now documents the Interactions API first, but says generateContent "is still supported
for existing integrations" (aistudio.google.com/llms.txt, read 2026-11-29); its function-calling
rules are well documented, the Interactions stream does not return the steps to echo in stateless
mode, and storing conversations on Google's side (previous_interaction_id) is what we avoid.
Revisit when generateContent gets a shutdown date.

One turn is a manual tool loop:
- tools as `functionDeclarations`, schemas converted to the OpenAPI subset Gemini accepts
  (no `default`/`title`; `anyOf [X, null]` becomes X with `nullable: true`);
- every streamed part of the model's step goes back unchanged and unmerged in a `model` turn
  (Gemini 3+ requires the thought signatures to be returned "inside its original Part");
- tool results go back as `functionResponse` parts (name, id, response object) in a `user` turn;
- thinking level from admin.json effort (low | medium | high); retried once without it when the
  model refuses the field.
"""
from __future__ import annotations

import os
import time

import keystore
from providers import tools as T
from providers import web as W
from providers.base import Provider, Result, TurnContext, cost
from providers.http import HttpError, NetError, Transport, classify
from providers.loop import MAX_OUTPUT, MAX_STEPS, TextOut, ToolRunner, history, model_ok

BASE = "https://generativelanguage.googleapis.com/v1beta"


def base() -> str:
    """The API root; BIBLICA_GEMINI_BASE_URL points it at a fake vendor in the e2e tests."""
    return os.environ.get("BIBLICA_GEMINI_BASE_URL") or BASE

DEFAULT_MODEL = "gemini-3.8-flash"
# The short list shown in Settings (aistudio.google.com/docs/models, read 2026-11-29): Flash is
# stable and has a free tier; Carbon is the strongest; another id may be typed.
MODELS = ("gemini-3.8-flash", "gemini-4-carbon", "gemini-4-hydrogen", "gemini-3.5-flash-lite")
EFFORTS = ("low", "medium", "high")
REFUSALS = {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY"}
DROP = {"default", "title", "additionalProperties", "$schema", "examples"}


def to_gemini_schema(s):
    """JSON Schema (pydantic style) -> the OpenAPI subset of functionDeclarations.parameters."""
    if isinstance(s, list):
        return [to_gemini_schema(x) for x in s]
    if not isinstance(s, dict):
        return s
    if "anyOf" in s:
        opts = [o for o in s["anyOf"] if not (isinstance(o, dict) and o.get("type") == "null")]
        nullable = len(opts) < len(s["anyOf"])
        rest = {k: v for k, v in s.items() if k != "anyOf"}
        if len(opts) == 1:
            out = to_gemini_schema({**rest, **opts[0]})
        else:
            out = to_gemini_schema(rest)
            out["anyOf"] = [to_gemini_schema(o) for o in opts]
        if nullable:
            out["nullable"] = True
        return out
    out = {}
    for k, v in s.items():
        if k in DROP:
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {name: to_gemini_schema(p) for name, p in v.items()}
        elif k == "type" and isinstance(v, list):
            types = [t for t in v if t != "null"]
            out["type"] = types[0] if types else "string"
            if "null" in v:
                out["nullable"] = True
        else:
            out[k] = to_gemini_schema(v)
    return out


def _usage_of(m: dict | None) -> dict:
    m = m or {}
    prompt = int(m.get("promptTokenCount") or 0)
    cached = int(m.get("cachedContentTokenCount") or 0)
    out = int(m.get("candidatesTokenCount") or 0) + int(m.get("thoughtsTokenCount") or 0)
    return {"input": max(0, prompt - cached), "output": out, "cache_read": cached, "cache_write": 0}


def _pc(cfg: dict) -> dict:
    return ((cfg.get("providers") or {}).get("gemini")) or {}


class GeminiApi(Provider):
    name = "gemini"
    label = "Gemini"
    paid = True

    def __init__(self, transport=None):
        self.transport = transport or Transport()

    def available(self, cfg: dict) -> tuple[bool, str]:
        return (True, "") if keystore.get("gemini") else (False, "no API key")

    def models(self, cfg: dict) -> list[str]:
        return list(MODELS)

    def model_id(self, ctx_model: str | None, cfg: dict) -> str:
        m = _pc(cfg).get("model")
        return m if m and model_ok(m) else DEFAULT_MODEL

    @staticmethod
    def _headers(key: str) -> dict:
        return {"x-goog-api-key": key}

    @staticmethod
    def _tools(web: bool = True) -> list[dict]:
        return [{"functionDeclarations": [{"name": t["name"], "description": t["description"],
                                           "parameters": to_gemini_schema(t["input_schema"])}
                                          for t in T.tools(web)]}]

    def _body(self, ctx_prompt: str, contents: list, effort: str | None, tools: bool = True,
              max_out: int = MAX_OUTPUT, web: bool = True) -> dict:
        gen: dict = {"maxOutputTokens": max_out}
        if effort:
            gen["thinkingConfig"] = {"thinkingLevel": effort}
        body = {"systemInstruction": {"parts": [{"text": ctx_prompt}]}, "contents": contents,
                "generationConfig": gen}
        if tools:
            body["tools"] = self._tools(web)
        return body

    def run(self, ctx: TurnContext, cfg: dict) -> Result:
        key = keystore.get("gemini")
        if not key:
            return Result(error="no_key", message="no API key")
        model = self.model_id(ctx.model, cfg)
        effort = _pc(cfg).get("effort")
        effort = effort if effort in EFFORTS else "medium"
        contents: list = []
        for q, a in history(ctx):
            contents += [{"role": "user", "parts": [{"text": q}]}, {"role": "model", "parts": [{"text": a}]}]
        contents.append({"role": "user", "parts": [{"text": ctx.message}]})
        out, runner = TextOut(ctx), ToolRunner(ctx, cfg)
        usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
        model_used, steps, retried = model, 0, False
        err: tuple[str | None, str] = (None, "")
        url = f"{base()}/models/{model}:streamGenerateContent?alt=sse"
        while steps < MAX_STEPS:
            steps += 1
            if ctx.cancelled():
                err = ("stopped", "stopped")
                break
            if ctx.left() <= 0:
                err = ("timeout", "")
                break
            parts: list = []
            finish, last_usage, blocked = None, None, None
            try:
                stream = self.transport.sse(url, self._headers(key), self._body(ctx.prompt, contents, effort, web=W.enabled(cfg)),
                                            timeout=max(10.0, min(120.0, ctx.left())))
                ctx.on_cancel.append(stream.close)
                for ev in stream:
                    if ctx.cancelled() or ctx.left() <= 0:
                        break
                    if ev.get("error"):
                        e = ev["error"] if isinstance(ev["error"], dict) else {}
                        raise HttpError(int(e.get("code") or 500) if str(e.get("code") or "").isdigit() else 500,
                                        str(e.get("status") or ""), str(e.get("message") or ""))
                    if ev.get("usageMetadata"):
                        last_usage = ev["usageMetadata"]
                    model_used = ev.get("modelVersion") or model_used
                    pf = ev.get("promptFeedback") or {}
                    if pf.get("blockReason"):
                        blocked = pf["blockReason"]
                    for cand in (ev.get("candidates") or [])[:1]:
                        for p in ((cand.get("content") or {}).get("parts") or []):
                            if not isinstance(p, dict):
                                continue
                            parts.append(p)
                            if p.get("functionCall"):
                                ctx.emit({"event": "status", "phase": "tool",
                                          "tool": p["functionCall"].get("name")})
                            elif p.get("text") and not p.get("thought"):
                                out.add(p["text"])
                        if cand.get("finishReason"):
                            finish = cand["finishReason"]
                stream.close()
            except (HttpError, NetError) as e:
                if (isinstance(e, HttpError) and e.status == 400 and effort and not retried
                        and "thinking" in (e.message or "").lower() and not out.text):
                    effort, retried, steps = None, True, steps - 1     # the model has no thinking level
                    continue
                err = ("stopped", "stopped") if ctx.cancelled() else classify(e, self.label)
                break
            if ctx.cancelled():
                err = ("stopped", "stopped")
                break
            if ctx.left() <= 0:
                err = ("timeout", "")
                break
            for k, v in _usage_of(last_usage).items():
                usage[k] += v
            if blocked or (finish in REFUSALS and not out.text):
                err = ("refusal", "the model declined to answer this question")
                break
            calls = [p["functionCall"] for p in parts if p.get("functionCall")]
            if finish == "MAX_TOKENS":
                err = ("max_tokens", "the answer was cut at the length limit")
                break
            if finish == "MALFORMED_FUNCTION_CALL" and not calls:
                err = ("server", "the model sent a tool call that could not be read")
                break
            if not calls:
                break
            contents.append({"role": "model", "parts": parts})
            responses = []
            for c in calls:
                res, _ = runner(c.get("name") or "", c.get("args") or {})
                fr = {"name": c.get("name") or "", "response": res if isinstance(res, dict) else {"result": res}}
                if c.get("id"):
                    fr["id"] = c["id"]
                responses.append({"functionResponse": fr})
            contents.append({"role": "user", "parts": responses})
            out.tools_done()
        return Result(text=out.text, error=err[0], message=err[1], usage=usage,
                      cost_usd=cost(model_used, usage), billed=True, model_id=model_used,
                      extra={"steps": steps, "calls": runner.calls})

    def test(self, cfg: dict) -> dict:
        key = keystore.get("gemini")
        if not key:
            return {"ok": False, "error": "no API key", "code": "no_key"}
        model = self.model_id(None, cfg)
        t0 = time.time()
        body = self._body("Answer in one short sentence.",
                          [{"role": "user", "parts": [{"text": "Say: the Biblica test works."}]}],
                          "low", tools=False, max_out=1024)
        try:
            try:
                j = self.transport.json("POST", f"{base()}/models/{model}:generateContent",
                                        self._headers(key), body)
            except HttpError as e:
                if e.status != 400 or "thinking" not in (e.message or "").lower():
                    raise
                body["generationConfig"].pop("thinkingConfig", None)
                j = self.transport.json("POST", f"{base()}/models/{model}:generateContent",
                                        self._headers(key), body)
        except (HttpError, NetError) as e:
            code, msg = classify(e, self.label)
            return {"ok": False, "error": msg, "code": code, "latency_s": round(time.time() - t0, 2)}
        usage = _usage_of(j.get("usageMetadata"))
        cand = (j.get("candidates") or [{}])[0]
        reply = "".join(p.get("text") or "" for p in (cand.get("content") or {}).get("parts") or []
                        if isinstance(p, dict) and not p.get("thought"))
        m = j.get("modelVersion") or model
        return {"ok": True, "model": m, "latency_s": round(time.time() - t0, 2), "usage": usage,
                "cost_usd": cost(m, usage), "reply": reply[:200]}
