"""The picture pack of the Visuals page: satellite tiles and photos of places in one SQLite file,
read only. BIBLICA_VIZ_MEDIA names it; unset, missing or unreadable, the page draws its vector map.
A file put in its place is picked up at the next request. Built by tools/corpus/build_media.py."""
from __future__ import annotations

import os
import sqlite3
import threading

from oscompat import ro_uri

_lock = threading.Lock()
_db: sqlite3.Connection | None = None
_seen: tuple | None = None      # the file behind _db


def _open() -> sqlite3.Connection | None:
    """Call with _lock held."""
    global _db, _seen
    path = os.environ.get("BIBLICA_VIZ_MEDIA") or ""
    try:
        st = os.stat(path) if path else None
    except OSError:
        st = None
    now = (path, st.st_mtime_ns, st.st_size, st.st_ino) if st else None
    if now != _seen:
        if _db:
            _db.close()
        _db, _seen = None, now
        if now:
            try:
                db = sqlite3.connect(ro_uri(path), uri=True, check_same_thread=False)
                db.execute("SELECT 1 FROM meta, tiles, photos LIMIT 1").fetchall()
                _db = db
            except sqlite3.Error:
                pass
    return _db


def _ask(sql: str, args: tuple = ()) -> list:
    with _lock:
        db = _open()
        try:
            return db.execute(sql, args).fetchall() if db else []
        except (sqlite3.Error, OverflowError):   # a number wider than SQLite's
            return []


def info() -> dict:
    """What the page needs to know before it draws: is there a pack, and whose are its photos."""
    meta = dict(_ask("SELECT key, value FROM meta"))
    if not meta.get("version"):
        return {"on": False}
    photos = {k: rest for k, *rest in _ask("SELECT key, author, license, source, about FROM photos")}
    return {"on": True, "v": meta["version"], "zoom": int(meta.get("zoom") or 0), "photos": photos}


def tile(q: dict) -> bytes:
    try:
        args = tuple(int(q[k]) for k in ("z", "x", "y"))
    except (KeyError, ValueError):
        raise ValueError("a tile is z, x and y") from None
    got = _ask("SELECT data FROM tiles WHERE z=? AND x=? AND y=?", args)
    if not got:
        raise FileNotFoundError("no tile")
    return got[0][0]


def photo(q: dict) -> bytes:
    col = "large" if q.get("size") == "large" else "small"
    got = _ask(f"SELECT {col} FROM photos WHERE key=?", (q.get("key") or "",))
    if not got:
        raise FileNotFoundError("no photo")
    return got[0][0]


def kind(data: bytes) -> str:
    return "image/png" if data[:4] == b"\x89PNG" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg"
