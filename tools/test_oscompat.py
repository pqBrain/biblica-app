# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Tests for tools/oscompat.py (P8.5a), run on macOS, Linux and Windows (CI).

Run: uv run --with pytest pytest tools/test_oscompat.py
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oscompat as OSC  # noqa: E402
import libsearch as LS  # noqa: E402


def test_ro_uri_odd_paths(tmp_path):
    odd = "Commentari - Marco #1 100%" + ("" if OSC.WINDOWS else " ?x")   # `?` is not a Windows file name character
    d = tmp_path / odd / "Matteo, è"
    d.mkdir(parents=True)
    db = d / "a b.sqlite"
    c = sqlite3.connect(db)
    c.execute("create table t(x)")
    c.execute("insert into t values (42)")
    c.commit()
    c.close()
    ro = sqlite3.connect(OSC.ro_uri(db), uri=True)
    assert ro.execute("select x from t").fetchone() == (42,)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("insert into t values (1)")          # read-only
    ro.close()
    assert "\\" not in OSC.ro_uri(db)


def test_pick_device_order():
    class B:
        def __init__(self, ok):
            self.ok = ok

        def is_available(self):
            return self.ok

    class T:
        def __init__(self, mps, cuda):
            self.backends = type("x", (), {"mps": B(mps)})()
            self.cuda = B(cuda)
    assert OSC.pick_device(T(True, True)) == ("mps", True)
    assert OSC.pick_device(T(False, True)) == ("cuda", True)
    assert OSC.pick_device(T(False, False)) == ("cpu", False)        # fp32 on the CPU
    assert OSC.pick_device(T(True, True), "cpu") == ("cpu", False)


def test_argv_batches_stay_under_limit():
    items = [f"C:\\Users\\someone\\Biblica\\library\\Commentari - Marco\\Book number {i}.pdf.md" for i in range(600)]
    fixed = ["rg.exe", "--json", "-e", "pattern", "--"]
    batches = OSC.argv_batches(fixed, items, limit=24_000)
    assert sum(len(b) for b in batches) == 600 and len(batches) > 1
    assert [x for b in batches for x in b] == items
    assert all(sum(len(a) + 3 for a in fixed + b) <= 24_000 for b in batches)
    assert OSC.argv_batches(fixed, []) == [[]]


def test_grep_many_files_in_batches(tmp_path, monkeypatch):
    """rg over more files than one command line holds (the library has 520) finds every hit."""
    if not LS.rg_path():
        pytest.skip("ripgrep not installed")
    files = []
    for i in range(300):
        p = tmp_path / "library" / f"Commentari - Marco {i:03d} con un nome lungo per la riga di comando.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"riga\nἀφίημι {i}\n", encoding="utf-8")
        files.append(p)
    monkeypatch.setattr(OSC, "ARGV_MAX", 4000)
    monkeypatch.setattr(LS, "argv_batches", lambda f, it: OSC.argv_batches(f, it, 4000))
    hits = list(LS.grep("ἀφίημι", files))
    assert len(hits) == 300 and {h[1] for h in hits} == {2}
    assert {Path(h[0]) for h in hits} == set(files)


def test_find_exe(tmp_path, monkeypatch):
    name = "biblica-fake-tool"
    exe = tmp_path / (name + (".exe" if OSC.WINDOWS else ""))
    exe.write_text("")
    exe.chmod(0o755)
    monkeypatch.setenv("BIBLICA_FAKE_TOOL", str(exe))
    assert Path(OSC.find_exe(name, "BIBLICA_FAKE_TOOL")) == exe
    monkeypatch.delenv("BIBLICA_FAKE_TOOL")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ.get("PATH", ""))
    assert Path(OSC.find_exe(name)).resolve() == exe.resolve()
    assert OSC.find_exe("biblica-no-such-tool-xyz") is None


def _alive(pid: int) -> bool:
    if OSC.WINDOWS:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:                                    # a zombie (killed, not yet reaped) counts as gone
        st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
        return bool(st.strip()) and not st.strip().startswith("Z")
    except OSError:
        return True


def test_pread_pwrite(tmp_path):
    p = tmp_path / "blocks"
    p.write_bytes(b"\0" * 16)
    fd = os.open(p, os.O_RDWR | OSC.open_binary_flags())
    try:
        assert OSC.pwrite(fd, b"\n\1\r\n", 5) == 4
        assert OSC.pread(fd, 4, 5) == b"\n\1\r\n"            # bytes as written, no line-end translation
        assert OSC.pread(fd, 8, 14) == b"\0\0"                  # short at the end
    finally:
        os.close(fd)
    assert p.read_bytes()[5:9] == b"\n\1\r\n"


