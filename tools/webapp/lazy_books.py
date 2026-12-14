"""Book JSON on demand (P8.33, decision 0147).

The data release no longer carries `build/books/*.json` (the page blocks with bboxes that only
the Reader's overlay reads; 5.9 GB raw, 1.23 GB zstd in release 2026.12.14.1). `publish.py`
writes each file as one zstd object `books/<sha[:2]>/<raw sha256>.json.zst` next to the
release's `shards/`, and lists it in the signed manifest's `books` (path, size, sha256, obj,
obj_size, obj_sha256, codec). The updater's sync checked that signature before it put the
manifest into the data folder, so the server trusts `<data>/manifest.json` and checks every
fetched object against it (sha256 of the object and of the JSON).

`LazyBooks.read(data_root, rel)` returns the bytes of `rel` (`build/books/<id>.json`):

  1. `<data>/<rel>` when it is there (the build station reads the checkout; a book package of
     P8.21 writes the plain JSON into the data folder; data releases before P8.33);
  2. `<data>/<rel>.zst` when it is there (a compressed copy);
  3. the manifest's record: the cache `<cache>/<raw sha256>.json.zst` (kept compressed,
     decompressed on read), else fetched once from the data source and cached.

Where: the cache is `<install>/data/books/` (the sync target's `books/`, shared by every data
version, so an unchanged book is not fetched again; `publish.sync` prunes it to the books of the
new and the previous manifest); BIBLICA_BOOKS_CACHE moves it. The source is the updater's
`data_source` in `<install>/install.json` (a synced folder, an https base URL, or a OneDrive
share link), found from BIBLICA_INSTALL_ROOT or from the data folder `<install>/data/versions/<v>`;
BIBLICA_BOOKS_SOURCE overrides it. A share link is never printed.

Failure (offline, timeout, bad hash): None, so the Reader shows the page without the block
overlay; logged once, tried again after RETRY_S. One fetch per book at a time; the others wait
for it and then read the cache.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
import oscompat as OSC  # noqa: E402

CACHE_NAME = "books"          # publish.BOOK_CACHE: <sync target>/books
TIMEOUT = 15.0                # seconds per request of an on-demand fetch
RETRY_S = 120.0               # a failed book is tried again after this
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), f"books: {msg}", file=sys.stderr, flush=True)


def is_share_link(loc: str) -> bool:
    """datasync.is_share_link (not imported: it pulls publish.py into the server)."""
    import pdf_source as PS
    return loc.startswith(("http://", "https://")) and ("/:f:/" in loc or PS.link_allowed(loc)
                                                      and "sharepoint" in loc.lower())


def _read_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class Fetcher:
    """Reads one object of the data folder: a folder, an http(s) base URL, or a share link."""

    def __init__(self, source: str, timeout: float = TIMEOUT):
        self.source = source
        self.timeout = timeout
        self.share = is_share_link(source)
        self.url = source.rstrip("/") if not self.share and re.match(r"https?://", source) else None
        self._sp = None
        self._lock = threading.Lock()

    def __call__(self, rel: str) -> bytes:
        if self.share:
            return self._share(rel)
        if self.url:
            with urllib.request.urlopen(f"{self.url}/{rel}", timeout=self.timeout) as r:
                return r.read()
        return (Path(self.source).expanduser() / rel).read_bytes()

    def _share(self, rel: str) -> bytes:
        import pdf_source as PS
        with self._lock:
            if self._sp is None:
                self._sp = PS.SharePointFolder(self.source, timeout=self.timeout)
            sp = self._sp
        if sp.s is None:
            sp.open()
        name = rel.rsplit("/", 1)[-1]
        f = PS.RemoteFile(rel=rel, name=name, size=0, server_url=f"{sp.root}/{rel}")
        r = sp.request(sp.download_url(f))
        if r.status_code != 200:            # the path as listed by SharePoint, then once more
            r.close()
            page = sp._folder_page(f"{sp.root}/{rel.rsplit('/', 1)[0]}")
            hit = [x for x in page.get("Files") or [] if x.get("Name") == name]
            if not hit:
                raise FileNotFoundError(f"{rel} is not in the shared folder")
            f = PS.RemoteFile(rel=rel, name=name, size=int(hit[0].get("Length") or 0),
                              server_url=hit[0].get("ServerRelativeUrl") or f.server_url)
            r = sp.request(sp.download_url(f))
            if r.status_code != 200:
                raise OSError(f"{rel}: HTTP {r.status_code}")
        return r.content


class LazyBooks:
    def __init__(self, fetcher_factory=None, timeout: float = TIMEOUT, retry_s: float = RETRY_S):
        self.factory = fetcher_factory or (lambda src: Fetcher(src, timeout))
        self.retry_s = retry_s
        self._lock = threading.Lock()
        self._book_locks: dict[str, threading.Lock] = {}
        self._failed: dict[str, float] = {}
        self._index: tuple[tuple, dict] | None = None
        self._fetchers: dict[str, object] = {}
        self.fetched = 0

    # ------------------------------------------------------------ places

    @staticmethod
    def install_root(data_root: Path) -> Path | None:
        v = os.environ.get("BIBLICA_INSTALL_ROOT")
        if v and (Path(v) / "install.json").is_file():
            return Path(v)
        if data_root.parent.name == "versions" and (data_root.parents[2] / "install.json").is_file():
            return data_root.parents[2]
        return None

    def source(self, data_root: Path) -> str | None:
        v = os.environ.get("BIBLICA_BOOKS_SOURCE")
        if v:
            return v
        root = self.install_root(data_root)
        return (_read_json(root / "install.json").get("data_source") or None) if root else None

    @staticmethod
    def cache_dir(data_root: Path) -> Path:
        v = os.environ.get("BIBLICA_BOOKS_CACHE")
        if v:
            return Path(v).expanduser()
        if data_root.parent.name == "versions":
            return data_root.parent.parent / CACHE_NAME
        return OSC.cache_root() / "biblica" / CACHE_NAME

    def index(self, data_root: Path) -> dict[str, dict]:
        """path -> book record of `<data>/manifest.json` (re-read when that file changes)."""
        p = data_root / "manifest.json"
        try:
            st = p.stat()
            key = (str(p), st.st_mtime_ns, st.st_size)
        except OSError:
            return {}
        with self._lock:
            if self._index and self._index[0] == key:
                return self._index[1]
        recs = {}
        for r in _read_json(p).get("books") or []:
            if isinstance(r, dict) and SHA_RE.match(str(r.get("sha256") or "")) and r.get("obj"):
                recs[r["path"]] = r
        with self._lock:
            self._index = (key, recs)
        return recs

    # ------------------------------------------------------------ read

    def read(self, data_root: Path, rel: str) -> bytes | None:
        p = data_root / rel
        try:
            if p.is_file():
                return p.read_bytes()
            z = p.with_name(p.name + ".zst")
            if z.is_file():
                return _unzstd(z.read_bytes(), None)
        except (OSError, ValueError) as e:
            log(f"{rel}: local copy unreadable ({type(e).__name__})")
            return None
        rec = self.index(data_root).get(rel)
        if not rec:
            return None
        cache = self.cache_dir(data_root) / f"{rec['sha256']}.json.zst"
        raw = self._cached(cache, rec)
        if raw is not None:
            return raw
        sha = rec["sha256"]
        with self._lock:
            lk = self._book_locks.setdefault(sha, threading.Lock())
            t = self._failed.get(sha)
            if t is not None and time.time() - t < self.retry_s:
                return None
        with lk:                                    # one fetch per book; the others wait for it
            raw = self._cached(cache, rec)
            if raw is not None:
                return raw
            with self._lock:
                t = self._failed.get(sha)
                if t is not None and time.time() - t < self.retry_s:
                    return None
            try:
                raw = self._fetch(data_root, rec, cache)
            except Exception as e:                  # noqa: BLE001 - any failure: no overlay, retry later
                with self._lock:
                    self._failed[sha] = time.time()
                log(f"{rel}: not fetched ({type(e).__name__}: {str(e)[:200]}); the Reader shows the "
                    f"page without blocks; tried again after {self.retry_s:.0f} s")
                return None
            with self._lock:
                self._failed.pop(sha, None)
            return raw

    def _cached(self, cache: Path, rec: dict) -> bytes | None:
        try:
            data = cache.read_bytes()
        except OSError:
            return None
        try:
            raw = _unzstd(data, rec["size"])
            if len(raw) == rec["size"] and hashlib.sha256(raw).hexdigest() == rec["sha256"]:
                return raw
        except Exception:                           # noqa: BLE001 - a damaged cache file is fetched again
            pass
        log(f"{cache.name}: cached copy damaged, fetching it again")
        try:
            cache.unlink()
        except OSError:
            pass
        return None

    def _fetch(self, data_root: Path, rec: dict, cache: Path) -> bytes:
        src = self.source(data_root)
        if not src:
            raise LookupError("no data source (install.json data_source)")
        with self._lock:
            f = self._fetchers.get(src)
            if f is None:
                f = self._fetchers[src] = self.factory(src)
        t0 = time.time()
        data = f(rec["obj"])
        if len(data) != rec.get("obj_size") or hashlib.sha256(data).hexdigest() != rec.get("obj_sha256"):
            raise ValueError(f"{rec['obj']}: sha256 or size does not match the manifest")
        raw = _unzstd(data, rec["size"])
        if len(raw) != rec["size"] or hashlib.sha256(raw).hexdigest() != rec["sha256"]:
            raise ValueError(f"{rec['path']}: content sha256 does not match the manifest")
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(f".{cache.name}.tmp-{os.getpid()}-{threading.get_ident()}")
        tmp.write_bytes(data)
        try:
            OSC.replace(tmp, cache)
        except OSError:                             # held by a reader (Windows): use it uncached
            tmp.unlink(missing_ok=True)
        self.fetched += 1
        log(f"{rec['path']}: fetched {len(data):,} bytes in {time.time() - t0:.1f} s")
        return raw


def _unzstd(data: bytes, size: int | None) -> bytes:
    import zstandard
    d = zstandard.ZstdDecompressor()
    if size is not None:
        return d.decompress(data, max_output_size=size)
    with d.stream_reader(data) as r:
        return r.read()
