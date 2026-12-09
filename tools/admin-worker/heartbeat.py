#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Heartbeat client of the always-on /admin Worker (P8.18, decision 0114). Runs under launchd via install_heartbeat.sh.

Posts one small JSON document to `POST <public_host>/admin/api/heartbeat` with the shared secret in the
header `X-Heartbeat-Secret`. The Worker marks the machine on while heartbeats keep coming (a machine that
sent none for 150 s is off) and uses the server's heartbeat to decide whether /admin can reach the server.

    # the Mac or the PC (server), once, or every minute with --loop
    HEARTBEAT_URL=https://<public_host>/admin/api/heartbeat HEARTBEAT_SECRET_FILE=<file with the secret> \
      uv run tools/admin-worker/heartbeat.py --machine mac-server --kind server \
        --version-from http://127.0.0.1:8771/api/version --loop 60
    # a Kaggle kernel (only the standard library is needed there)
    python heartbeat.py --machine kaggle-lane1 --kind kaggle --info batch=b007 --info lane=1 --once
    # going down on purpose
    uv run tools/admin-worker/heartbeat.py --machine mac-server --state off --once
    # P8.23 (decision 0117): a server that can take the site over reports its own tunnel, its health URL and
    # whether its cloudflared is connected, so /admin can switch the public host's DNS to it
    ... --tunnel-config ~/.cloudflared/config.yml --health-url https://<machine>-origin.<zone>/api/version \
        --tunnel-ready-url http://127.0.0.1:20241/ready

The secret comes from `--secret-file` / `HEARTBEAT_SECRET_FILE` (first line) or `HEARTBEAT_SECRET`; it is
never printed and never passed on a command line. Exit code 0 when the Worker answered 200, 1 otherwise;
`--loop` keeps going through failures (a server that cannot reach the Worker must not stop serving).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

NAME_RX = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
KINDS = ("server", "kaggle", "other")
TIMEOUT_S = 10.0


def build_payload(machine: str, kind: str = "server", version: str | None = None, state: str = "on",
                  info: dict | None = None) -> dict:
    """The JSON body of one heartbeat (same rules as src/heartbeat.ts of the Worker)."""
    machine = machine.strip().lower()
    if not NAME_RX.fullmatch(machine):
        raise ValueError("machine: 1-40 characters a-z 0-9 . _ -")
    if kind not in KINDS:
        raise ValueError(f"kind: one of {', '.join(KINDS)}")
    if state not in ("on", "off"):
        raise ValueError("state: on or off")
    body: dict = {"machine": machine, "kind": kind, "state": state}
    if version:
        body["version"] = version
    if info:
        body["info"] = {k: (v[:80] if isinstance(v, str) else v) for k, v in info.items()}
    return body


def read_secret(secret_file: str | None = None, env: dict | None = None) -> str:
    env = os.environ if env is None else env
    path = secret_file or env.get("HEARTBEAT_SECRET_FILE")
    if path:
        text = Path(path).expanduser().read_text(encoding="utf-8").strip()
        return text.splitlines()[0].strip() if text else ""
    return (env.get("HEARTBEAT_SECRET") or "").strip()


