# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""P8.5o: the web server leaves no process behind when it is stopped (SIGTERM) or killed
(SIGKILL). On 2026-11-29 the Mac had 414 orphaned `multiprocessing.spawn` workers of the
page-image pool (Renderer in server.py) left by test runs, previews and service restarts.

The test starts the real server (`main`, no models, no chat) in a child process after making
its page-image pool start its workers, stops it, and checks every worker and the
multiprocessing resource tracker are gone within a few seconds.

Run: uv run --with pytest pytest tools/webapp/test_orphans.py
"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals (SIGKILL)")

HARNESS = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
import server as W
pool = W.RENDER.pool()
for f in [pool.submit(os.getpid) for _ in range(8)]:
    f.result(60)
from multiprocessing import resource_tracker as rt
pids = {"workers": sorted(pool._processes), "tracker": getattr(rt._resource_tracker, "_pid", None)}
print("PIDS " + json.dumps(pids), flush=True)
sys.exit(W.main(["--no-preload", "--no-chat", "--port", sys.argv[2]]))
"""


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def alive(pid: int) -> bool:
    """True while `pid` runs (a zombie, exited but not reaped, counts as gone)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():
        try:
            return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except (OSError, IndexError):
            return False
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    st = r.stdout.strip()
    return bool(st) and not st.startswith("Z")


def start(tmp_path, **extra):
    port = _port()
    env = {**os.environ, **extra, "BIBLICA_WEB_CONFIG": str(tmp_path / "web.json"),
           "BIBLICA_LOG_DIR": str(tmp_path / "logs"), "BIBLICA_ADMIN_CONFIG": str(tmp_path / "admin.json"),
           "BIBLICA_KEYSTORE": "file:" + str(tmp_path / "keys"), "BIBLICA_CHAT_STATE": str(tmp_path / "chat")}
    p = subprocess.Popen([sys.executable, "-c", HARNESS, str(HERE), str(port)], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                         start_new_session=True)
    try:
        pids = None
        t0 = time.time()
        while time.time() - t0 < 60:
            line = p.stdout.readline()
            if not line:
                break
            if line.startswith("PIDS "):
                pids = json.loads(line[5:])
                break
        assert pids and pids["workers"], "the harness did not report its workers"
        while time.time() - t0 < 60:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=2) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(0.2)
            assert p.poll() is None, "the server exited before it answered"
        else:
            raise AssertionError("the server did not answer in 60 s")
        return p, pids
    except BaseException:
        os.killpg(p.pid, signal.SIGKILL)
        raise


def wait_gone(pids: list[int], seconds: float) -> list[int]:
    t0 = time.time()
    while True:
        left = [x for x in pids if alive(x)]
        if not left or time.time() - t0 > seconds:
            return left
        time.sleep(0.1)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL], ids=["TERM", "KILL"])
def test_no_process_survives_the_server(tmp_path, sig):
    p, pids = start(tmp_path)
    procs = pids["workers"] + ([pids["tracker"]] if pids["tracker"] else [])
    assert all(alive(x) for x in pids["workers"])
    try:
        os.kill(p.pid, sig)              # the server only, never its group: the workers must go alone
        p.wait(15)
        if sig == signal.SIGTERM:
            assert p.returncode == 0, "SIGTERM ends the server like Ctrl-C (exit 0)"
        left = wait_gone(procs, 5)
        assert not left, f"still running {5} s after SIG{sig.name[3:]}: {left}"
    finally:
        for x in procs:
            if alive(x):
                os.kill(x, signal.SIGKILL)
        if p.poll() is None:
            p.kill()


def test_server_stops_when_its_parent_pid_is_gone(tmp_path):
    """BIBLICA_WEB_PARENT_PID (the e2e fixture sets it): a pytest killed before its teardown."""
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    p, pids = start(tmp_path, BIBLICA_WEB_PARENT_PID=str(parent.pid))
    try:
        parent.kill()
        parent.wait(5)
        p.wait(15)
        assert p.returncode == 0
        assert not wait_gone(pids["workers"], 5)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)


def test_a_stop_lets_the_running_request_finish(monkeypatch):
    """P8.48: a restart from admin waits for a running search, not for idle connections, and not for ever."""
    import server as S
    from http.server import BaseHTTPRequestHandler
    import http.client
    started, go = threading.Event(), threading.Event()

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/slow":
                started.set()
                go.wait(10)
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
    monkeypatch.setattr(S, "RUNNING", S.Running())
    H.do_GET = S.RUNNING.count(H.do_GET)
    srv = S.Server(("127.0.0.1", 0), H)
    loop = threading.Thread(target=srv.serve_forever, daemon=True)
    loop.start()
    idle = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
    idle.request("GET", "/fast")
    assert idle.getresponse().read() == b"ok"                     # stays open, does nothing
    out = []

    def ask():
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
        c.request("GET", "/slow")
        out.append(c.getresponse().read())
    t = threading.Thread(target=ask, daemon=True)
    t.start()
    assert started.wait(5)
    srv.shutdown()
    assert srv.drain(0.3) == 1                                    # still running: the limit holds
    threading.Timer(0.3, go.set).start()
    assert srv.drain(5) == 0
    t.join(5)
    assert out == [b"ok"]
    idle.close()
    monkeypatch.setenv("BIBLICA_DRAIN_S", "nonsense")
    assert S.drain_seconds() == 0.0