def test_pread_fallback_without_os_pread(tmp_path, monkeypatch):
    """The Windows path (os.pread missing) on any OS."""
    monkeypatch.delattr(os, "pread", raising=False)
    monkeypatch.delattr(os, "pwrite", raising=False)
    test_pread_pwrite(tmp_path)


def test_script_argv():
    assert OSC.script_argv(["/x/fake_claude.py", "-p"]) == [sys.executable, "/x/fake_claude.py", "-p"]
    assert OSC.script_argv(["claude", "-p"]) == ["claude", "-p"]


def test_kill_tree_stops_grandchildren(tmp_path):
    pidf = tmp_path / "grandchild.pid"
    code = ("import subprocess, sys, time; "
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
            f"open(r'{pidf}', 'w').write(str(p.pid)); time.sleep(60)")
    p = subprocess.Popen([sys.executable, "-c", code], **OSC.popen_group_kwargs())
    for _ in range(100):
        if pidf.exists() and pidf.read_text():
            break
        time.sleep(0.1)
    gpid = int(pidf.read_text())
    assert _alive(gpid)
    OSC.kill_tree(p)
    p.wait(10)
    for _ in range(50):
        if not _alive(gpid):
            break
        time.sleep(0.1)
    assert not _alive(gpid)
    OSC.kill_tree(p)                       # already gone: no error


def test_replace_and_private_mode(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("new", encoding="utf-8")
    b.write_text("old", encoding="utf-8")
    OSC.replace(a, b)
    assert b.read_text(encoding="utf-8") == "new" and not a.exists()
    b.chmod(0o600)
    assert OSC.private_mode_ok(b)
    if not OSC.WINDOWS:
        b.chmod(0o644)
        assert not OSC.private_mode_ok(b)


def test_cache_root():
    r = OSC.cache_root()
    if OSC.MACOS:
        assert r == Path.home() / "Library" / "Caches"
    elif OSC.WINDOWS:
        assert "AppData" in str(r) or os.environ.get("LOCALAPPDATA")


@pytest.mark.skipif(OSC.WINDOWS, reason="POSIX process groups")
def test_stop_group_ends_the_leader_and_its_orphaned_children(tmp_path):
    """P8.5o: SIGTERM to the group, then SIGKILL to what is left, even after the leader exited."""
    import signal
    import subprocess
    import time
    mark = tmp_path / "child"
    # the leader ignores nothing, its child ignores SIGTERM and would outlive it
    code = ("import subprocess, sys, time\n"
            "c = subprocess.Popen([sys.executable, '-c', 'import signal, time; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(300)'])\n"
            f"open({str(mark)!r}, 'w').write(str(c.pid))\n"
            "time.sleep(300)\n")
    p = subprocess.Popen([sys.executable, "-c", code], **OSC.popen_group_kwargs())
    t0 = time.time()
    while not (mark.exists() and mark.read_text()) and time.time() - t0 < 20:
        time.sleep(0.05)
    child = int(mark.read_text())
    OSC.stop_group(p, wait=2)
    assert p.poll() is not None
    t0 = time.time()
    while time.time() - t0 < 5:
        proc = Path(f"/proc/{child}/stat")              # Linux (slim images have no ps)
        if proc.parent.parent.joinpath("self").exists():
            st = proc.read_text().rsplit(")", 1)[1].split()[0] if proc.exists() else ""
        else:
            st = subprocess.run(["ps", "-o", "stat=", "-p", str(child)], capture_output=True,
                                text=True).stdout.strip()
        if not st or st.startswith("Z"):                 # gone, or a zombie nobody reaped yet
            break
        time.sleep(0.1)
    else:
        raise AssertionError(f"child {child} survived stop_group")


def test_chunk_counts_follow_every_commit(tmp_path):
    """P8.49: the cached count is dropped by any commit, never used inside a transaction, and
    works on an attached schema."""
    import sqlite3
    f = tmp_path / "i.sqlite"
    w = sqlite3.connect(f)
    w.execute("create table chunks(id integer primary key, t text)")
    w.execute("insert into chunks values (5, 'a')")
    w.commit()
    r = sqlite3.connect(f)
    assert OSC.chunk_counts(r) == OSC.chunk_counts(r) == (1, 5)
    for i in range(6, 40):                       # quick commits, same file size
        w.execute("insert into chunks values (?, 'b')", (i,))
        assert OSC.chunk_counts(w) == (i - 4, i)   # its own uncommitted row
        w.commit()
        assert OSC.chunk_counts(r) == (i - 4, i)
    m = sqlite3.connect(":memory:")
    m.execute("attach database ? as m", (str(f),))
    assert OSC.chunk_counts(m, "m") == (35, 39)
    seen = []
    r.set_trace_callback(seen.append)
    OSC.chunk_counts(r)
    assert not any("count(" in s for s in seen)
