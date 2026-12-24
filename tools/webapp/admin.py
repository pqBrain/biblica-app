"""The admin pages of the web app (P8.3l, decision 0060): AI providers, keys, limits, usage,
logs, chat history and feedback.

Who may open them (defence in depth; Cloudflare Access is the first gate, docs/admin-access.vi.md;
with the switch `access.enforce` on, access.py decides: the role admin):
- a request through the tunnel needs a valid Cloudflare Access JWT (header
  Cf-Access-Jwt-Assertion): RS256 signature checked against the team's keys
  (https://<team>.cloudflareaccess.com/cdn-cgi/access/certs, cached), `aud` contains the
  application's AUD tag, `exp` in the future, `iss` the team domain, and the email in the
  local admin list;
- a local request (127.0.0.1, not through the tunnel) needs no JWT;
- everything else gets 403.
Team, AUD and emails live in the local admin.json (next to web.json), never in the repo.

    GET  /admin                         P8.48: sends old links to the admin area of the app (/#/admin)
    GET  /api/admin/machine             P8.48: this server (version, data, start) and what the processing machines delivered
    GET  /api/admin/state               config, masked keys, providers, today's spend
    POST /api/admin/config              {order, model, effort, cap_usd_day, ip_per_hour, export,
                                         provider_cfg: {provider, model?, effort?, base_url?}}
    POST /api/admin/key                 {provider, key}      (saved in DPAPI / Keychain)
    POST /api/admin/key/delete          {provider}
    POST /api/admin/test                {provider}: one short question, latency and cost
    GET  /api/admin/usage               ?days=30: per day and provider: turns, tokens, cost
    GET  /api/admin/logs                ?kind=chat|events&days=&provider=&error=&q=&limit=
    GET  /api/admin/history             ?q=&rating=up|down|any&days=&offset=
    GET  /api/admin/conversation        ?id=
    GET  /api/admin/export              ?all=1: JSONL of the conversations (with feedback)
    GET  /api/admin/users               P8.16: the users (admin.json + users.json) and the change history
    POST /api/admin/users               {action: add|role|remove, email, role}
    GET  /api/admin/logs?kind=access    P8.16: the access log (email, method, path, time)
With web.json `access.enforce` on (P8.16, access.py) the gate above is the role: only an admin.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.request
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import applog
import keystore

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
PROVIDERS = ("anthropic", "claude_cli", "openai", "gemini", "openai_compat")
KEYED = ("anthropic", "openai", "gemini", "openai_compat")       # providers with a key field
DEFAULTS = {
    # P8.3p (decision 0077): every keyed vendor before the CLI; one without a key is skipped
    "providers": {"order": ["anthropic", "openai", "gemini", "claude_cli"],
                  "anthropic": {"model": "claude-sonnet-5-5", "effort": "medium", "fallbacks": True},
                  "openai": {"model": "gpt-6.2-sol", "effort": "medium"},
                  "gemini": {"model": "gemini-3.8-flash", "effort": "medium"},
                  "openai_compat": {"base_url": "", "model": ""}},
    "cap_usd_day": 5.0,
    "ip_per_hour": 20,
    "access": {"team": "", "aud": "", "emails": []},
    "export": {"onedrive": False, "dir": ""},
}
ANTHROPIC_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5")
URL_RX = re.compile(r"https?://[A-Za-z0-9.\-\[\]:]+(/[A-Za-z0-9._~/%\-]*)?")


def provider_models() -> dict:
    """The short model list per provider shown in Settings > AI (another id may be typed)."""
    from providers import gemini_api, openai_api
    return {"anthropic": list(ANTHROPIC_MODELS), "openai": list(openai_api.MODELS),
            "gemini": list(gemini_api.MODELS), "openai_compat": []}


def set_provider(prov: dict, body: dict) -> None:
    """providers.<name>.{model, effort, base_url} from a Settings > AI form."""
    from providers.loop import model_ok
    name = str(body.get("provider") or "")
    if name not in KEYED:
        raise ValueError("unknown provider")
    pc = prov.setdefault(name, {})
    if "model" in body:
        m = str(body.get("model") or "").strip()
        if m and not model_ok(m):
            raise ValueError("a model id has letters, digits and . _ - : / only")
        if name == "anthropic" and m not in ANTHROPIC_MODELS:
            raise ValueError("unknown model")
        pc["model"] = m
    if "effort" in body:
        if body["effort"] not in ("low", "medium", "high"):
            raise ValueError("effort is low, medium or high")
        pc["effort"] = body["effort"]
    if "base_url" in body:
        u = str(body.get("base_url") or "").strip().rstrip("/")
        if u and not URL_RX.fullmatch(u):
            raise ValueError("the base URL is http(s)://host[:port]/path")
        pc["base_url"] = u


def add_to_order(name: str) -> None:
    """A provider that just got a key joins the order (before the Claude CLI) if absent."""
    with _lock:
        try:
            raw = json.loads(config_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        o = order(_merge(DEFAULTS, raw))
        if name in o or name not in PROVIDERS:
            return
        i = o.index("claude_cli") if "claude_cli" in o else len(o)
        raw.setdefault("providers", {})["order"] = o[:i] + [name] + o[i:]
        save_config(raw)
_lock = threading.Lock()


# ---------------------------------------------------------------- config

def config_path() -> Path:
    v = os.environ.get("BIBLICA_ADMIN_CONFIG")
    return Path(v).expanduser() if v else keystore.config_dir() / "admin.json"


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load_config() -> dict:
    try:
        raw = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    return _merge(DEFAULTS, raw if isinstance(raw, dict) else {})


def save_config(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def order(cfg: dict) -> list[str]:
    seen: list[str] = []
    for n in (cfg.get("providers") or {}).get("order") or []:
        if n in PROVIDERS and n not in seen:
            seen.append(n)
    return seen or ["claude_cli"]


def update_config(body: dict) -> dict:
    """Apply the editable fields of /api/admin/config; return the new config. Access settings
    (team, AUD, emails) are edited in the file only."""
    with _lock:
        try:
            raw = json.loads(config_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        prov = raw.setdefault("providers", {})
        if "order" in body:
            o = [n for n in body["order"] if n in PROVIDERS] if isinstance(body["order"], list) else []
            if not o:
                raise ValueError("the order needs at least one provider")
            prov["order"] = list(dict.fromkeys(o))
        if isinstance(body.get("provider_cfg"), dict):
            set_provider(prov, body["provider_cfg"])
            c = prov.get("openai_compat") or {}
            o = prov.get("order") or order(_merge(DEFAULTS, raw))
            if body["provider_cfg"].get("provider") == "openai_compat" and c.get("base_url") \
                    and c.get("model") and "openai_compat" not in o and "order" not in body:
                i = o.index("claude_cli") if "claude_cli" in o else len(o)
                prov["order"] = o[:i] + ["openai_compat"] + o[i:]
        a = prov.setdefault("anthropic", {})
        if "model" in body:
            if body["model"] not in ANTHROPIC_MODELS:
                raise ValueError("unknown model")
            a["model"] = body["model"]
        if "effort" in body:
            if body["effort"] not in ("low", "medium", "high"):
                raise ValueError("effort is low, medium or high")
            a["effort"] = body["effort"]
        if "cap_usd_day" in body:
            v = float(body["cap_usd_day"])
            if not 0 <= v <= 1000:
                raise ValueError("the cap is 0 to 1000 USD")
            raw["cap_usd_day"] = round(v, 2)
        if "ip_per_hour" in body:
            v = int(body["ip_per_hour"])
            if not 0 <= v <= 10000:
                raise ValueError("the limit is 0 to 10000")
            raw["ip_per_hour"] = v
        if "export_onedrive" in body:
            raw.setdefault("export", {})["onedrive"] = bool(body["export_onedrive"])
        save_config(raw)
    return load_config()


# ---------------------------------------------------------------- Cloudflare Access JWT

def b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def rsa_verify(n: int, e: int, sig: bytes, msg: bytes) -> bool:
    """RSASSA-PKCS1-v1_5 with SHA-256 (RS256): rebuild the whole expected block, compare."""
    k = (n.bit_length() + 7) // 8
    if n.bit_length() < 2048 or len(sig) != k:
        return False
    s = int.from_bytes(sig, "big")
    if s >= n:
        return False
    m = pow(s, e, n).to_bytes(k, "big")
    t = SHA256_PREFIX + hashlib.sha256(msg).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(m, expected)


class Jwks:
    """The team's signing keys, cached for TTL; an unknown kid refetches at most every 60 s."""

    TTL = 3600

    def __init__(self, fetch=None):
        self.fetch = fetch or self._fetch
        self.keys: dict[str, dict] = {}
        self.at = 0.0
        self.tried = 0.0
        self.team = None
        self.lock = threading.Lock()

    @staticmethod
    def _fetch(team: str) -> dict:
        url = f"https://{team}.cloudflareaccess.com/cdn-cgi/access/certs"
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read())

    def get(self, team: str, kid: str) -> dict | None:
        with self.lock:
            now = time.time()
            stale = team != self.team or now - self.at > self.TTL
            if stale or (kid not in self.keys and now - self.tried > 60):
                self.tried = now
                try:
                    data = self.fetch(team)
                    self.keys = {k["kid"]: k for k in data.get("keys", []) if k.get("kid")}
                    self.at, self.team = now, team
                except Exception as e:  # noqa: BLE001
                    applog.event("admin", action="jwks_error", error=type(e).__name__)
            return self.keys.get(kid) if self.team == team else None


