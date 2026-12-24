"""Small OS helpers so the web server and its search code run on macOS, Linux and Windows
(P8.5a). Standard library only; imported by tools/webapp/server.py, chat.py, pdf_source.py,
semsearch.py, libsearch.py, biblica_mcp.py.

- `ro_uri(path)`: a read-only SQLite URI that survives spaces, `#`, `?`, `%` and Windows drive
  letters and backslashes (`file:C:/Users/x/build/index.sqlite?mode=ro`).
- `pick_device()`: MPS, then CUDA, then CPU; fp16 on a GPU, fp32 on the CPU.
- `find_exe(name)`: $ENV, PATH (PATHEXT on Windows: `rg.exe`, `claude.cmd`), then the usual
  install places (Homebrew, ~/.local/bin, winget's Links folder, Scoop, Cargo).
- `kill_tree(proc)`: stop a child and everything it started (a process group on POSIX,
  `taskkill /T /F` on Windows, where `Popen.kill` stops only the first process).
- `replace(src, dst)`: `os.replace`, retried on Windows while another handle has `dst` open.
- `cache_root()`: ~/Library/Caches (macOS), %LOCALAPPDATA% (Windows), else $XDG_CACHE_HOME.
- `private_mode_ok(path)`: the owner-only permission check of secret files (POSIX mode bits;
  on Windows the ACL is set by the installer, P8.5d, so the check passes).
- `argv_batches(fixed, items)`: split a long file list so each command line stays under the
  Windows limit (32,767 characters; 8,191 through cmd.exe).
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"
ARGV_MAX = 24_000 if WINDOWS else 200_000      # characters per command line, with margin


def ro_uri(path: str | Path, mode: str = "ro") -> str:
    """`file:<path>?mode=ro` with the path percent-quoted (forward slashes, drive letter kept)."""
    p = Path(path)
    s = p.as_posix() if p.is_absolute() else str(p).replace("\\", "/")
    return f"file:{quote(s, safe='/:')}?mode={mode}"


_COUNTS: dict[str, tuple] = {}


def _db_state(path: str) -> tuple | None:
    """What changes with every commit to a SQLite file: size, modification time and the file
    change counter of its header (bytes 24-27). None when it cannot tell: no file, or a WAL file
    with content (commits then do not touch the header)."""
    try:
        wal = path + "-wal"
        if os.path.exists(wal) and os.path.getsize(wal):
            return None
        st = os.stat(path)
        with open(path, "rb") as f:
            return st.st_ino, st.st_size, st.st_mtime_ns, f.read(28)[24:]
    except OSError:
        return None


def chunk_counts(con, schema: str = "main") -> tuple[int, int]:
    """(number of chunks, largest id) of `schema`.chunks, counted once per state of the file.
    The count scans a whole index (about 0.3 s for 3.6 million chunks on the cloud server) and
    one search asks for it 9 to 16 times. Never from the cache inside a transaction or for an
    in-memory index."""
    path = next((r[2] for r in con.execute("pragma database_list") if r[1] == schema), "") or ""
    state = _db_state(path) if path and not con.in_transaction else None
    got = _COUNTS.get(path)
    if state and got and got[0] == state:
        return got[1]
    n = tuple(con.execute(f"select count(*), coalesce(max(id), 0) from {schema}.chunks").fetchone())
    if state and state == _db_state(path):               # nobody wrote while it counted
        _COUNTS[path] = (state, n)
    return n


def pick_device(torch=None, prefer: str = "auto") -> tuple[str, bool]:
    """(device, fp16): MPS, then CUDA, then CPU (fp32). `prefer` other than "auto" is kept
    (fp16 only on a GPU). BIBLICA_DEVICE overrides "auto"."""
    if prefer == "auto":
        prefer = os.environ.get("BIBLICA_DEVICE") or "auto"
    if prefer != "auto":
        return prefer, prefer in ("mps", "cuda")
    if torch is None:
        import torch  # noqa: PLC0415
    mps = getattr(getattr(torch, "backends", None), "mps", None)
    if mps is not None and mps.is_available():
        return "mps", True
    cuda = getattr(torch, "cuda", None)
    if cuda is not None and cuda.is_available():
        return "cuda", True
    return "cpu", False


def torch_threads() -> int:
    """Torch CPU threads for the query encoder: BIBLICA_THREADS, else 2 on a Mac (the model runs
    on MPS), else half the cores, 2 to 8 (a Windows or Linux PC encodes on the CPU)."""
    try:
        v = int(os.environ.get("BIBLICA_THREADS") or 0)
    except ValueError:
        v = 0
    if v > 0:
        return v
    return 2 if MACOS else min(8, max(2, (os.cpu_count() or 4) // 2))


def _extra_dirs() -> list[Path]:
    h = Path.home()
    if WINDOWS:
        la = Path(os.environ.get("LOCALAPPDATA") or h / "AppData" / "Local")
        return [la / "Microsoft" / "WinGet" / "Links", h / "scoop" / "shims", h / ".cargo" / "bin",
                h / ".local" / "bin", la / "Programs" / "claude", Path(os.environ.get("APPDATA") or h) / "npm"]
    return [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), h / ".local" / "bin", h / ".cargo" / "bin",
            Path("/usr/bin")]


def find_exe(name: str, env: str | None = None) -> str | None:
    """The full path of a program: $env (if it exists), PATH, then the usual install places."""
    v = os.environ.get(env) if env else None
    if v and (Path(v).exists() or shutil.which(v)):
        return shutil.which(v) or v
    w = shutil.which(name)
    if w:
        return w
    exts = [""] + ([e.lower() for e in (os.environ.get("PATHEXT") or ".EXE;.CMD;.BAT").split(";") if e]
                   if WINDOWS else [])
    for d in _extra_dirs():
        for e in exts:
            p = d / (name + e)
            if p.is_file():
                return str(p)
    return None


def popen_group_kwargs() -> dict:
    """Popen arguments that put the child in its own group, so `kill_tree` can stop it all."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def kill_tree(p: subprocess.Popen) -> None:
    """Stop `p` and its children. Never raises."""
    if p.poll() is not None:
        return
    try:
        if WINDOWS:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=10)
        else:
            try:
                if os.getpgid(p.pid) == p.pid:      # its own group (start_new_session)
                    os.killpg(p.pid, signal.SIGKILL)
                    return
            except (ProcessLookupError, PermissionError, AttributeError):
                pass
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        p.kill()
    except OSError:
        pass


