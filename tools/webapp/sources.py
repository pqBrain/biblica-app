"""P5.11: the "Library sources" view: the owner's OneDrive library map, read only.

The map is `build/sources/onedrive_map.json` in the data root (written on the Mac by
tools/corpus/onedrive_map.py, shipped in the data release). `/api/sources?path=a/b&status=done`
returns one folder: its roll-ups, its sub-folders (roll-ups only) and its files (optionally
filtered by status, capped). Standard library only.
"""
from __future__ import annotations

import csv
import json
import threading
import unicodedata
from pathlib import Path

REL = Path("build") / "sources" / "onedrive_map.json"
BOOKS = Path("build") / "triage" / "books.csv"     # P8.26: book ids for a map made before they were in it
MAX_FILES = 2000

_lock = threading.Lock()
_cache: dict = {"key": None, "data": None}


def find(roots) -> Path | None:
    for r in roots:
        p = Path(r) / REL
        if p.is_file():
            return p
    return None


def load(p: Path) -> dict:
    st = p.stat()
    key = (str(p), st.st_mtime_ns, st.st_size)
    with _lock:
        if _cache["key"] != key:
            _cache["data"] = json.loads(p.read_text(encoding="utf-8"))
            _cache["key"] = key
        return _cache["data"]


def _ids(roots) -> dict[str, str]:
    """repo path (folder/file) -> book id from the triage table, when one of the roots has it."""
    for r in roots:
        p = Path(r) / BOOKS
        if p.is_file():
            st = p.stat()
            key = (str(p), st.st_mtime_ns)
            with _lock:
                if _cache.get("ids_key") != key:
                    with open(p, newline="", encoding="utf-8") as f:
                        _cache["ids"] = {unicodedata.normalize("NFC", f"{x['folder']}/{x['file']}"): x.get("book_id") or ""
                                         for x in csv.DictReader(f)}
                    _cache["ids_key"] = key
                return _cache["ids"]
    return {}


def book_id(f: list, ids: dict[str, str]) -> str:
    """The OCR queue's id of a map file: written by the map builder (7th field), else the triage table's."""
    if len(f) > 6 and f[6]:
        return f[6]
    return ids.get(f[5], "") if len(f) > 5 else ""


def index(roots) -> dict:
    """P8.26: every map file that is a book of the OCR queue: {id: [folder path, map status]}, and where
    each repo book folder lives, so the Nguồn sách tree can roll the always-on admin's OCR state into
    each OneDrive folder."""
    p = find(roots)
    if p is None:
        return {"available": False}
    data = load(p)
    ids = _ids(roots)
    out: dict[str, list] = {}

    def walk(d: dict, path: str) -> None:
        for f in d.get("files") or []:
            b = book_id(f, ids)
            if b and b not in out:
                out[b] = [path, f[3]]
        for c in d.get("dirs") or []:
            walk(c, f"{path}/{c['n']}" if path else c["n"])
    walk(data["tree"], "")
    return {"available": True, "survey_date": data.get("survey_date"), "linked": data.get("linked") or {}, "books": out}


def summary(d: dict) -> dict:
    return {"name": d["n"], "size": d["size"], "count": d["count"], "status": d["st"],
            "dirs": len(d.get("dirs") or []), "files": len(d.get("files") or [])}


def query(roots, q: dict) -> dict:
    if q.get("index"):
        return index(roots)
    p = find(roots)
    if p is None:
        return {"available": False, "note": "no library map in this data release"}
    data = load(p)
    ids = _ids(roots)
    node = data["tree"]
    crumbs = [node["n"]]
    path = [s for s in (q.get("path") or "").split("/") if s]
    for seg in path:
        nxt = next((c for c in node.get("dirs") or [] if c["n"] == seg), None)
        if nxt is None:
            raise FileNotFoundError(f"no folder {'/'.join(path)!r} in the library map")
        node = nxt
        crumbs.append(seg)
    want = q.get("status") or ""
    files = node.get("files") or []
    if want:
        files = [f for f in files if f[3] == want]
    total = len(files)
    out_files = [{"name": f[0], "size": f[1], "mtime": f[2], "status": f[3], "cloud": bool(f[4]),
                  **({"book": f[5]} if len(f) > 5 else {}), **({"id": b} if (b := book_id(f, ids)) else {})}
                 for f in files[:MAX_FILES]]
    dirs = [summary(c) for c in node.get("dirs") or []]
    if want:
        dirs = [d for d in dirs if d["status"].get(want)]
    return {"available": True, "generated": data.get("generated"), "survey_date": data.get("survey_date"),
            "run_id": data.get("run_id"), "statuses": data.get("statuses"), "site": data.get("site") or {}, "path": "/".join(path),
            "crumbs": crumbs, "node": summary(node), "dirs": dirs, "files": out_files,
            "files_total": total, "files_truncated": total > MAX_FILES}