JWKS = Jwks()


def verify_token(token: str, team: str, aud: str, jwks: Jwks | None = None,
                 now: float | None = None) -> tuple[dict | None, str]:
    """(claims, "") when the token is a valid Access JWT of this team and application (RS256
    signature against the team's keys, `aud`, `exp`, `nbf` within 30 s of clock skew, `iss`),
    else (None, reason). Who the email is, and what it may do, is the caller's business."""
    jwks = jwks or JWKS
    if not re.fullmatch(r"[a-z0-9-]{1,63}", team or ""):
        return None, "bad team name"
    parts = (token or "").split(".")
    if len(parts) != 3:
        return None, "not a JWT"
    try:
        head = json.loads(b64url(parts[0]))
        claims = json.loads(b64url(parts[1]))
        sig = b64url(parts[2])
    except (ValueError, TypeError):
        return None, "bad JWT encoding"
    if not isinstance(head, dict) or head.get("alg") != "RS256" or not isinstance(claims, dict):
        return None, "bad algorithm"
    key = jwks.get(team, str(head.get("kid") or ""))
    if not key or key.get("kty") != "RSA":
        return None, "unknown key"
    try:
        n, e = int.from_bytes(b64url(key["n"]), "big"), int.from_bytes(b64url(key["e"]), "big")
    except (KeyError, ValueError, TypeError):
        return None, "bad key"
    if not rsa_verify(n, e, sig, f"{parts[0]}.{parts[1]}".encode()):
        return None, "bad signature"
    now = now or time.time()
    auds = claims.get("aud")
    auds = auds if isinstance(auds, list) else [auds]
    if aud not in auds:
        return None, "wrong audience"
    try:
        if float(claims.get("exp", 0)) < now - 30:
            return None, "expired"
        if claims.get("nbf") is not None and float(claims["nbf"]) > now + 30:
            return None, "not yet valid"
    except (TypeError, ValueError):
        return None, "bad times"
    if claims.get("iss") != f"https://{team}.cloudflareaccess.com":
        return None, "wrong issuer"
    return claims, ""


