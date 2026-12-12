#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["cryptography>=42", "zstandard>=0.22", "requests>=2.31", "sqlite-vec>=0.1.6", "numpy>=1.26"]   # bookpkg apply (packages channel) opens the vector index
# ///
"""Automatic updates of an installed Biblica (P8.5e): the app from GitHub Releases, the data
from the owner's OneDrive manifest. The Windows installer (P8.5d) registers the task
"Biblica Updater", which runs `watch` at logon.

    uv run --script tools/release/updater.py watch            # the task: a cycle now, then hourly or on request
    uv run --script tools/release/updater.py check            # one cycle (both channels), then exit
    uv run --script tools/release/updater.py status           # print status.json

A cycle, for each channel:
  app   newest release > installed one, not refused before: download to update/staging,
        check SHA256SUMS.sig (Ed25519, the installed app's signing.pub.pem) and every sha256,
        unpack to app/<v>, self-test (--self-check, then the new server on the test port with
        the live data: right version, and a search when there is an index). Then wait until no
        chat answer runs (/api/chat/info active 0), point app/current at <v>, and stop the live
        server; the launcher (run-server.ps1) starts it again from app/current. If the new
        version does not come up, app/current goes back and the server is restarted again.
  data  `datasync` (publish.py sync, folder, URL or share link: signature, sha256, resumable)
        into data/versions/<v>; self-test the new folder on the test port; then
        POST /api/_reload {"data": <folder>} on the live server, so nothing restarts. If the test or the
        reload fails, data/current.json goes back to the previous version.
A version that fails (bad signature, failing self-test, no start after the swap) is written to
update/refused.json and not tried again; a newer one is.

The button "Kiểm tra cập nhật" (POST /api/update/check) writes update/check-requested; `watch`
sees it within seconds. The state is written to update/status.json, which the server shows
in the UI (GET /api/update, and `update` in /api/status).

Settings: <root>/install.json, written by install.ps1 (port, test_port, data_source, and for
tests release_dir, trusted_key, trusted_data_key). Root: BIBLICA_INSTALL_ROOT, else
%LOCALAPPDATA%\\Biblica. The update folder is the server's: BIBLICA_UPDATE_DIR, else
<cache>/biblica/update (on Windows the same place as <root>/update).

P8.14 (the Mac runs from an installed release, tools/release/mac_site.py):
  install-latest   first install: newest release (or --version) into app/<v>, app/current -> <v>;
                   --key is the public key to trust (the checkout's signing.pub.pem)
  install.json `data_dir`   "live data": the server reads that folder (the checkout) and the data
                   channel does nothing (`live_data`); the test server runs on it too
  install.json `exit_after_apply`   `watch` exits 0 after an applied app update, so launchd
                   (KeepAlive) starts it again on the new code
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(TOOLS))
import oscompat as OSC  # noqa: E402

REPO = "pqBrain/biblica-app"
WINDOWS = os.name == "nt"
HOURLY_S = 3600
POLL_S = 5
UA = {"User-Agent": "biblica-updater"}


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def vt(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} updater: {msg}", flush=True)


# ---------------------------------------------------------------- places and settings

class Install:
    def __init__(self, root: Path | None = None):
        r = root or os.environ.get("BIBLICA_INSTALL_ROOT") or (
            Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Biblica"
            if WINDOWS else Path.home() / ".local" / "share" / "biblica")
        self.root = Path(r)
        self.cfg = self._load(self.root / "install.json")
        v = os.environ.get("BIBLICA_UPDATE_DIR")
        self.upd = Path(v) if v else OSC.cache_root() / "biblica" / "update"
        self.upd.mkdir(parents=True, exist_ok=True)
        self.port = int(self.cfg.get("port") or 8770)
        self.test_port = int(self.cfg.get("test_port") or 8771)

    @staticmethod
    def _load(p: Path) -> dict:
        try:
            return json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}

    @property
    def app_root(self) -> Path:
        return self.root / "app"

    @property
    def current_app(self) -> str | None:
        try:
            return (self.app_root / "current.txt").read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    @property
    def data_root(self) -> Path:
        return self.root / "data"

    @property
    def live_data(self) -> Path | None:
        """P8.14: install.json `data_dir`: the data is a folder that is not ours (the Mac's
        checkout); nothing is synced and nothing is copied."""
        d = self.cfg.get("data_dir")
        return Path(d) if d else None

    @property
    def exit_after_apply(self) -> bool:
        return bool(self.cfg.get("exit_after_apply"))

    def current_data(self) -> tuple[str | None, Path | None]:
        if self.live_data is not None:
            return None, self.live_data
        c = self._load(self.data_root / "current.json")
        if not c:
            return None, None
        return c.get("data_version"), self.data_root / c["path"]

    def refused(self) -> dict:
        return self._load(self.upd / "refused.json")

    def refuse(self, channel: str, version: str, reason: str) -> None:
        r = self.refused()
        r.setdefault(channel, {})[version] = {"reason": reason, "at": now_iso()}
        write_json(self.upd / "refused.json", r)


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    OSC.replace(tmp, p)


class Status:
    """update/status.json, read by the server for the UI."""

    def __init__(self, ins: Install):
        self.ins = ins
        self.d = Install._load(ins.upd / "status.json") or {}

    def set(self, **kw) -> None:
        self.d.update(kw)
        self.d["updated_at"] = now_iso()
        self.d["app_version"] = self.ins.current_app
        self.d["data_version"] = self.ins.current_data()[0]
        write_json(self.ins.upd / "status.json", self.d)

    def event(self, channel: str, result: str, version: str | None, message_vi: str) -> None:
        ev = {"at": now_iso(), "channel": channel, "result": result, "version": version, "message_vi": message_vi}
        hist = (self.d.get("history") or [])[-19:] + [ev]
        self.set(last=ev, history=hist)
        log(f"{channel} {version}: {result} ({message_vi})")


# ---------------------------------------------------------------- the live server

def http_json(url: str, data: dict | None = None, timeout: float = 10.0):
    req = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(),
                                 headers={"Content-Type": "application/json", **UA},
                                 method="GET" if data is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (OSError, ValueError):
        return None, None


def status_of(port: int) -> dict | None:
    code, j = http_json(f"http://127.0.0.1:{port}/api/status", timeout=5)
    return j if code == 200 else None


def healthy(st: dict | None) -> bool:
    """Models loaded without error. `models_ready` alone is not enough: the server also sets it
    when the preload failed (then `preload_error` says why), so that searches do not hang."""
    return bool(st and st.get("models_ready") and not st.get("preload_error"))


def chat_active(port: int) -> int:
    code, j = http_json(f"http://127.0.0.1:{port}/api/chat/info", timeout=5)
    return int((j or {}).get("active") or 0) if code == 200 else 0


def listening_pids(port: int) -> list[int]:
    try:
        if WINDOWS:
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
            pids = {int(m.group(1)) for m in re.finditer(rf"\s127\.0\.0\.1:{port}\s+\S+\s+LISTENING\s+(\d+)", out)}
            pids |= {int(m.group(1)) for m in re.finditer(rf"\s0\.0\.0\.0:{port}\s+\S+\s+LISTENING\s+(\d+)", out)}
            return sorted(pids)
        out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
        return sorted(int(x) for x in out.split())
    except (OSError, ValueError):
        return []


def kill_pid(pid: int) -> None:
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            pass


def wait_for(pred, timeout: float, step: float = 2.0):
    end = time.time() + timeout
    while time.time() < end:
        r = pred()
        if r:
            return r
        time.sleep(step)
    return None


# P8.5l: the interpreter of every `uv run` on the PC (the same value as install.ps1's -Python;
# the launchers set it too). x64 CPython managed by uv, on x64 and on Windows on Arm alike:
# torch and sqlite-vec have no win_arm64 wheels, and without a pin uv took a prerelease 3.15
# with no wheels at all and tried to compile cryptography (no MSVC on the PC).
PC_PYTHON = "cpython-3.13-windows-x86_64-none"


def pin_python(env: dict | None = None) -> None:
    """Default UV_PYTHON, UV_PYTHON_PREFERENCE and UV_NO_BUILD on Windows (an explicit value wins)."""
    e = os.environ if env is None else env
    if sys.platform == "win32":
        e.setdefault("UV_PYTHON", PC_PYTHON)
        e.setdefault("UV_PYTHON_PREFERENCE", "only-managed")
        e.setdefault("UV_NO_BUILD", "1")              # wheels only: the PC has no compiler


def uv_exe() -> str:
    u = OSC.find_exe("uv", "UV") if hasattr(OSC, "find_exe") else None
    if not u:
        raise RuntimeError("uv not found")
    return u


def run_test_server(app_dir: Path, data_dir: Path | None, port: int, want_app: str | None,
                    want_data: str | None, timeout: float, need_models: bool = True) -> tuple[bool, str]:
    """Self-test: `--self-check`, then the server of `app_dir` on `port` with `data_dir`
    (isolated chat, cache and update folders). True when it reports the wanted versions and,
    when `need_models` (the live server has its models loaded: a new version must be at least
    as healthy), loads its models and answers a search."""
    server = app_dir / "tools" / "webapp" / "server.py"
    tmp = Path(tempfile.mkdtemp(prefix="biblica-selftest-"))
    env = {**os.environ, "PYTHONUTF8": "1", "BIBLICA_UPDATE_DIR": str(tmp / "upd"),
           "BIBLICA_CHAT_STATE": str(tmp / "chat"), "BIBLICA_CHAT_CWD": str(tmp / "cwd"),
           "BIBLICA_CHAT_LOG": str(tmp / "chat.jsonl"), "BIBLICA_REPORTS": str(tmp / "reports.jsonl"),
           "BIBLICA_PDF_CACHE": str(tmp / "pdf"),
           # P8.14: without it the log of a test server on live data lands in <data>/logs
           "BIBLICA_LOG_DIR": str(tmp / "logs")}
    if data_dir is not None:
        env["BIBLICA_DATA"] = str(data_dir)
        if (data_dir / "models" / "hub").is_dir():      # the PC's data folder holds the models; the Mac's checkout does not
            env["HF_HUB_CACHE"] = str(data_dir / "models" / "hub")
    try:
        r = subprocess.run([uv_exe(), "run", "--quiet", "--script", str(server), "--self-check"],
                           env=env, capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            return False, "self-check: " + (r.stdout + r.stderr).strip()[-300:]
        if listening_pids(port):
            return False, f"test port {port} is in use"
        out = open(tmp / "server.log", "wb")
        p = subprocess.Popen([uv_exe(), "run", "--quiet", "--script", str(server), "--port", str(port)],
                             env=env, stdout=out, stderr=subprocess.STDOUT, **OSC.popen_group_kwargs())
        try:
            st = wait_for(lambda: status_of(port) if p.poll() is None else {"_exited": p.returncode}, 300)
            if not st or "_exited" in st:
                return False, f"the test server did not start ({(st or {}).get('_exited', 'timeout')})"
            if want_app and st.get("app_version") != want_app:
                return False, f"the test server reports app {st.get('app_version')}, expected {want_app}"
            if want_data and st.get("data_version") != want_data:
                return False, f"the test server reports data {st.get('data_version')}, expected {want_data}"
            if st.get("index") and need_models:
                ok = wait_for(lambda: (s := status_of(port) or {}).get("models_ready") and s, timeout)
                if not healthy(ok):
                    return False, f"the test server did not load its models: {(ok or {}).get('preload_error') or 'timeout'}"
                code, j = http_json(f"http://127.0.0.1:{port}/api/search?q=regno&k=3", timeout=120)
                if code != 200 or (j or {}).get("error"):
                    return False, f"search on the test server: HTTP {code} {(j or {}).get('error', '')}"
            return True, "ok"
        finally:
            OSC.kill_tree(p)
            p.wait(timeout=30)
            out.close()
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        return False, f"self-test error: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- app channel

def set_current_link(app_root: Path, version: str) -> None:
    link, target = app_root / "current", app_root / version
    if WINDOWS:
        if link.exists() or os.path.lexists(link):
            os.rmdir(link)                        # a junction: removes the link, never the target
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
        if r.returncode != 0:
            raise OSError(f"mklink /J failed: {r.stdout}{r.stderr}")
    else:
        tmp = app_root / f".current.{os.getpid()}"
        if os.path.lexists(tmp):
            tmp.unlink()
        tmp.symlink_to(version)
        os.replace(tmp, link)
    write_text(app_root / "current.txt", version + "\n")


def write_text(p: Path, s: str) -> None:
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(s, encoding="utf-8")
    OSC.replace(tmp, p)


def releases(ins: Install) -> list[tuple[str, dict]]:
    """[(version, {name: url or path})], newest first, from install.json's release_dir (tests:
    one subfolder per version) or GitHub (published, complete releases only)."""
    out = []
    rd = ins.cfg.get("release_dir")
    if rd:
        for d in Path(rd).iterdir():
            z = next(iter(d.glob("biblica-app-*.zip")), None) if d.is_dir() else None
            if z:
                out.append((z.name[len("biblica-app-"):-len(".zip")], {f.name: str(f) for f in d.iterdir()}))
    else:
        req = urllib.request.Request(f"https://api.github.com/repos/{ins.cfg.get('repo') or REPO}/releases?per_page=20",
                                     headers={**UA, "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            rels = json.loads(r.read())
        for rel in rels:
            if rel.get("draft") or rel.get("prerelease"):
                continue
            v = (rel.get("tag_name") or "").lstrip("v")
            assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets") or []}
            if {f"biblica-app-{v}.zip", "SHA256SUMS", "SHA256SUMS.sig"} <= set(assets):
                out.append((v, assets))
    return sorted(out, key=lambda x: vt(x[0]), reverse=True)


def fetch(src: str, dst: Path) -> None:
    if re.match(r"https?://", src):
        req = urllib.request.Request(src, headers=UA)
        with urllib.request.urlopen(req, timeout=300) as r, open(dst, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
    else:
        shutil.copyfile(src, dst)


def app_channel(ins: Install, st: Status) -> str:
    """Try the releases newer than the installed one, newest first, skipping refused ones;
    stop at the first that applies (a broken newest release does not hide an older good one)."""
    cur = ins.current_app
    if not cur:
        return "not_installed"
    refused = ins.refused().get("app", {})
    cands = [r for r in releases(ins) if vt(r[0]) > vt(cur) and r[0] not in refused]
    if not cands:
        return "up_to_date"
    results = []
    for v, assets in cands:
        r = try_app(ins, st, cur, v, assets)
        results.append(f"{v} {r}")
        if r in ("applied", "postponed"):
            break
    return "; ".join(results)


class StageRefused(ValueError):
    """The release failed its signature or a sha256 (refused before anything is unpacked)."""


def stage_app(ins: Install, v: str, assets: dict, key: Path | None = None) -> Path:
    """P8.14 (moved out of try_app): download release `v`, check SHA256SUMS.sig (Ed25519) and every
    sha256, unpack to app/<v> and return that folder. `key`: the public key to trust (default
    install.json's trusted_key, else the installed app's signing.pub.pem). Raises StageRefused on
    a bad signature or hash; the staging folder is always removed."""
    stage = ins.upd / "staging" / f"app-{v}"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    try:
        for n in ("SHA256SUMS", "SHA256SUMS.sig"):
            fetch(assets[n], stage / n)
        for line in (stage / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            parts = line.split(maxsplit=1)               # every file listed is fetched and checked
            if len(parts) == 2 and parts[1].lstrip("*") in assets:
                fetch(assets[parts[1].lstrip("*")], stage / parts[1].lstrip("*"))
        import verify as V                        # the INSTALLED app's verify.py and key
        key = Path(key or ins.cfg.get("trusted_key") or (ins.app_root / "current" / "tools" / "release" / "signing.pub.pem"))
        try:
            V.verify_release(stage, V.load_public(key))
        except (OSError, ValueError) as e:
            raise StageRefused(str(e)) from e
        dest = ins.app_root / v
        tmp = ins.app_root / f"{v}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(stage / f"biblica-app-{v}.zip") as z:
            for n in z.namelist():
                if n.startswith("/") or ".." in Path(n).parts or not n.startswith(f"biblica-app-{v}/"):
                    raise ValueError(f"unsafe zip entry {n!r}")
            z.extractall(tmp)
        shutil.rmtree(dest, ignore_errors=True)
        (tmp / f"biblica-app-{v}").rename(dest)
        shutil.rmtree(tmp, ignore_errors=True)
        return dest
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def install_latest(ins: Install, key: Path | None = None, version: str | None = None) -> str:
    """P8.14: the first install on the Mac: the newest release (or `version`) into app/<v> and
    app/current -> <v>. Does nothing when an app is already current (the updater moves it on)."""
    if ins.current_app and (ins.app_root / "current").exists():
        return ins.current_app
    rels = releases(ins)
    pick = next(((v, a) for v, a in rels if version in (None, v)), None)
    if not pick:
        raise RuntimeError(f"no release {version or ''} found".replace("  ", " "))
    v, assets = pick
    ins.app_root.mkdir(parents=True, exist_ok=True)
    try:
        stage_app(ins, v, assets, key)
    except StageRefused as e:
        raise RuntimeError(f"release {v} refused: {e}") from e
    set_current_link(ins.app_root, v)
    return v


def try_app(ins: Install, st: Status, cur: str, v: str, assets: dict) -> str:
    st.set(state="downloading", channel="app", target=v)
    try:
        dest = stage_app(ins, v, assets)
    except StageRefused as e:
        ins.refuse("app", v, f"signature: {e}")
        st.event("app", "refused", v, f"Bản {v} bị từ chối: chữ ký hoặc mã sha256 không đúng ({e}).")
        return "refused"
    st.set(state="testing", channel="app", target=v)
    _, ddir = ins.current_data()
    live = status_of(ins.port) or {}
    ok, why = run_test_server(dest, ddir, ins.test_port, v, None, timeout=900,
                              need_models=healthy(live) or not live)
    if not ok:
        ins.refuse("app", v, f"self-test: {why}")
        shutil.rmtree(dest, ignore_errors=True)
        st.event("app", "rolled_back", v, f"Bản {v} không qua tự kiểm tra, vẫn dùng bản {cur} ({why}).")
        return "rolled_back"
    st.set(state="waiting_chat", channel="app", target=v)
    if not wait_for(lambda: chat_active(ins.port) == 0 or None, 1800, 10):
        st.event("app", "postponed", v, f"Bản {v} sẵn sàng; chờ trợ lý trả lời xong để khởi động lại.")
        return "postponed"
    st.set(state="applying", channel="app", target=v)
    swap_and_restart(ins, v)
    swap_timeout = float(ins.cfg.get("swap_timeout_s") or 900)    # install.json; CI makes it short
    up = wait_for(lambda: (s := status_of(ins.port)) and s.get("app_version") == v and s, swap_timeout, 3)
    if up:
        prune_versions(ins.app_root, keep={v, cur})
        st.event("app", "applied", v, f"Đã cập nhật ứng dụng từ {cur} lên {v}.")
        return "applied"
    swap_and_restart(ins, cur)
    back = wait_for(lambda: (s := status_of(ins.port)) and s.get("app_version") == cur and s, 900, 3)
    ins.refuse("app", v, "no start after the swap")
    st.event("app", "rolled_back", v, f"Bản {v} không khởi động được; đã quay lại bản {cur}"
             + ("." if back else " (máy chủ chưa trả lời, xem logs)."))
    return "rolled_back"


def swap_and_restart(ins: Install, version: str) -> None:
    set_current_link(ins.app_root, version)
    for pid in listening_pids(ins.port):
        kill_pid(pid)                             # the launcher starts it again from app/current


def prune_versions(app_root: Path, keep: set) -> None:
    vs = sorted((d.name for d in app_root.iterdir() if d.is_dir() and re.fullmatch(r"\d+\.\d+\.\d+", d.name)),
                key=vt, reverse=True)
    for v in vs[2:]:
        if v not in keep:
            shutil.rmtree(app_root / v, ignore_errors=True)


# ---------------------------------------------------------------- data channel

def data_channel(ins: Install, st: Status) -> str:
    if ins.live_data is not None:             # P8.14: the Mac's server reads the checkout; no copy, no sync
        return "live_data"
    src = ins.cfg.get("data_source")
    if not src:
        return "no_source"
    import datasync as DS
    cur_v, cur_dir = ins.current_data()
    cur_json = ins.data_root / "current.json"
    before = cur_json.read_bytes() if cur_json.exists() else None
    man: dict = {}
    try:
        man = json.loads(DS.P.Source(src).read("manifest.json")) if not DS.is_share_link(src) else {}
    except (OSError, ValueError):
        man = {}
    want = man.get("data_version")
    if want and want == cur_v:
        return "up_to_date"
    need = man.get("min_app_version")
    if need and vt(ins.current_app or "0") < vt(need):
        # P8.5t: data for a newer app waits for it (next check, after the app channel) and is not
        # remembered as refused
        last = st.d.get("last") or {}
        if (last.get("result"), last.get("version")) != ("waiting", want):     # one event, not hourly
            st.event("data", "waiting", want, f"Dữ liệu {want} cần ứng dụng ≥ {need}; chờ cập nhật ứng dụng.")
        return "waiting_for_app"
    if want and want in ins.refused().get("data", {}):
        return "refused_before"
    st.set(state="downloading", channel="data", target=want)
    key = ins.cfg.get("trusted_data_key") or ins.cfg.get("trusted_key")
    try:
        r = DS.sync(src, ins.data_root, pubkey=Path(key) if key else None, app_version=ins.current_app)
    except BaseException as e:                    # publish.sync raises SystemExit on a refusal
        if isinstance(e, KeyboardInterrupt):
            raise
        msg = str(e) or type(e).__name__
        if before is not None:
            write_bytes(cur_json, before)
        if "needs app >=" in msg:                 # P8.5t: a share link's manifest, read by sync only
            st.event("data", "waiting", None, f"Dữ liệu mới cần ứng dụng mới hơn; chờ cập nhật ứng dụng ({msg}).")
            return "waiting_for_app"
        v = "?"
        try:
            v = json.loads(DS.P.Source(src).read("manifest.json")).get("data_version") or "?"
        except BaseException:                     # noqa: BLE001 - only for the message
            pass
        ins.refuse("data", v, f"sync: {msg}")
        st.event("data", "refused", v, f"Dữ liệu {v} bị từ chối, vẫn dùng {cur_v} ({msg}).")
        return "refused"
    if r.get("up_to_date"):
        return "up_to_date"
    new_v = r["data_version"]
    new_dir = Path(r["path"]) if r.get("path") else ins.data_root / "versions" / new_v
    if new_v in ins.refused().get("data", {}):
        if before is not None:
            write_bytes(cur_json, before)
        return "refused_before"
    st.set(state="testing", channel="data", target=new_v)
    app_dir = ins.app_root / "current"
    live = status_of(ins.port) or {}
    warm = healthy(live)
    ok, why = run_test_server(app_dir, new_dir, ins.test_port, None, new_v, timeout=900,
                              need_models=warm or not live)
    if ok:
        code, j = http_json(f"http://127.0.0.1:{ins.port}/api/_reload", {"data": str(new_dir), "warm": warm},
                            timeout=600)
        if code == 200:
            st.event("data", "applied", new_v, f"Đã cập nhật dữ liệu từ {cur_v} lên {new_v} (không cần khởi động lại).")
            return "applied"
        if code is None:                          # no live server: it reads current.json when it starts
            st.event("data", "applied", new_v, f"Dữ liệu {new_v} sẵn sàng; máy chủ sẽ dùng khi khởi động.")
            return "applied"
        why = f"reload HTTP {code}: {(j or {}).get('error', '')}"
    if before is not None:
        write_bytes(cur_json, before)
    ins.refuse("data", new_v, why)
    st.event("data", "rolled_back", new_v, f"Dữ liệu {new_v} không qua kiểm tra, vẫn dùng {cur_v} ({why}).")
    return "rolled_back"


def fetch_share_packages(ins: Install, link: str) -> Path:
    """P8.21: a share link ("anyone with the link can view") to `Biblica/work/packages`, or to a
    folder above it: the package files under a `packages` folder are downloaded into
    `<install>/packages/` (a file already there with the same size is kept); files no longer
    shared are removed. The link is never printed."""
    import datasync as DS
    cache = ins.root / "packages"
    cache.mkdir(parents=True, exist_ok=True)
    src = DS.ShareSource(link)
    want = {}
    for rel in src.files():
        parts = rel.split("/")
        name = parts[-1]
        if name.startswith("book-") and name.endswith(".tar.zst") and (len(parts) == 1 or parts[-2] == "packages"):
            want[name] = rel
    for name, rel in sorted(want.items()):
        dst = cache / name
        size = getattr(src.files()[rel], "size", None)
        if dst.exists() and size and dst.stat().st_size == size:
            continue
        src.fetch(rel, dst)
    for f in cache.glob("book-*.tar.zst"):
        if f.name not in want:
            f.unlink()
    return cache


def packages_source(ins: Install) -> Path | None:
    """P8.21: the folder of per-book packages (`Biblica/work/packages` on the owner's OneDrive):
    install.json `packages_source` (a folder synced on this machine, or a share link, fetched
    into `<install>/packages/`), else `../work/packages` next to a local `data_source` folder."""
    v = ins.cfg.get("packages_source")
    if v and str(v).lower().startswith(("http://", "https://")):
        return fetch_share_packages(ins, str(v))
    if v:
        return Path(v).expanduser()
    src = ins.cfg.get("data_source") or ""
    if src and not src.lower().startswith(("http://", "https://")):
        p = Path(src).expanduser().parent / "work" / "packages"
        return p if p.is_dir() else None
    return None


def packages_channel(ins: Install, st: Status) -> str:
    """P8.21: merge new per-book packages into the data the server reads, after the data
    channel (a new data release first, then the packages it does not hold yet)."""
    src = packages_source(ins)
    if src is None or not src.is_dir():
        return "no_source"
    if not any(src.glob("book-*.tar.zst")):
        return "none"
    tools = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(tools))
    import bookpkg as BP
    root = ins.live_data if ins.live_data is not None else ins.data_root
    if ins.live_data is None and not (root / "current.json").exists():
        return "no_data"
    keys = [Path(k) for k in (ins.cfg.get("trusted_data_key"), ins.cfg.get("trusted_key")) if k]
    pubs = BP.public_keys(keys)
    p = BP.apply(root, [src], keys=pubs, app_version=ins.current_app, dry_run=True)
    for r in p["refused"]:
        if r["file"] not in ins.refused().get("packages", {}):
            ins.refuse("packages", r["file"], r["error"])
            st.event("packages", "refused", r["file"], f"Gói sách {r['file']} bị từ chối ({r['error']}).")
    if not p["apply"]:
        return "up_to_date"
    st.set(state="applying", channel="packages", target=", ".join(p["apply"]))
    live = status_of(ins.port)
    reload = f"http://127.0.0.1:{ins.port}/api/_reload" if live else None
    try:
        r = BP.apply(root, [src], keys=pubs, app_version=ins.current_app, reload=reload)
    except BP.PackageError as e:
        st.event("packages", "rolled_back", None, f"Gói sách không gộp được, vẫn dùng dữ liệu cũ ({e}).")
        return "rolled_back"
    n = len(r["apply"])
    st.event("packages", "applied", None, f"Đã thêm/cập nhật {n} cuốn sách vào thư viện ({r.get('seconds')} giây).")
    return f"{n} applied"


def write_bytes(p: Path, b: bytes) -> None:
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_bytes(b)
    OSC.replace(tmp, p)


# ---------------------------------------------------------------- cycle, lock, watch

class Lock:
    def __init__(self, p: Path):
        self.p = p

    def __enter__(self):
        try:
            fd = os.open(self.p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                pid = int(self.p.read_text().strip() or 0)
                age = time.time() - self.p.stat().st_mtime
            except (OSError, ValueError):
                pid, age = 0, 1e9
            if age < 6 * 3600 and pid and pid_alive(pid):
                raise RuntimeError(f"another updater runs (pid {pid})")
            self.p.unlink(missing_ok=True)
            fd = os.open(self.p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return self

    def __exit__(self, *a):
        self.p.unlink(missing_ok=True)


def pid_alive(pid: int) -> bool:
    if WINDOWS:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def cycle(ins: Install, reason: str) -> dict:
    st = Status(ins)
    st.set(state="checking", reason=reason, last_check=now_iso(), target=None, channel=None)
    out = {}
    with Lock(ins.upd / "updater.lock"):
        for name, fn in (("app", app_channel), ("data", data_channel), ("packages", packages_channel)):
            try:
                out[name] = fn(ins, st)
            except Exception as e:                # noqa: BLE001 - one channel must not stop the other
                out[name] = "error"
                st.event(name, "error", None, f"Lỗi khi cập nhật {name}: {e}")
    msg = "; ".join(f"{k}: {v}" for k, v in out.items())
    st.set(state="idle", last_result=out, last_done=now_iso(), target=None, channel=None, summary=msg)
    log(f"cycle ({reason}) done: {msg}")
    return out


def applied_app(out: dict) -> bool:
    """True when the app channel of a cycle applied a release (its result: "<v> applied", several
    results joined by "; ")."""
    return any(p.strip().endswith(" applied") for p in str(out.get("app") or "").split(";"))


def watch(ins: Install, interval: float = HOURLY_S) -> None:
    req = ins.upd / "check-requested"
    seen = req.stat().st_mtime if req.exists() else 0.0
    nxt = 0.0
    while True:
        reason = None
        if req.exists() and req.stat().st_mtime > seen:
            seen = req.stat().st_mtime
            reason = "button"
        elif time.time() >= nxt:
            reason = "logon" if nxt == 0 else "hourly"
        if reason:
            try:
                out = cycle(ins, reason)
            except RuntimeError as e:             # another updater holds the lock
                log(str(e))
                out = {}
            if ins.exit_after_apply and applied_app(out):
                log("app update applied: exiting so that the supervisor starts the new code")
                return
            nxt = time.time() + interval
        time.sleep(POLL_S)


def main() -> int:
    pin_python()
    for s in (sys.stdout, sys.stderr):              # a console or job in cp1252 must not break on Vietnamese
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["watch", "check", "status", "install-latest"])
    ap.add_argument("--root", type=Path)
    ap.add_argument("--interval", type=float, default=HOURLY_S)
    ap.add_argument("--key", type=Path, help="install-latest: the public key to trust (signing.pub.pem)")
    ap.add_argument("--version", help="install-latest: this release instead of the newest")
    a = ap.parse_args()
    ins = Install(a.root)
    if a.cmd == "status":
        print(json.dumps(Install._load(ins.upd / "status.json"), ensure_ascii=False, indent=1))
        return 0
    if a.cmd == "install-latest":
        try:
            print(install_latest(ins, a.key, a.version))
        except (RuntimeError, OSError, urllib.error.URLError) as e:
            print(f"install-latest: {e}", file=sys.stderr)
            return 1
        return 0
    if a.cmd == "check":
        r = cycle(ins, "manual")
        print(json.dumps(r))
        return 0 if all(v in ("up_to_date", "applied", "no_source", "refused_before", "live_data") or v.endswith(" applied")
                        for v in r.values()) else 2
    watch(ins, a.interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