def stop_group(p: subprocess.Popen, wait: float = 10) -> None:
    """Stop `p` politely, then for sure (P8.5o): SIGTERM to its process group (it was started
    with `popen_group_kwargs`), wait up to `wait` s, then SIGKILL to whatever of the group is
    left, the leader's children included even when the leader is gone. Without its own group,
    terminate, wait, `kill_tree`. Windows: terminate, wait, `kill_tree`. Never raises."""
    group = False
    if not WINDOWS:
        try:
            group = os.getpgid(p.pid) == p.pid
        except (ProcessLookupError, PermissionError, OSError):
            group = False
    try:
        if group:
            os.killpg(p.pid, signal.SIGTERM)
        elif p.poll() is None:
            p.terminate()
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        p.wait(wait)
    except subprocess.TimeoutExpired:
        pass
    if group:
        try:
            os.killpg(p.pid, signal.SIGKILL)     # stragglers of the group, if any
        except (ProcessLookupError, PermissionError, OSError):
            pass
    kill_tree(p)
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        pass


def replace(src: str | Path, dst: str | Path, tries: int = 20, wait: float = 0.05) -> None:
    """os.replace; on Windows a reader holding `dst` open makes it fail (PermissionError),
    so it is retried for about a second."""
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if not WINDOWS or i == tries - 1:
                raise
            time.sleep(wait)


_FD_LOCK = None


def _fd_lock():
    global _FD_LOCK
    if _FD_LOCK is None:
        import threading
        _FD_LOCK = threading.Lock()
    return _FD_LOCK


def pread(fd: int, n: int, offset: int) -> bytes:
    """os.pread, which Windows lacks: there, seek and read under a lock (the descriptor's
    position is shared by every thread)."""
    if hasattr(os, "pread"):
        return os.pread(fd, n, offset)
    with _fd_lock():
        os.lseek(fd, offset, os.SEEK_SET)
        out = bytearray()
        while len(out) < n:
            b = os.read(fd, n - len(out))
            if not b:
                break
            out += b
        return bytes(out)


def pwrite(fd: int, data: bytes, offset: int) -> int:
    """os.pwrite, which Windows lacks (see pread)."""
    if hasattr(os, "pwrite"):
        return os.pwrite(fd, data, offset)
    with _fd_lock():
        os.lseek(fd, offset, os.SEEK_SET)
        view, done = memoryview(data), 0
        while done < len(data):
            done += os.write(fd, view[done:])
        return done


def open_binary_flags() -> int:
    """os.O_BINARY on Windows (without it os.read and os.write translate line ends), else 0."""
    return getattr(os, "O_BINARY", 0)


def script_argv(argv: list[str]) -> list[str]:
    """A command whose program is a Python script (`*.py`, e.g. a fake CLI in tests) runs it
    with this interpreter: Windows cannot start a script by its shebang."""
    if argv and str(argv[0]).lower().endswith(".py"):
        return [sys.executable, *argv]
    return argv


def cache_root() -> Path:
    """The per-user cache folder (without the `biblica` part)."""
    if MACOS:
        return Path.home() / "Library" / "Caches"
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def private_mode_ok(path: Path) -> bool:
    """True when the secret file at `path` is readable by its owner only (POSIX). On Windows
    the mode bits say nothing about the ACL, so this returns True there."""
    if WINDOWS:
        return True
    return not (path.stat().st_mode & 0o077)


def argv_batches(fixed: list[str], items: list[str], limit: int = ARGV_MAX) -> list[list[str]]:
    """`items` split so that `fixed + batch` stays below `limit` characters on one command line."""
    base = sum(len(a) + 3 for a in fixed)
    out, cur, n = [], [], base
    for it in items:
        w = len(it) + 3
        if cur and n + w > limit:
            out.append(cur)
            cur, n = [], base
        cur.append(it)
        n += w
    if cur or not out:
        out.append(cur)
    return out


def utf8_stdio() -> None:
    """Write UTF-8 to the console and logs on Windows (cp1252 cannot print Greek)."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