def verify_jwt(token: str, access: dict, jwks: Jwks | None = None, now: float | None = None) -> tuple[str | None, str]:
    """(email, "") when the token is valid for this application and the email is in the
    admin list of admin.json, else (None, reason)."""
    team = str(access.get("team") or "").strip()
    aud = str(access.get("aud") or "").strip()
    emails = {str(x).strip().lower() for x in access.get("emails") or [] if str(x).strip()}
    if not (team and aud and emails):
        return None, "access not configured"
    claims, why = verify_token(token, team, aud, jwks, now)
    if claims is None:
        return None, why
    email = str(claims.get("email") or "").strip().lower()
    if email not in emails:
        return None, "email not allowed"
    return email, ""


def who(h) -> tuple[str | None, str]:
    """('local' | email, '') when this request may see the admin pages, else (None, reason).
    Switch off (the default): a local request, or a valid Access JWT whose email is in the
    admin list of admin.json. Switch on (web.json access.enforce, P8.16): the role decides."""
    import access
    if access.settings().enforce:
        p = access.principal(h)
        return (p.email or "local", "") if p.role == "admin" else (None, p.reason or "not an admin")
    if not getattr(h, "public", True) and h.client_address[0] in ("127.0.0.1", "::1") \
            and not h.headers.get("CF-Connecting-IP"):
        return "local", ""
    tok = h.headers.get("Cf-Access-Jwt-Assertion") or ""
    if not tok:
        return None, "no access token"
    return verify_jwt(tok, load_config().get("access") or {})


