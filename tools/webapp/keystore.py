"""AI API keys on the serving machine only (P8.3l).

    get("anthropic") -> "sk-ant-..." | None      set(name, value)      delete(name)
    masked("anthropic") -> "sk-ant-…a1b2" | None

Backends, picked once per process:
- Windows: DPAPI for the current user (CryptProtectData through ctypes); the encrypted blob is a
  file in <config>/keys/<name>.dpapi (the installer's ACL covers <config>). Only this Windows user
  on this PC can decrypt it.
- macOS: the login Keychain through the `security` CLI, service "biblica-ai", account <name>.
  The value goes to `security -i` on stdin, never in argv.
- BIBLICA_KEYSTORE=file:<dir> (tests, Linux): one 0600 file per key in <dir>.

A key never goes to logs, history, /api responses, git or OneDrive: callers show `masked()`.
Reads are cached for CACHE_S, and set/delete update the cache at once, so a key saved on /admin
applies to the next question without a restart (a second instance re-reads within CACHE_S).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

SERVICE = "biblica-ai"
NAMES = ("anthropic", "openai", "gemini", "openai_compat")
KEY_RX = re.compile(r"[A-Za-z0-9_\-.]{20,300}")
COMPAT_RX = re.compile(r"[A-Za-z0-9_\-.:]{1,300}")     # a local server may take any short token
CACHE_S = 30
_cache: dict[str, tuple[float, str | None]] = {}
_lock = threading.Lock()


def config_dir() -> Path:
    v = os.environ.get("BIBLICA_WEB_CONFIG")
    return Path(v).expanduser().parent if v else Path.home() / ".config" / "biblica"


def mask(value: str | None) -> str | None:
    if not value:
        return None
    head = value[:7] if value.startswith("sk-") else value[:3]
    return f"{head}…{value[-4:]}"


def valid(name: str, value: str) -> str | None:
    if name not in NAMES:
        return "unknown provider"
    if not (COMPAT_RX if name == "openai_compat" else KEY_RX).fullmatch(value or ""):
        return "the key has characters or a length an API key does not have"
    if name == "anthropic" and not value.startswith("sk-ant-"):
        return "an Anthropic key starts with sk-ant-"
    if name == "openai" and not value.startswith("sk-"):
        return "an OpenAI key starts with sk-"
    return None


# ---------------------------------------------------------------- backends

class FileStore:
    def __init__(self, d: Path):
        self.d = d

    def get(self, name):
        try:
            return (self.d / name).read_text(encoding="utf-8").strip() or None
        except OSError:
            return None

    def set(self, name, value):
        self.d.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.d, 0o700)                 # user only (no-op on Windows)
        except OSError:
            pass
        p = self.d / name
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(value)

    def delete(self, name):
        (self.d / name).unlink(missing_ok=True)


class KeychainStore:
    def get(self, name):
        r = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-a", name, "-w"],
                           capture_output=True, text=True, timeout=10)
        return (r.stdout.strip() or None) if r.returncode == 0 else None

    def set(self, name, value):
        # `security -i` reads the command on stdin: the key never appears in a process list
        cmd = f'add-generic-password -U -s {SERVICE} -a {name} -l "Biblica {name} API key" -w {value}\n'
        r = subprocess.run(["security", "-i"], input=cmd, capture_output=True, text=True, timeout=10)
        if r.returncode != 0 or "error" in (r.stderr or "").lower():
            raise OSError("the Keychain refused the key")

    def delete(self, name):
        subprocess.run(["security", "delete-generic-password", "-s", SERVICE, "-a", name],
                       capture_output=True, text=True, timeout=10)


class DpapiStore:
    """CryptProtectData / CryptUnprotectData, CurrentUser scope, no UI."""

    def __init__(self, d: Path):
        self.d = d
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes

        class BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
        self.BLOB = BLOB
        self.crypt = ctypes.windll.crypt32
        self.kernel = ctypes.windll.kernel32

    def _call(self, fn, data: bytes, desc: str | None = None) -> bytes:
        ct = self.ct
        buf = ct.create_string_buffer(data, len(data))
        src = self.BLOB(len(data), ct.cast(buf, ct.POINTER(ct.c_char)))
        out = self.BLOB()
        if not fn(ct.byref(src), desc, None, None, None, 0x1, ct.byref(out)):   # UI_FORBIDDEN
            raise OSError("DPAPI failed")
        try:
            return ct.string_at(out.pbData, out.cbData)
        finally:
            self.kernel.LocalFree(out.pbData)

    def protect(self, data: bytes) -> bytes:
        return self._call(self.crypt.CryptProtectData, data, "biblica")

    def unprotect(self, blob: bytes) -> bytes:
        return self._call(self.crypt.CryptUnprotectData, blob)

    def get(self, name):
        try:
            return self.unprotect((self.d / f"{name}.dpapi").read_bytes()).decode() or None
        except OSError:
            return None

    def set(self, name, value):
        self.d.mkdir(parents=True, exist_ok=True)
        tmp = self.d / f"{name}.dpapi.tmp"
        tmp.write_bytes(self.protect(value.encode()))
        os.replace(tmp, self.d / f"{name}.dpapi")

    def delete(self, name):
        (self.d / f"{name}.dpapi").unlink(missing_ok=True)


_store = None


def store():
    global _store
    if _store is None:
        v = os.environ.get("BIBLICA_KEYSTORE", "")
        if v.startswith("file:"):
            _store = FileStore(Path(v[5:]).expanduser())
        elif sys.platform == "win32":
            _store = DpapiStore(config_dir() / "keys")
        elif sys.platform == "darwin":
            _store = KeychainStore()
        else:
            _store = FileStore(config_dir() / "keys")
    return _store


def reset() -> None:
    """Forget the backend and the cache (tests)."""
    global _store
    _store = None
    with _lock:
        _cache.clear()


def get(name: str) -> str | None:
    with _lock:
        hit = _cache.get(name)
        if hit and time.monotonic() - hit[0] < CACHE_S:
            return hit[1]
    try:
        v = store().get(name)
    except (OSError, subprocess.SubprocessError):
        v = None
    with _lock:
        _cache[name] = (time.monotonic(), v)
    return v


def set(name: str, value: str) -> None:  # noqa: A001  (module API: keystore.set)
    bad = valid(name, value)
    if bad:
        raise ValueError(bad)
    store().set(name, value)
    with _lock:
        _cache[name] = (time.monotonic(), value)


def delete(name: str) -> None:
    if name not in NAMES:
        raise ValueError("unknown provider")
    store().delete(name)
    with _lock:
        _cache[name] = (time.monotonic(), None)


def masked(name: str) -> str | None:
    return mask(get(name))


def backend_name() -> str:
    return type(store()).__name__.replace("Store", "").lower()
