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


def local_started(url: str, timeout: float = 3.0) -> str | None:
    """`started_at` of the local server's /api/version: another value = another process."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return str(json.load(r).get("started_at") or "") or None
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


def _json_obj(body: str) -> dict:
    try:
        v = json.loads(body)
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def post(url: str, secret: str, payload: dict, timeout: float = TIMEOUT_S) -> tuple[int, str]:
    """One POST; (HTTP status, short body) or (0, reason) when the Worker cannot be reached."""
    if not secret:
        return 0, "no secret (HEARTBEAT_SECRET_FILE or HEARTBEAT_SECRET)"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={
        "Content-Type": "application/json", "X-Heartbeat-Secret": secret, "User-Agent": "biblica-heartbeat/1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(300).decode("utf-8", "replace")
    except (OSError, ValueError) as e:
        return 0, f"{type(e).__name__}: {e}"[:200]


# ---------------------------------------------------------------- P8.25: restart from /admin, and self-heal
#
# The Worker hands a queued "Khởi động lại" to the next heartbeat of the machine (`command` in its answer). The heartbeat
# is an outbound HTTPS call to the Worker, so the command arrives while the machine's own tunnel is down, which is the
# case it is for (after a sleep the site answered 530 although the server ran). The machine then restarts its tunnel
# connector, and its web server first when that does not answer, and sends the result with the next beat.
# Self-heal: the same restart, by itself, when the tunnel or the server stays down for a few beats in a row.

LAUNCHD = {"tunnel": "com.biblica.tunnel", "web": "com.biblica.web"}                      # tools/tunnel.sh, mac_site.py
WIN_TASKS = {"tunnel": "Biblica Tunnel", "web": "Biblica Server"}                          # install.ps1, TaskPath \Biblica\
# P8.48: a Linux server (systemd). The heartbeat has no right to restart anything: it leaves an empty file in this
# folder, and a root path unit restarts the one service the file stands for (Biblica's web server or its tunnel).
LINUX_REQUESTS = Path("/run/biblica-restart")
DOWN_STATUSES = {502, 503, 504} | set(range(520, 531))                                      # = src/route.ts originDown


def restart_command(service: str, platform: str | None = None, uid: int | None = None) -> list[str] | None:
    """The command that restarts one service ("tunnel" or "web") on this platform; None where there is none."""
    platform = platform or sys.platform
    if platform == "darwin":
        return ["launchctl", "kickstart", "-k", f"gui/{os.getuid() if uid is None else uid}/{LAUNCHD[service]}"]
    if platform == "win32":
        t = WIN_TASKS[service]
        ps = (f"Stop-ScheduledTask -TaskPath '\\Biblica\\' -TaskName '{t}' -ErrorAction SilentlyContinue; Start-Sleep 2; "
              f"Start-ScheduledTask -TaskPath '\\Biblica\\' -TaskName '{t}'")
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps]
    if platform == "linux" and LINUX_REQUESTS.is_dir():
        return ["/usr/bin/touch", str(LINUX_REQUESTS / service)]
    return None


def run_command(cmd: list[str], timeout: float = 60.0) -> tuple[bool, str]:
    import subprocess
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"{type(e).__name__}"
    return r.returncode == 0, (r.stderr or r.stdout or "").strip()[:120]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def site_reachable(url: str, timeout: float = 8.0) -> bool | None:
    """GET the public /api/version through Cloudflare: 2xx = the tunnel carries the site, a Cloudflare "origin down"
    status (502-504, 520-530) = it does not, anything else (no Internet, an Access redirect) = unknown."""
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "biblica-heartbeat/1"}), timeout=timeout) as r:
            return 200 <= r.status < 300
    except urllib.error.HTTPError as e:
        return False if e.code in DOWN_STATUSES else None
    except (OSError, ValueError):
        return None


def site_url_of(heartbeat_url: str) -> str | None:
    m = re.match(r"(https://[a-z0-9.-]+)/admin/api/heartbeat$", heartbeat_url or "")
    return f"{m.group(1)}/api/version" if m else None


class Probe:
    """How this machine looks now: is its web server answering, does its tunnel carry the site."""

    def __init__(self, version_url: str | None, ready_url: str | None, site_url: str | None):
        self.version_url, self.ready_url, self.site_url = version_url, ready_url, site_url
        self.role: str | None = None            # the Worker's answer: a standby's public host is the other machine's

    def server_ok(self) -> bool | None:
        return None if not self.version_url else local_version(self.version_url) is not None

    def tunnel_ok(self) -> bool | None:
        ready = tunnel_ready(self.ready_url) if self.ready_url else None
        if ready is False:
            return False
        site = site_reachable(self.site_url) if self.site_url and self.role != "standby" else None
        if site is not None:
            return site
        return ready


def wait_for(check, timeout: float, step: float = 3.0, sleep=time.sleep, clock=time.monotonic) -> bool | None:
    """Poll check() until True or timeout; the last answer (None when it never knew)."""
    end, last = clock() + timeout, None
    while True:
        last = check()
        if last or clock() >= end:
            return last
        sleep(step)


def do_restart(probe: Probe, run=run_command, platform: str | None = None, sleep=time.sleep, clock=time.monotonic,
               force_web: bool = False) -> tuple[bool, str]:
    """Restart the tunnel, and the web server first when it does not answer. (ok, a short report in plain Vietnamese)."""
    tcmd, wcmd = restart_command("tunnel", platform), restart_command("web", platform)
    if not tcmd or not wcmd:
        return False, "Máy này không tự khởi động lại được."
    notes = []
    web_was = probe.server_ok()
    if force_web or web_was is False:
        vurl = getattr(probe, "version_url", None)
        before = local_started(vurl) if vurl else None
        ok, why = run(wcmd)
        if not ok:
            return False, f"Không khởi động lại được chương trình web ({why or 'lỗi'})."
        # the old process may still answer for a moment: wait for one that started later
        if not wait_for(lambda: probe.server_ok() and (before is None or local_started(vurl) != before), 180,
                        sleep=sleep, clock=clock):
            return False, "Đã khởi động lại chương trình web nhưng nó chưa chạy lại được."
        notes.append("Chương trình web đã được khởi động lại.")
    ok, why = run(tcmd)
    if not ok:
        return False, f"Không khởi động lại được kết nối (tunnel) ({why or 'lỗi'})."
    sleep(5)
    t = wait_for(probe.tunnel_ok, 90, step=5, sleep=sleep, clock=clock)
    if t is False:
        return False, " ".join(notes + ["Đã khởi động lại kết nối nhưng trang web vẫn chưa vào được; kiểm tra Internet của máy."])
    if t is None:
        return True, " ".join(notes + ["Đã khởi động lại kết nối (chưa kiểm tra được trang web từ bên ngoài)."])
    return True, " ".join(notes + ["Đã nối lại kết nối; trang web vào lại được."])


class Healer:
    """Self-heal: restart after `beats` beats in a row with the tunnel down (`server_beats` with the server down),
    then wait `cooldown` seconds before the next try, doubled after each failure (at most 2 hours)."""

    def __init__(self, beats: int = 3, server_beats: int = 5, cooldown: float = 900.0, clock=time.monotonic):
        self.beats, self.server_beats, self.base, self.clock = beats, server_beats, cooldown, clock
        self.cooldown, self.tunnel_bad, self.server_bad, self.next_at = cooldown, 0, 0, 0.0

    def observe(self, server_ok: bool | None, tunnel_ok: bool | None) -> bool:
        """True when a restart is due now."""
        self.server_bad = self.server_bad + 1 if server_ok is False else 0
        self.tunnel_bad = self.tunnel_bad + 1 if tunnel_ok is False and server_ok is not False else 0
        due = self.server_bad >= self.server_beats or self.tunnel_bad >= self.beats
        return due and self.clock() >= self.next_at

    def done(self, ok: bool) -> None:
        self.cooldown = self.base if ok else min(self.cooldown * 2, 7200.0)
        self.next_at = self.clock() + self.cooldown
        self.tunnel_bad = self.server_bad = 0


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
    ap.add_argument("--no-restart", action="store_true",
                    help="P8.25: ignore 'Khởi động lại' from /admin and never restart by itself (kind server only)")
    ap.add_argument("--no-self-heal", action="store_true", help="take restarts from /admin, but never restart by itself")
    ap.add_argument("--restart-web", action="store_true",
                    help="P8.48: a restart asked from /admin always restarts the web server, not only when it is down")
    ap.add_argument("--site-url", help="the public https://<host>/api/version the self-heal checks (default: from --url)")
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
    can_restart = a.kind == "server" and not a.no_restart and restart_command("tunnel") is not None
    probe = Probe(a.version_from, a.tunnel_ready_url, a.site_url or site_url_of(a.url))
    healer = Healer() if can_restart and a.loop and not a.no_self_heal else None
    result: dict | None = None                  # a restart's report, sent until the Worker answered 200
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
        if result is not None:
            payload["command_result"] = result
        code, body = post(a.url, secret, payload)
        if code != 200:
            print(f"heartbeat: HTTP {code} {body}", file=sys.stderr)
        answer = _json_obj(body) if code == 200 else {}
        if code == 200:
            result = None
            probe.role = answer.get("role") if isinstance(answer.get("role"), str) else None
        cmd = answer.get("command") if isinstance(answer.get("command"), dict) else None
        if cmd and cmd.get("action") == "restart" and isinstance(cmd.get("id"), int):
            if can_restart:
                print(f"heartbeat: restart {cmd['id']} asked from /admin", file=sys.stderr)
                ok, detail = do_restart(probe, force_web=a.restart_web)
                if healer:
                    healer.done(ok)
            else:
                ok, detail = False, "Máy này không nhận lệnh khởi động lại."
            result = {"id": cmd["id"], "ok": ok, "detail": detail}
            print(f"heartbeat: restart {'ok' if ok else 'failed'}: {detail}", file=sys.stderr)
            continue                            # report at once
        if healer and a.state == "on" and healer.observe(probe.server_ok() if version is None else True, probe.tunnel_ok()):
            print("heartbeat: self-heal: the site has been down for a few minutes, restarting", file=sys.stderr)
            ok, detail = do_restart(probe)
            healer.done(ok)
            result = {"id": None, "ok": ok, "detail": "Máy tự khởi động lại vì mất kết nối. " + detail}
            print(f"heartbeat: self-heal {'ok' if ok else 'failed'}: {detail}", file=sys.stderr)
            continue
        if not a.loop:
            return 0 if code == 200 else 1
        time.sleep(max(5, a.loop))


if __name__ == "__main__":
    raise SystemExit(main())