# ---------------------------------------------------------------- usage

def usage(days: int = 30) -> dict:
    """Per day: turns, errors, tokens and cost by provider; plus today and the totals."""
    rows = applog.read("chat", days, 10**6)
    by_day: dict = defaultdict(lambda: defaultdict(lambda: {"turns": 0, "errors": 0, "cost_usd": 0.0,
                                                            "input": 0, "output": 0, "cache_read": 0,
                                                            "cache_write": 0}))
    for r in rows:
        d = str(r.get("t") or "")[:10]
        p = r.get("provider") or "none"
        x = by_day[d][p]
        x["turns"] += 0 if r.get("test") else 1
        x["errors"] += 1 if r.get("error") and not r.get("test") else 0
        if r.get("billed"):
            x["cost_usd"] = round(x["cost_usd"] + float(r.get("cost_usd") or 0), 6)
        for k in ("input", "output", "cache_read", "cache_write"):
            x[k] += int((r.get("tokens") or {}).get(k) or 0)
    total = {"turns": 0, "cost_usd": 0.0}
    for d in by_day.values():
        for x in d.values():
            total["turns"] += x["turns"]
            total["cost_usd"] = round(total["cost_usd"] + x["cost_usd"], 6)
    today = date.today().isoformat()
    t = by_day.get(today, {})
    return {"days": {k: dict(v) for k, v in sorted(by_day.items())}, "total": total,
            "today": {"turns": sum(x["turns"] for x in t.values()),
                      "cost_usd": round(sum(x["cost_usd"] for x in t.values()), 6)},
            "since": (date.today() - timedelta(days=days - 1)).isoformat()}


def logs(kind: str, days: int, provider: str = "", error: str = "", q: str = "", limit: int = 500) -> list[dict]:
    rows = applog.read(kind if kind in applog.KINDS else "chat", days, 10**6)
    out = []
    for r in reversed(rows):
        if provider and r.get("provider") != provider:
            continue
        if error == "only" and not r.get("error"):
            continue
        if error and error != "only" and r.get("error") != error:
            continue
        if q and q.lower() not in json.dumps(r, ensure_ascii=False).lower():
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


_exported: dict[str, str] = {}


def maybe_export(hist) -> Path | None:
    """Once a day, when admin.json says export.onedrive = true and export.dir is set (a
    OneDrive folder the Mac can read), write the conversations with feedback there as
    chat-feedback-<day>.jsonl (docs/chat-export.md). Off by default."""
    cfg = load_config().get("export") or {}
    if hist is None or not cfg.get("onedrive") or not cfg.get("dir"):
        return None
    today = date.today().isoformat()
    if _exported.get("day") == today:
        return None
    _exported["day"] = today
    d = Path(cfg["dir"]).expanduser()
    try:
        d.mkdir(parents=True, exist_ok=True)
        out = d / f"chat-feedback-{today}.jsonl"
        tmp = out.with_suffix(".tmp")
        tmp.write_text("\n".join(hist.export(only_feedback=True)) + "\n", encoding="utf-8")
        os.replace(tmp, out)
        applog.event("admin", action="export_channel", file=out.name)
        return out
    except OSError as e:
        applog.event("server_error", where="export_channel", error=type(e).__name__)
        return None