def local_version(url: str, timeout: float = 3.0) -> str | None:
    """`app_version` of the local server's /api/version (mac_site.py reads the same endpoint)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return str(json.load(r).get("app_version") or "") or None
    except (OSError, ValueError):
        return None


TUNNEL_RX = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
HEALTH_RX = re.compile(r"https://[a-z0-9.-]+/api/version|http://127\.0\.0\.1:\d{2,5}/api/version")


def read_tunnel_id(config: str | Path) -> str | None:
    """The tunnel id of a cloudflared config.yml (`tunnel: <uuid>`); None when unreadable or not a uuid
    (a tunnel given by name is not enough: the Worker matches the DNS target `<uuid>.cfargotunnel.com`)."""
    try:
        text = Path(config).expanduser().read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"(?m)^tunnel:\s*['\"]?([0-9A-Fa-f-]{36})['\"]?\s*$", text)
    tid = m.group(1).lower() if m else ""
    return tid if TUNNEL_RX.fullmatch(tid) else None


def tunnel_ready(url: str, timeout: float = 3.0) -> bool | None:
    """cloudflared's metrics /ready: 200 = connected to Cloudflare, another status = not connected, no answer =
    unknown (None: the Worker's own health check through the tunnel decides then)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except urllib.error.HTTPError:
        return False
    except (OSError, ValueError):
        return None


def tunnel_fields(tunnel_id: str | None, health_url: str | None, ready: bool | None) -> dict:
    """The P8.23 fields of a server heartbeat (empty without a tunnel id; same rules as src/heartbeat.ts)."""
    if not tunnel_id:
        return {}
    tid = tunnel_id.strip().lower()
    if not TUNNEL_RX.fullmatch(tid):
        raise ValueError("tunnel id: a tunnel uuid")
    out: dict = {"tunnel_id": tid}
    if health_url:
        if not HEALTH_RX.fullmatch(health_url):
            raise ValueError("health url: https://<host>/api/version")
        out["health_url"] = health_url
    if ready is not None:
        out["tunnel_ready"] = ready
    return out


EMAIL_RX = re.compile(r"[^@\s<>]{1,64}@[a-z0-9.-]{1,190}\.[a-z]{2,24}")
MAX_ADMINS = 50


def _json_file(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def read_admins(config_dir: str | Path) -> list[str]:
    """The server's admin emails, by the rules of tools/webapp/access.py admin_emails(): admin.json
    `access.emails` plus the users of users.json whose role is "admin". Lowercased, valid, sorted, at most 50
    (the Worker's cap). Unreadable files give fewer emails, never an error. Emails are never printed."""
    d = Path(config_dir).expanduser()
    acc = _json_file(d / "admin.json").get("access")
    emails = {str(x).strip().lower() for x in (acc.get("emails") or [])
              if str(x).strip()} if isinstance(acc, dict) and isinstance(acc.get("emails"), list) else set()
    users = _json_file(d / "users.json").get("users")
    if isinstance(users, dict):
        emails |= {str(e).strip().lower() for e, v in users.items() if isinstance(v, dict) and v.get("role") == "admin"}
    return sorted(e for e in emails if EMAIL_RX.fullmatch(e))[:MAX_ADMINS]


def post(url: str, secret: str, payload: dict, timeout: float = TIMEOUT_S) -> tuple[int, str]:
    """One POST; (HTTP status, short body) or (0, reason) when the Worker cannot be reached."""
    if not secret:
        return 0, "no secret (HEARTBEAT_SECRET_FILE or HEARTBEAT_SECRET)"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={
        "Content-Type": "application/json", "X-Heartbeat-Secret": secret, "User-Agent": "biblica-heartbeat/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(300).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "replace")
    except (OSError, ValueError) as e:
        return 0, f"{type(e).__name__}: {e}"[:200]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", default=os.environ.get("HEARTBEAT_URL"), help="https://<public_host>/admin/api/heartbeat")
    ap.add_argument("--machine", required=True, help="a-z 0-9 . _ - (mac-server, pc-reader, kaggle-lane1)")
    ap.add_argument("--kind", default="server", choices=KINDS)
    ap.add_argument("--version")
    ap.add_argument("--version-from", help="read app_version from this URL (the local /api/version)")
    ap.add_argument("--state", default="on", choices=("on", "off"))
    ap.add_argument("--info", action="append", default=[], metavar="KEY=VALUE", help="small facts shown in the tab (batch=b007)")
    ap.add_argument("--admins-config-dir", metavar="DIR",
                    help="kind server only: send the admin emails of DIR/admin.json and DIR/users.json "
                         "(the installer passes ~/.config/biblica); read again on every beat")
    ap.add_argument("--tunnel-config", metavar="FILE",
                    help="kind server only (P8.23): send the tunnel id of this cloudflared config.yml (read on every beat)")
    ap.add_argument("--tunnel-id", help="kind server only: the tunnel id itself, instead of --tunnel-config")
    ap.add_argument("--health-url", help="https://<health host>/api/version: the URL the Worker checks before a switch")
    ap.add_argument("--tunnel-ready-url", metavar="URL", help="cloudflared metrics /ready (http://127.0.0.1:20241/ready)")
    ap.add_argument("--secret-file")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--once", action="store_true", help="send one heartbeat (default)")
    g.add_argument("--loop", type=int, metavar="SECONDS", help="send every SECONDS (60) until stopped")
    a = ap.parse_args(argv)
    if not a.url:
        ap.error("--url or HEARTBEAT_URL is required")
    if a.health_url and not HEALTH_RX.fullmatch(a.health_url):
        ap.error("--health-url: https://<host>/api/version")
    if a.tunnel_id and not TUNNEL_RX.fullmatch(a.tunnel_id.strip().lower()):
        ap.error("--tunnel-id: a tunnel uuid")
    info = {}
    for kv in a.info:
        k, _, v = kv.partition("=")
        info[k] = int(v) if v.isdigit() else v
    try:
        secret = read_secret(a.secret_file)
    except OSError as e:
        print(f"heartbeat: cannot read the secret file: {e.strerror}", file=sys.stderr)
        return 1
    while True:
        version = a.version or (local_version(a.version_from) if a.version_from else None)
        payload = build_payload(a.machine, a.kind, version, a.state, info or None)
        if a.admins_config_dir and a.kind == "server":
            admins = read_admins(a.admins_config_dir)
            if admins:                          # none found: leave the Worker's stored list alone
                payload["admins"] = admins
        if a.kind == "server" and (a.tunnel_id or a.tunnel_config):
            tid = a.tunnel_id or read_tunnel_id(a.tunnel_config)
            if tid:                             # unreadable config: no tunnel fields, the Worker keeps the stored ones
                payload.update(tunnel_fields(tid, a.health_url,
                                             tunnel_ready(a.tunnel_ready_url) if a.tunnel_ready_url else None))
        code, body = post(a.url, secret, payload)
        if code != 200:
            print(f"heartbeat: HTTP {code} {body}", file=sys.stderr)
        if not a.loop:
            return 0 if code == 200 else 1
        time.sleep(max(5, a.loop))


if __name__ == "__main__":
    raise SystemExit(main())
