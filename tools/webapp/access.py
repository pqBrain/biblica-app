"""Roles for the whole site (P8.16, ops plan GĐ2, decision 0113): who may do what.

One switch, `access.enforce` in web.json (next to the PDF source settings), OFF by default. Off
means the site behaves exactly as before (decision 0051: open, /admin behind its own Access check).
On, every request needs a role:

- a request through the tunnel needs the Cloudflare Access JWT (header `Cf-Access-Jwt-Assertion`):
  RS256 signature against the team's keys (admin.verify_token), `aud` = this application,
  `exp` and `iss` checked. No header: 401. A bad token: 403.
- the email in the token decides the role: in the admin list (admin.json `access.emails`, plus the
  admins added in the Users tab, users.json) = `admin`, any other valid email = `reader`.
- a request from this computer (not through the tunnel: the reader's PC app, the Mac's own checks)
  is a reader, or an admin when `localhost_role` is "admin".
- GET /api/version answers without a token (PUBLIC_PATHS: the health checks of the release tools);
- readers keep search, read, chat, verse, compare, citations; ADMIN_GET and ADMIN_POST below, and
  /admin with /api/admin/*, answer 403 to them.

web.json:
    "access": {"enforce": false, "team_domain": "<team>.cloudflareaccess.com", "aud": "<AUD tag>",
               "localhost_role": "reader"},
    "beta": ["whoami"]                       # features only admins see (/api/me.beta)

The file is read again when it changes, so the switch needs no restart. `GET /api/me` answers
{email, role, beta, enforce, local} with the switch off too (role "admin": today's open site).

Users (users.json next to admin.json): {"users": {email: {role, added, by}}, "history": [...]},
written atomically; the access log is the `access` kind of applog (email, method, path, time; no
query string; capped per day, kept 30 days).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import admin as ADMIN
import applog
import keystore

LOCAL_IPS = ("127.0.0.1", "::1")
ROLES = ("admin", "reader")
HISTORY_MAX = 500
# the routes a reader may not call (the switch on): the library sources, the OCR pipeline, the
# settings (the OneDrive link), the updater; /admin and /api/admin/* are added by needs_admin()
ADMIN_GET = ("/api/sources", "/api/pipeline", "/api/settings", "/api/update")
ADMIN_POST = ("/api/settings", "/api/settings/test", "/api/update/check", "/api/_reload")
# answered without a token (the Cloudflare Access app may bypass it): the health checks of ship.sh and
# the updater read it through the tunnel (tools/release/mac_site.py); it holds the versions, nothing else
PUBLIC_PATHS = ("/api/version",)
# polled or fetched by every page: not worth a line in the access log (a denial is always logged)
QUIET = ("/api/status", "/api/me", "/api/version", "/api/chat/stream", "/api/chat/turns", "/api/chat/info",
         "/api/_chat_tool")
EMAIL_RX = re.compile(r"[^@\s,;<>\"']{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,24}")
BETA_RX = re.compile(r"[a-z0-9_.\-]{1,40}")
_lock = threading.Lock()


# ---------------------------------------------------------------- config (web.json)

def web_config_path() -> Path:
    return keystore.config_dir() / "web.json"


_cfg_cache: dict = {"key": None, "val": {}}


def web_config() -> dict:
    """web.json, read again only when the file changes (stat key)."""
    p = web_config_path()
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        key = (str(p), None, None)
    if _cfg_cache["key"] != key:
        try:
            raw = json.loads(p.read_text(encoding="utf-8")) if key[1] is not None else {}
        except (OSError, ValueError):
            raw = {}
        _cfg_cache.update(key=key, val=raw if isinstance(raw, dict) else {})
    return _cfg_cache["val"]


@dataclass(frozen=True)
class Settings:
    enforce: bool = False
    team: str = ""
    aud: str = ""
    localhost_role: str = "reader"


def team_name(v: str) -> str:
    """`<team>.cloudflareaccess.com`, a URL of it or just `<team>` -> `<team>` ('' if it is none)."""
    v = str(v or "").strip().lower()
    v = re.sub(r"^https?://", "", v).split("/")[0]
    v = v.removesuffix(".cloudflareaccess.com")
    return v if re.fullmatch(r"[a-z0-9-]{1,63}", v) else ""


def settings() -> Settings:
    cfg = web_config()
    a = cfg.get("access") if isinstance(cfg.get("access"), dict) else {}
    if a.get("enforce") is not True:        # the switch off: nothing else is read
        return Settings()
    old = ADMIN.load_config().get("access") or {}              # admin.json of P8.3l: team and aud
    return Settings(
        enforce=True,
        team=team_name(a.get("team_domain") or old.get("team") or ""),
        aud=str(a.get("aud") or old.get("aud") or "").strip(),
        localhost_role="admin" if a.get("localhost_role") == "admin" else "reader")


def beta_list() -> tuple:
    cfg = web_config()
    beta = cfg.get("beta")
    return tuple(dict.fromkeys(b for b in beta if isinstance(b, str) and BETA_RX.fullmatch(b))) \
        if isinstance(beta, list) else ()


# ---------------------------------------------------------------- users (users.json)

def users_path() -> Path:
    return ADMIN.config_path().with_name("users.json")


def _load_users() -> dict:
    try:
        raw = json.loads(users_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    users = {str(k).lower(): v for k, v in (raw.get("users") or {}).items()
             if isinstance(v, dict) and v.get("role") in ROLES} if isinstance(raw.get("users"), dict) else {}
    hist = [h for h in (raw.get("history") or []) if isinstance(h, dict)] if isinstance(raw.get("history"), list) else []
    return {"users": users, "history": hist}


def _save_users(d: dict) -> None:
    p = users_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def config_admins() -> set[str]:
    """The admin emails of admin.json (access.emails): always admins, changed in the file only."""
    return {str(x).strip().lower() for x in (ADMIN.load_config().get("access") or {}).get("emails") or []
            if str(x).strip()}


def admin_emails() -> set[str]:
    u = _load_users()["users"]
    return config_admins() | {e for e, v in u.items() if v["role"] == "admin"}


def role_of(email: str) -> str:
    return "admin" if (email or "").strip().lower() in admin_emails() else "reader"


def users_state() -> dict:
    d = _load_users()
    cfg = config_admins()
    rows = [{"email": e, "role": "admin", "source": "admin.json", "added": None, "by": None} for e in sorted(cfg)]
    rows += [{"email": e, "role": v["role"], "source": "users", "added": v.get("added"), "by": v.get("by")}
             for e, v in sorted(d["users"].items()) if e not in cfg]
    return {"users": rows, "history": list(reversed(d["history"]))[:200], "enforce": settings().enforce}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def users_apply(actor: str, body: dict) -> dict:
    """Add, change or remove a user (`action` add | role | remove); raises ValueError with a
    short reason. Never lets the last admin go, and nobody changes their own entry."""
    action = str(body.get("action") or "")
    email = str(body.get("email") or "").strip().lower()
    role = str(body.get("role") or "reader")
    if action not in ("add", "role", "remove"):
        raise ValueError("action is add, role or remove")
    if not EMAIL_RX.fullmatch(email) or len(email) > 254:
        raise ValueError("this is not an email address")
    if role not in ROLES:
        raise ValueError("role is admin or reader")
    with _lock:
        d = _load_users()
        users, cfg = d["users"], config_admins()
        before = cfg | {e for e, v in users.items() if v["role"] == "admin"}
        if email == (actor or "").lower():
            raise ValueError("you cannot change your own entry")
        if email in cfg:
            raise ValueError("this admin is set in admin.json: edit the file")
        cur = users.get(email)
        if action == "add":
            if cur:
                raise ValueError("already listed")
            users[email] = {"role": role, "added": _now(), "by": actor}
            entry = {"action": "add", "email": email, "role": role}
        elif cur is None:
            raise ValueError("not listed")
        elif action == "role":
            if cur["role"] == role:
                raise ValueError("already has this role")
            entry = {"action": "role", "email": email, "role": role, "from": cur["role"]}
            users[email] = {**cur, "role": role}
        else:
            entry = {"action": "remove", "email": email, "role": cur["role"]}
            del users[email]
        if before and not (cfg | {e for e, v in users.items() if v["role"] == "admin"}):
            raise ValueError("there must be at least one admin")
        d["history"] = (d["history"] + [{"t": _now(), "by": actor, **entry}])[-HISTORY_MAX:]
        _save_users(d)
    applog.event("admin", action="users", user=actor, change=entry["action"], email=email, role=entry["role"])
    return users_state()


# ---------------------------------------------------------------- who is asking

@dataclass(frozen=True)
class Principal:
    email: str | None          # the Access email, "local" for this computer, None when refused
    role: str | None           # "admin" | "reader" | None (refused)
    local: bool = False
    reason: str = ""
    status: int = 200          # 401 no token, 403 bad token (when role is None)


def is_local(h) -> bool:
    """A request from this computer itself: not through the tunnel (no public Host, no
    CF-Connecting-IP) and from loopback. cloudflared also connects from loopback, which is why
    the Host and the header count."""
    return not getattr(h, "public", True) and h.client_address[0] in LOCAL_IPS \
        and not h.headers.get("CF-Connecting-IP")


_tokens: dict = {}          # (token, team, aud) -> (email, valid until): a good token is checked once a minute


def _email_from_token(tok: str, s: Settings) -> tuple[str | None, str]:
    key = (tok, s.team, s.aud)
    now = time.time()
    hit = _tokens.get(key)
    if hit and hit[1] > now:
        return hit[0], ""
    claims, why = ADMIN.verify_token(tok, s.team, s.aud, ADMIN.JWKS)
    if claims is None:
        return None, why
    email = str(claims.get("email") or "").strip().lower()
    if not EMAIL_RX.fullmatch(email):
        return None, "no email in the token"
    if len(_tokens) > 256:
        _tokens.clear()
    _tokens[key] = (email, min(now + 60, float(claims.get("exp") or 0) + 30))
    return email, ""


def principal(h) -> Principal:
    s = settings()
    local = is_local(h)
    if not s.enforce:                       # today: nobody is asked, everybody may do everything
        return Principal("local" if local else None, "admin", local)
    if local:
        return Principal("local", s.localhost_role, True)
    tok = h.headers.get("Cf-Access-Jwt-Assertion") or ""
    if not tok:
        return Principal(None, None, reason="no access token", status=401)
    if not (s.team and s.aud):
        return Principal(None, None, reason="access not configured", status=403)
    email, why = _email_from_token(tok, s)
    if email is None:
        return Principal(None, None, reason=why, status=403)
    return Principal(email, role_of(email))


def needs_admin(method: str, path: str) -> bool:
    if path in ("/admin", "/admin/") or path.startswith("/api/admin"):
        return True
    return path in (ADMIN_POST if method == "POST" else ADMIN_GET)


def admin_may_use_remotely(path: str) -> bool:
    """With the switch on, a verified admin may use Settings through the tunnel (the Settings tab
    of /admin); the reload of the data stays on this computer."""
    return path != "/api/_reload"


def audit(h, p: Principal, method: str, path: str, ok: bool, why: str = "") -> None:
    if ok and (path in QUIET or not (path.startswith("/api/") or path in ("/", "/admin", "/admin/"))):
        return
    # the server's own monitor searches every few minutes to see that Biblica answers: not a person's visit
    if ok and p.email == "local" and path == "/api/search" and h.headers.get("User-Agent") == "vmwatch":
        return
    applog.write("access", {"email": p.email or "-", "role": p.role or "-", "method": method, "path": path[:200],
                            "ok": ok, **({"why": why} if why else {}),
                            "ip_hash": applog.ip_hash(h.client_ip()) if hasattr(h, "client_ip") else ""})


def enforce(h, method: str, path: str, send) -> bool:
    """True when the request may go on. When it may not, `send(code, {"error": ...})` has
    answered. The switch off: always True, nothing logged. Sets h.principal."""
    p = principal(h)
    h.principal = p
    if not settings().enforce:
        return True
    if p.role is None and method == "GET" and path in PUBLIC_PATHS:
        return True
    if p.role is None:
        audit(h, p, method, path, False, p.reason)
        send(p.status, {"error": "sign in with Cloudflare Access" if p.status == 401 else "forbidden"})
        return False
    if needs_admin(method, path) and p.role != "admin":
        audit(h, p, method, path, False, "reader")
        send(403, {"error": "forbidden: administrators only"})
        return False
    audit(h, p, method, path, True)
    return True


def me(h) -> dict:
    """GET /api/me. The beta list only reaches an administrator who is known: a request from this
    computer or, with the switch on, a verified admin (never an open public visitor)."""
    p = getattr(h, "principal", None) or principal(h)
    s = settings()
    known = p.role == "admin" and (s.enforce or p.local)
    return {"email": p.email, "role": p.role or "reader", "beta": list(beta_list()) if known else [],
            "enforce": s.enforce, "local": p.local}