# ---------------------------------------------------------------- HTTP glue (server.py hooks)

def owns(path: str) -> bool:
    return path in ("/admin", "/admin/") or path.startswith("/api/admin")


def _int(qs, k, d, lo, hi):
    try:
        return max(lo, min(hi, int(qs.get(k) or d)))
    except (TypeError, ValueError):
        return d


def _deny(h, why: str) -> None:
    applog.event("admin", action="denied", reason=why, ip_hash=applog.ip_hash(h.client_ip()))
    h.jsend(403, {"error": "forbidden"})


def page(h) -> None:
    html = (STATIC / "admin.html").read_text(encoding="utf-8")
    v = str(int(max(f.stat().st_mtime for f in STATIC.rglob("*") if f.suffix in (".js", ".css", ".html"))))
    body = html.replace("{{V}}", v).encode()
    h.send_response(200)
    for k, val in (("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store"),
                   ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                   ("Referrer-Policy", "no-referrer"),
                   ("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
                    "require-trusted-types-for 'script'; trusted-types biblica"),
                   ("Content-Length", str(len(body)))):
        h.send_header(k, val)
    h.end_headers()
    h.wfile.write(body)


def state(chat_service) -> dict:
    cfg = load_config()
    prov = chat_service.provider_status(cfg) if chat_service else []
    acc = cfg.get("access") or {}
    pcfg = cfg.get("providers") or {}
    return {"order": order(cfg), "anthropic": pcfg.get("anthropic") or {},
            "models": list(ANTHROPIC_MODELS), "providers": prov, "all_providers": list(PROVIDERS),
            "provider_cfg": {n: {k: v for k, v in (pcfg.get(n) or {}).items() if k in ("model", "effort", "base_url")}
                             for n in KEYED},
            "provider_models": provider_models(),
            "keys": {n: keystore.masked(n) for n in keystore.NAMES}, "keystore": keystore.backend_name(),
            "cap_usd_day": cfg.get("cap_usd_day"), "ip_per_hour": cfg.get("ip_per_hour"),
            "spent_today": round(chat_service.spend.today(), 4) if chat_service else 0,
            "export_onedrive": bool((cfg.get("export") or {}).get("onedrive")),
            "access": {"team": bool(acc.get("team")), "aud": bool(acc.get("aud")),
                       "emails": len(acc.get("emails") or [])},
            "prices": _prices(), "history": bool(chat_service and chat_service.history)}


# P8.48: set by server.py: () -> {"app_version", "data_version", "data_release", "started"}
MACHINE = None


def deliveries() -> list[dict]:
    """What the book-processing machines sent to this server, newest first: one JSON file per machine in
    BIBLICA_DELIVERIES, {"books": <epoch>, "small": <epoch>}, written by the push (never by this server)."""
    d = os.environ.get("BIBLICA_DELIVERIES")
    out = []
    for f in sorted(Path(d).glob("*.json"))[:50] if d else []:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,39}", f.stem):
            continue
        try:
            j = json.loads(f.read_text(encoding="utf-8")[:4000])
            out += [{"machine": f.stem, "what": k, "at": int(j[k])} for k in ("books", "small")
                    if isinstance(j.get(k), (int, float))]
        except (OSError, ValueError, AttributeError):
            continue
    return sorted(out, key=lambda x: -x["at"])


def _prices() -> dict:
    from providers.base import prices
    return prices()


def handle_get(h, path: str, qs: dict, chat_service) -> bool:
    if not owns(path):
        return False
    user, why = who(h)
    if user is None:
        _deny(h, why)
        return True
    if path in ("/admin", "/admin/"):
        page(h)
        return True
    hist = chat_service.history if chat_service else None
    if path == "/api/admin/state":
        h.jsend(200, {**state(chat_service), "user": user})
    elif path == "/api/admin/machine":
        h.jsend(200, {**(MACHINE() if MACHINE else {}), "deliveries": deliveries()})
    elif path == "/api/admin/users":
        import access
        h.jsend(200, {**access.users_state(), "me": user})
    elif path == "/api/admin/usage":
        h.jsend(200, usage(_int(qs, "days", 30, 1, 90)))
    elif path == "/api/admin/logs":
        h.jsend(200, {"rows": logs(str(qs.get("kind") or "chat"), _int(qs, "days", 1, 1, 90),
                                   str(qs.get("provider") or ""), str(qs.get("error") or ""),
                                   str(qs.get("q") or "")[:200], _int(qs, "limit", 500, 1, 5000))})
    elif path == "/api/admin/history":
        if hist is None:
            h.jsend(200, {"rows": [], "stats": {}, "off": True})
        else:
            h.jsend(200, {"rows": hist.conversations(str(qs.get("q") or "")[:200], str(qs.get("rating") or ""),
                                                     _int(qs, "days", 30, 1, 3650), 100,
                                                     _int(qs, "offset", 0, 0, 10**6)),
                          "stats": hist.stats(_int(qs, "days", 30, 1, 3650))})
    elif path == "/api/admin/conversation":
        cid = str(qs.get("id") or "")
        if hist is None or not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", cid):
            h.jsend(400, {"error": "give id"})
        else:
            h.jsend(200, {"conversation": cid, "turns": hist.conversation(cid)})
    elif path == "/api/admin/export":
        if hist is None:
            h.jsend(400, {"error": "history is off"})
            return True
        body = ("\n".join(hist.export(only_feedback=qs.get("all") != "1")) + "\n").encode()
        applog.event("admin", action="export", user=user, bytes=len(body))
        h.send_response(200)
        h.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        h.send_header("Content-Disposition",
                      f'attachment; filename="biblica-chat-{date.today().isoformat()}.jsonl"')
        h.send_header("Cache-Control", "no-store")
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)
    else:
        h.jsend(404, {"error": "not found"})
    return True


def handle_post(h, path: str, body, chat_service) -> bool:
    if not owns(path):
        return False
    user, why = who(h)
    if user is None:
        _deny(h, why)
        return True
    body = body if isinstance(body, dict) else {}
    try:
        if path == "/api/admin/config":
            update_config(body)
            applog.event("admin", action="config", user=user,
                         fields=sorted(k for k in body if k != "key"))
            h.jsend(200, state(chat_service))
        elif path == "/api/admin/users":              # P8.16: add, change or remove a user
            import access
            h.jsend(200, {**access.users_apply(user, body), "me": user})
        elif path == "/api/admin/key":
            name = str(body.get("provider") or "")
            keystore.set(name, str(body.get("key") or "").strip())
            add_to_order(name)
            applog.event("admin", action="key_set", user=user, provider=name, key=keystore.masked(name))
            h.jsend(200, state(chat_service))
        elif path == "/api/admin/key/delete":
            name = str(body.get("provider") or "")
            keystore.delete(name)
            applog.event("admin", action="key_delete", user=user, provider=name)
            h.jsend(200, state(chat_service))
        elif path == "/api/admin/test":
            name = str(body.get("provider") or "")
            p = chat_service.providers.get(name) if chat_service else None
            if p is None:
                h.jsend(400, {"error": "unknown provider"})
                return True
            res = p.test(load_config())
            if res.get("cost_usd") and p.paid:     # a test question is spend too
                applog.write("chat", {"provider": name, "model_id": res.get("model"), "test": True,
                                      "billed": True, "cost_usd": res.get("cost_usd"),
                                      "tokens": res.get("usage") or {}, "s": res.get("latency_s"),
                                      "error": None if res.get("ok") else res.get("code")})
            applog.event("admin", action="test", user=user, provider=name, ok=res.get("ok"),
                         latency_s=res.get("latency_s"))
            h.jsend(200, applog.scrub(res))
        else:
            h.jsend(404, {"error": "not found"})
    except ValueError as e:
        h.jsend(400, {"error": str(e)})
    except OSError as e:
        applog.event("server_error", where="admin", error=type(e).__name__)
        h.jsend(500, {"error": "could not save"})
    return True
