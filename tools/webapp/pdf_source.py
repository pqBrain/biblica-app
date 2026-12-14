"""Reader PDFs from one OneDrive/SharePoint folder link (P8.3b, decision 0046).

The owner shares ONE folder as "Anyone with the link can view" and the user pastes that link
in the web UI's Settings. This module:

1. opens the link anonymously, as verified in decision 0046 ("Folder link verified"): a cookie
   jar, redirects to `.../onedrive.aspx?id=<server relative folder path>`, an anonymous
   `FedAuth` session cookie;
2. lists the folder and its subfolders with the SharePoint REST API
   (`_api/web/GetFolderByServerRelativePath(decodedurl='...')/Files` and `/Folders`, JSON
   odata=nometadata), re-opening the link on a 401 or 403;
3. matches the files to library books by relative path, then by file name, with the
   catalog's size as a check (and the book's sha256 after a whole download);
4. fetches a book only when the Reader opens it, with `_layouts/15/download.aspx?SourceUrl=`:
   the whole file below WHOLE_MAX bytes (cached on disk), HTTP Range above it, read in
   blocks into a sparse cache file that the render worker reads through pypdfium2.

Local book folders stay the first source; the folder link is the fallback, or is forced by the
setting `pdf_source_mode` = "remote" (tests). The link is a capability: it is stored only in
the local config file (outside the repo, mode 0600) and only `mask_link()` is ever logged.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, quote, urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # tools/
from oscompat import cache_root, open_binary_flags, pread, pwrite, replace as os_replace, ro_uri  # noqa: E402

WHOLE_MAX = 50 * 1000 * 1000          # bytes; above this a book is read with HTTP Range
BLOCK = 256 * 1024                    # Range block size of the sparse cache
MIN_FETCH = 8                         # blocks fetched at least per Range request (2 MB read-ahead: at
                                      # about 0.3 s per request and 10 MB/s, fewer requests win)
CACHE_CAP = 5 * 1000 ** 3             # LRU cap of the PDF cache, bytes
ALLOWED_SUFFIXES = (".sharepoint.com", ".sharepoint.us", ".sharepoint.de", ".sharepoint.cn")
MAX_DEPTH = 8                         # subfolder levels listed below the shared folder
LIST_TTL = 7 * 86400.0                # seconds a folder listing is reused (kept on disk)
# P5.12c: a listing that does not find every library book is made again sooner. New books
# arrive with a data release, after the listing was kept; a listing that stopped early ("every
# book found") never saw the folders the new books sit in (`03. Commentari` series volumes).
RELIST_INCOMPLETE = 600.0             # stopped early and books are missing: list again after this
RELIST_MISSING = 86400.0              # complete listing, books still missing: try again daily
LIST_WORKERS = 8                      # folders listed in parallel
FOLDER_HINTS = ("comment", "matte", "marc", "mark", "matt", "vangel", "gospel", "evang", "sinott")
UA = "Biblica-web/0.1"
THROTTLE_RETRIES = 6
_ACCEPT = {"Accept": "application/json;odata=nometadata"}


CONNECT_TIMEOUT = 10.0                # seconds; the read timeout is the caller's


def prefer_ipv4() -> None:
    """Connect to SharePoint over IPv4 (BIBLICA_PDF_IPV6=1 keeps IPv6).

    On the owner's network (2026-11-27) IPv6 to *.sharepoint.com is black-holed: curl -6 never
    connects, and urllib3, which tries addresses in order with no Happy Eyeballs, spent about
    75 s per IPv6 address (150 s) before IPv4 answered in 0.1 s. Browsers hide this, Python
    does not. SharePoint always has IPv4 addresses."""
    if os.environ.get("BIBLICA_PDF_IPV6") == "1":
        return
    import socket
    import urllib3.util.connection as uc
    uc.allowed_gai_family = lambda: socket.AF_INET


def log(*a) -> None:
    print(time.strftime("%H:%M:%S"), "[pdf-source]", *a, file=sys.stderr, flush=True)


def mask_link(link: str | None) -> str:
    """What may be logged or shown of the capability link: host and the last 4 characters."""
    if not link:
        return ""
    host = urlparse(link).hostname or "?"
    return f"{host}/…{link[-4:]}"


def default_config_path() -> Path:
    v = os.environ.get("BIBLICA_WEB_CONFIG")
    return Path(v).expanduser() if v else Path.home() / ".config" / "biblica" / "web.json"


def default_cache_dir() -> Path:
    v = os.environ.get("BIBLICA_PDF_CACHE")
    if v:
        return Path(v).expanduser()
    if sys.platform == "darwin" or os.name == "nt":
        return cache_root() / "biblica" / "pdf"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "biblica" / "pdf"


def extra_allowed_hosts() -> tuple[str, ...]:
    """Hosts besides SharePoint that a folder link may point at (tests and the fake server)."""
    return tuple(h.strip().lower() for h in (os.environ.get("BIBLICA_PDF_ALLOW_HOSTS") or "").split(",") if h.strip())


def link_allowed(link: str) -> bool:
    u = urlparse(link or "")
    host = (u.hostname or "").lower()
    if host in extra_allowed_hosts():
        return u.scheme in ("http", "https")
    return u.scheme == "https" and any(host.endswith(s) for s in ALLOWED_SUFFIXES)


# ---------------------------------------------------------------- config

class Config:
    """Local settings of the web UI: ~/.config/biblica/web.json (BIBLICA_WEB_CONFIG moves it).

    Keys: pdf_source_link (the folder link), pdf_source_mode ("auto": local folders first,
    the link as fallback; "remote": the link only; "local": the folders only),
    pdf_cache_gb (LRU cap)."""

    def __init__(self, path: Path | None = None):
        self.path = path or default_config_path()
        self._lock = threading.Lock()

    def load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, upd: dict) -> dict:
        with self._lock:
            d = self.load()
            for k, v in upd.items():
                if v is None:
                    d.pop(k, None)
                else:
                    d[k] = v
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2)
            os_replace(tmp, self.path)
            os.chmod(self.path, 0o600)
            return d


# ---------------------------------------------------------------- SharePoint folder

class AuthError(PermissionError):
    pass


@dataclass
class RemoteFile:
    rel: str                  # path below the shared folder, "/"-separated
    name: str
    size: int
    server_url: str           # server relative URL of the file
    etag: str = ""
    modified: str = ""


@dataclass
class Listing:
    files: list[RemoteFile]
    folders: int
    root: str
    seconds: float
    at: float = field(default_factory=time.time)
    complete: bool = True         # False: stopped once every library book was found
    listed: int = 0               # folders actually listed


class SharePointFolder:
    """An anonymous session on one shared folder (decision 0046)."""

    def __init__(self, link: str, timeout: float = 60.0, session_factory=None):
        if not link_allowed(link):
            raise ValueError("not a SharePoint/OneDrive folder link (https://<tenant>.sharepoint.com/…)")
        self.link = link
        self.timeout = timeout
        self._factory = session_factory
        self._lock = threading.Lock()
        self.s = None
        self.site = ""            # https://host/personal/user_x  or  https://host/sites/Name
        self.root = ""            # server relative path of the shared folder
        self.opens = 0
        self.throttled = 0

    def _session(self):
        if self._factory:
            return self._factory()
        import requests
        prefer_ipv4()
        s = requests.Session()
        s.headers["User-Agent"] = UA
        return s

    def open(self) -> None:
        """Open the link: follow its redirects with a fresh cookie jar until the one that points
        at `.../onedrive.aspx?id=<server relative path>`, without loading that page (on the
        owner's tenant the page took 121 s; the session cookie is already set by the 302).
        The site is the path's first two segments."""
        with self._lock:
            s = self._session()
            url, ids, code = self.link, [], 0
            for _ in range(8):
                r = s.get(url, allow_redirects=False, timeout=(CONNECT_TIMEOUT, self.timeout))
                code = r.status_code
                r.close()
                ids = parse_qs(urlparse(url).query).get("id") or []
                if ids and url != self.link:
                    break                     # the folder page: its id is all we need
                if code not in (301, 302, 303, 307, 308) or not r.headers.get("Location"):
                    break
                url = urljoin(url, r.headers["Location"])
                ids = parse_qs(urlparse(url).query).get("id") or []
                if ids:
                    break
            final = urlparse(url)
            if code in (401, 403) or not ids:
                raise AuthError(f"the folder link did not open anonymously (HTTP {code}); "
                                "share the folder as 'Anyone with the link can view'")
            root = ids[0].rstrip("/")
            parts = [p for p in root.split("/") if p]
            if len(parts) < 3:
                raise ValueError("unexpected folder path in the link's redirect")
            self.s = s
            self.root = root
            self.site = f"{final.scheme}://{final.netloc}/{parts[0]}/{parts[1]}"
            self.opens += 1
            log(f"opened {mask_link(self.link)} (open #{self.opens})")

    def check_folder(self) -> None:
        """Refuse a link that shares one file instead of a folder (a `/:b:/` PDF link opens
        anonymously too, but lists nothing and its parent folder answers 403)."""
        p = quote(self.root.replace("'", "''"), safe="/")
        r = self.request(f"{self.site}/_api/web/GetFileByServerRelativePath(decodedurl='{p}')?$select=Name",
                         headers=_ACCEPT)
        if r.status_code == 200:
            name = (r.json() or {}).get("Name") or self.root.rsplit("/", 1)[-1]
            raise ValueError(f"this link shares one file ({name}), not a folder: share the folder "
                             "that holds the PDFs (Share > Anyone with the link > Can view) and paste "
                             "that link (it has /:f:/ in it)")

    def request(self, url: str, headers: dict | None = None, stream: bool = False):
        """GET with the session cookie. On 401/403 re-open the link once and retry. On 429/503
        (SharePoint throttling, seen while listing the owner's folder tree) wait Retry-After
        (or 2, 4, 8… s, at most 60 s) and retry, up to THROTTLE_RETRIES times."""
        if self.s is None:
            self.open()
        reopened = False
        throttled = 0
        while True:
            r = self.s.get(url, headers=headers or {}, allow_redirects=True, stream=stream,
                           timeout=(CONNECT_TIMEOUT, self.timeout))
            if r.status_code in (429, 503) and throttled < THROTTLE_RETRIES:
                ra = r.headers.get("Retry-After") or ""
                wait = min(60.0, float(ra) if ra.isdigit() else 2.0 * 2 ** throttled)
                r.close()
                throttled += 1
                self.throttled += 1
                log(f"HTTP {r.status_code}: throttled, waiting {wait:.0f} s")
                time.sleep(wait)
                continue
            if r.status_code not in (401, 403):
                return r
            r.close()
            if reopened:
                raise AuthError(f"HTTP {r.status_code} after re-opening the folder link")
            log(f"HTTP {r.status_code}: re-opening the folder link")
            self.open()
            reopened = True

    def _api(self, path: str, what: str, select: str) -> list[dict]:
        p = quote(path.replace("'", "''"), safe="/")
        url = f"{self.site}/_api/web/GetFolderByServerRelativePath(decodedurl='{p}')/{what}?$select={select}"
        r = self.request(url, headers=_ACCEPT)
        if r.status_code != 200:
            raise RuntimeError(f"listing failed: HTTP {r.status_code}")
        return r.json().get("value") or []

    def _folder_page(self, path: str) -> dict:
        """One folder's files and subfolders in one request ($expand)."""
        p = quote(path.replace("'", "''"), safe="/")
        url = (f"{self.site}/_api/web/GetFolderByServerRelativePath(decodedurl='{p}')"
               "?$expand=Folders,Files&$select=Folders/Name,Folders/ServerRelativeUrl,"
               "Files/Name,Files/Length,Files/ServerRelativeUrl,Files/TimeLastModified")
        r = self.request(url, headers=_ACCEPT)
        if r.status_code != 200:
            raise RuntimeError(f"listing failed: HTTP {r.status_code}")
        return r.json()

    def list_tree(self, max_depth: int = MAX_DEPTH, stop=None, workers: int = LIST_WORKERS,
                  hints: tuple[str, ...] = FOLDER_HINTS, skip: tuple[str, ...] = ()) -> Listing:
        """List the shared folder and its subfolders, `workers` folders at a time, folders
        whose names look like commentary folders first. `stop(files)` is asked every 50
        folders; when it says True (every library book found) the walk ends early. Folders of
        the shared folder itself named in `skip` are not listed (P8.33: the data sync leaves
        out `books`, the on-demand book objects).

        The owner's BIBLICA folder (2026-11-27): 2,595 folders, 64,331 files, 56,321 PDFs;
        two requests per folder, one at a time, took 15.6 min."""
        import concurrent.futures as cf
        import heapq
        t = time.perf_counter()
        if self.s is None:
            self.open()
        if "/:f:/" not in self.link:
            self.check_folder()
        out: list[RemoteFile] = []
        folders = listed = 0
        seq = 0

        def score(path: str) -> int:
            name = unicodedata.normalize("NFKD", path.rsplit("/", 1)[-1].lower())
            return -sum(1 for h in hints if h in name)

        heap = [(0, 0, seq, self.root)]
        complete = True
        with cf.ThreadPoolExecutor(max(1, workers)) as pool:
            running: dict = {}
            while heap or running:
                while heap and len(running) < workers:
                    sc, depth, _, path = heapq.heappop(heap)
                    running[pool.submit(self._folder_page, path)] = (path, depth)
                done, _ = cf.wait(running, return_when=cf.FIRST_COMPLETED)
                for fut in done:
                    path, depth = running.pop(fut)
                    page = fut.result()
                    listed += 1
                    for f in page.get("Files") or []:
                        su = f.get("ServerRelativeUrl") or f"{path}/{f['Name']}"
                        rel = su[len(self.root):].lstrip("/") if su.startswith(self.root) else f["Name"]
                        out.append(RemoteFile(rel=rel, name=f["Name"], size=int(f.get("Length") or 0),
                                              server_url=su, modified=f.get("TimeLastModified") or ""))
                    if depth < max_depth:
                        for d in page.get("Folders") or []:
                            if depth == 0 and (d.get("Name") == "Forms" or d.get("Name") in skip):
                                continue          # the library's hidden form folder; `skip`
                            folders += 1
                            seq += 1
                            sub = d.get("ServerRelativeUrl") or f"{path}/{d['Name']}"
                            heapq.heappush(heap, (score(sub) + (score(path) if score(sub) == 0 else 0),
                                                  depth + 1, seq, sub))
                if stop is not None and heap and listed % 50 < len(done) and stop(out):
                    complete = False
                    for fut in running:
                        fut.cancel()
                    break
        return Listing(out, folders, self.root, round(time.perf_counter() - t, 2),
                       complete=complete, listed=listed)

    def download_url(self, f: RemoteFile) -> str:
        # A listing loaded from the disk cache (after a restart) leaves the folder unopened, so
        # the site is still unknown: open first, or the URL is relative (MissingSchema on the
        # first page.png of a book).
        if not self.site:
            self.open()
        return f"{self.site}/_layouts/15/download.aspx?SourceUrl={quote(f.server_url, safe='')}"

    def cookies(self) -> dict:
        return {} if self.s is None else {c.name: c.value for c in self.s.cookies}


# ---------------------------------------------------------------- matching

@dataclass
class BookRef:
    book_id: str
    source: str               # "Commentari - Marco/Author, Title (year).pdf"
    size_mb: float | None     # catalog size (MB = 10^6 bytes, one decimal)
    sha256: str | None


def catalog_sizes(db: Path) -> dict[str, float]:
    """sha256 -> size_mb from the catalog's `files` table (empty when there is no catalog)."""
    try:
        con = sqlite3.connect(ro_uri(db), uri=True)
        try:
            return {s: float(m) for s, m in con.execute("select sha256, size_mb from files") if m is not None}
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def size_ok(ref: BookRef, f: RemoteFile) -> bool:
    return ref.size_mb is None or abs(f.size / 1e6 - ref.size_mb) <= 0.051


def nfc(s: str) -> str:
    """Names compared in NFC: OneDrive keeps the form the uploader's system wrote (macOS
    often NFD), the catalog has NFC; 28 of 517 books (accented titles) missed without it."""
    return unicodedata.normalize("NFC", s)


def match(refs: list[BookRef], files: list[RemoteFile]) -> dict:
    """Match remote PDFs to books: relative path (also below extra top folders, or with the
    book folder itself shared), then a unique file name; the catalog size must agree. Names
    are compared in NFC. Linear in the number of files (the owner's tree has 56,000 PDFs)."""
    pdfs = [f for f in files if f.name.lower().endswith(".pdf")]
    by_rel: dict[str, RemoteFile] = {}
    by_tail: dict[str, list[RemoteFile]] = {}         # "folder/file.pdf" -> files ending so
    by_name: dict[str, list[RemoteFile]] = {}
    for f in pdfs:
        rel = nfc(f.rel)
        by_rel[rel] = f
        parts = rel.split("/")
        if len(parts) >= 2:
            by_tail.setdefault("/".join(parts[-2:]), []).append(f)
        by_name.setdefault(nfc(f.name), []).append(f)
    matched: dict[str, RemoteFile] = {}
    how: dict[str, str] = {}
    size_bad: list[str] = []
    for r in refs:
        src = nfc(r.source.replace("\\", "/"))
        name = src.rsplit("/", 1)[-1]
        cands = []
        if src in by_rel:
            cands.append(("path", by_rel[src]))
        tail = src.split("/", 1)[1] if "/" in src else src          # link is the book folder itself
        if tail in by_rel and tail != src:
            cands.append(("path", by_rel[tail]))
        if src.count("/") == 1:                                    # below extra top folders
            cands += [("path", f) for f in by_tail.get(src, [])]
        cands += [("name", f) for f in by_name.get(name, [])]
        seen = set()
        pick = None
        for kind, f in cands:
            if f.server_url in seen:
                continue
            seen.add(f.server_url)
            if size_ok(r, f):
                pick = (kind, f)
                break
        if pick:
            matched[r.book_id], how[r.book_id] = pick[1], pick[0]
        elif seen:
            size_bad.append(r.book_id)
    used = {f.server_url for f in matched.values()}
    return {
        "matched": matched,
        "how": how,
        "missing": [r.book_id for r in refs if r.book_id not in matched],
        "size_mismatch": size_bad,
        "unmatched": sorted(f.rel for f in pdfs if f.server_url not in used),
        "other_files": sum(1 for f in files if not f.name.lower().endswith(".pdf")),
    }


# ---------------------------------------------------------------- cache

class PdfCache:
    """Whole files `<book_id>.pdf`; Range books as a sparse `<book_id>.part` plus a block map
    `<book_id>.blocks` (one byte per BLOCK: 1 = present). LRU by mtime, capped in bytes."""

    def __init__(self, root: Path | None = None, cap: int = CACHE_CAP):
        self.root = root or default_cache_dir()
        self.cap = cap
        self._lock = threading.Lock()

    def whole(self, book_id: str) -> Path:
        return self.root / f"{book_id}.pdf"

    def part(self, book_id: str) -> tuple[Path, Path]:
        return self.root / f"{book_id}.part", self.root / f"{book_id}.blocks"

    def touch(self, p: Path) -> None:
        with _suppress():
            os.utime(p)

    def ensure_part(self, book_id: str, size: int) -> tuple[Path, Path]:
        part, blocks = self.part(book_id)
        self.root.mkdir(parents=True, exist_ok=True)
        n = (size + BLOCK - 1) // BLOCK
        with self._lock:
            if not part.exists() or part.stat().st_size != size or not blocks.exists() or blocks.stat().st_size != n:
                with open(part, "wb") as f:
                    f.truncate(size)              # sparse on APFS and ext4
                blocks.write_bytes(b"\0" * n)
        return part, blocks

    def part_complete(self, book_id: str) -> bool:
        _, blocks = self.part(book_id)
        try:
            return b"\0" not in blocks.read_bytes()
        except OSError:
            return False

    def promote(self, book_id: str, sha256: str | None) -> bool:
        """A fully read Range book becomes a whole cached file (sha256 checked)."""
        part, blocks = self.part(book_id)
        if sha256 and file_sha256(part) != sha256:
            log(f"{book_id}: sha256 differs after Range download; dropping the cache")
            for p in (part, blocks):
                with _suppress():
                    p.unlink()
            return False
        os_replace(part, self.whole(book_id))
        with _suppress():
            blocks.unlink()
        return True

    def disk_bytes(self, p: Path) -> int:
        st = p.stat()
        return getattr(st, "st_blocks", 0) * 512 or st.st_size

    def usage(self) -> dict:
        files = [p for p in self.root.glob("*") if p.suffix in (".pdf", ".part", ".blocks")] if self.root.exists() else []
        return {"dir": str(self.root), "bytes": sum(self.disk_bytes(p) for p in files),
                "books": len({p.stem for p in files if p.suffix in (".pdf", ".part")}), "cap_bytes": self.cap}

    def evict(self, keep: set[str] = frozenset()) -> int:
        """Remove least recently used books until the cache is under its cap."""
        with self._lock:
            if not self.root.exists():
                return 0
            groups: dict[str, list[Path]] = {}
            for p in self.root.glob("*"):
                if p.suffix in (".pdf", ".part", ".blocks"):
                    groups.setdefault(p.stem, []).append(p)
            total = sum(self.disk_bytes(p) for ps in groups.values() for p in ps)
            order = sorted(groups, key=lambda k: max(p.stat().st_mtime for p in groups[k]))
            gone = 0
            for k in order:
                if total <= self.cap:
                    break
                if k in keep:
                    continue
                for p in groups[k]:
                    total -= self.disk_bytes(p)
                    with _suppress():
                        p.unlink()
                gone += 1
            return gone


class _suppress:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return exc[0] is not None and issubclass(exc[0], OSError)


def file_sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- Range reads (render worker)

class RangeBlockFile:
    """A seekable, read-only file over HTTP Range, backed by a sparse cache file and a block
    map, so a page read twice (or by the other worker) is fetched once. pypdfium2 reads it
    through readinto/seek/tell. Raises AuthError on 401/403 (the server re-opens the link)."""

    def __init__(self, url: str, cookies: dict, size: int, part: str, blocks: str,
                 session=None, timeout: float = 60.0):
        self.url, self.size, self.pos = url, size, 0
        self.part, self.blocks = part, blocks
        self.timeout = timeout
        self.requests = 0
        self.fetched = 0
        self.error: Exception | None = None   # first fetch error (pdfium only sees a failed read)
        self.raise_errors = True              # False while pdfium reads (render_worker)
        if session is None:
            import requests
            prefer_ipv4()
            session = requests.Session()
            session.headers["User-Agent"] = UA
            for k, v in cookies.items():
                session.cookies.set(k, v)
        self.s = session
        self.fd = os.open(part, os.O_RDWR | open_binary_flags())
        self.bfd = os.open(blocks, os.O_RDWR | open_binary_flags())
        self.n = (size + BLOCK - 1) // BLOCK

    def close(self) -> None:
        for fd in (self.fd, self.bfd):
            with _suppress():
                os.close(fd)

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def _have(self, i: int) -> bool:
        return pread(self.bfd, 1, i) == b"\1"

    def _fetch(self, a: int, b: int) -> None:
        """Fetch blocks a..b (inclusive) in one request, extended to MIN_FETCH blocks."""
        b = min(self.n - 1, max(b, a + MIN_FETCH - 1))
        while b > a and self._have(b):
            b -= 1
        lo, hi = a * BLOCK, min(self.size, (b + 1) * BLOCK) - 1
        r = self.s.get(self.url, headers={"Range": f"bytes={lo}-{hi}"}, allow_redirects=True,
                       timeout=(CONNECT_TIMEOUT, self.timeout))
        if r.status_code in (401, 403):
            raise AuthError(f"HTTP {r.status_code}")
        if r.status_code == 200:          # Range ignored: the body is the whole file
            data = r.content[lo:hi + 1]
        elif r.status_code == 206:
            m = re.match(r"bytes (\d+)-(\d+)/", r.headers.get("Content-Range") or "")
            if not m or int(m.group(1)) != lo:
                raise IOError(f"unexpected Content-Range {r.headers.get('Content-Range')!r}")
            data = r.content
        else:
            raise IOError(f"HTTP {r.status_code} on a Range request")
        if len(data) != hi - lo + 1:
            raise IOError(f"short Range reply: {len(data)} of {hi - lo + 1} bytes")
        pwrite(self.fd, data, lo)
        pwrite(self.bfd, b"\1" * (b - a + 1), a)
        self.requests += 1
        self.fetched += len(data)

    def readinto(self, buf) -> int:
        n = min(len(buf), self.size - self.pos)
        if n <= 0:
            return 0
        first, last = self.pos // BLOCK, (self.pos + n - 1) // BLOCK
        i = first
        while i <= last:
            if self._have(i):
                i += 1
                continue
            j = i
            while j + 1 <= last and not self._have(j + 1):
                j += 1
            try:
                self._fetch(i, j)
            except Exception as e:  # noqa: BLE001  re-raised by the worker after pdfium fails
                self.error = self.error or e
                if self.raise_errors:
                    raise
                return 0                  # inside pdfium's read callback: a failed read
            i = j + 1
        data = pread(self.fd, n, self.pos)
        buf[:len(data)] = data
        self.pos += len(data)
        return len(data)

    def read(self, n: int = -1) -> bytes:
        n = self.size - self.pos if n is None or n < 0 else n
        b = bytearray(n)
        k = self.readinto(b)
        return bytes(b[:k])


# ---------------------------------------------------------------- the source used by the server

class PdfSource:
    """Where the Reader's PDF comes from: local folder, cache, or the folder link."""

    def __init__(self, config: Config | None = None, cache: PdfCache | None = None,
                 refs=None, local_disabled: bool | None = None, session_factory=None):
        self.config = config or Config()
        cfg = self.config.load()
        cap = int(float(cfg.get("pdf_cache_gb") or 0) * 1000 ** 3) or CACHE_CAP
        self.cache = cache or PdfCache(cap=cap)
        self._refs = refs                         # callable -> list[BookRef]
        self.local_disabled = (os.environ.get("BIBLICA_NO_LOCAL_PDFS") == "1"
                               if local_disabled is None else local_disabled)
        self._factory = session_factory
        self._lock = threading.Lock()
        self.folder: SharePointFolder | None = None
        self.listing: Listing | None = None
        self.matched: dict | None = None
        self._refs_key: int | None = None         # the library books `matched` was made for
        self.downloads: dict[str, dict] = {}      # book_id -> {done, total, error, t0}
        self.last_error = ""

    # settings
    def link(self) -> str:
        return str(self.config.load().get("pdf_source_link") or "")

    def mode(self) -> str:
        m = self.config.load().get("pdf_source_mode") or "auto"
        return m if m in ("auto", "remote", "local") else "auto"

    def use_local(self) -> bool:
        return not self.local_disabled and self.mode() != "remote"

    def use_remote(self) -> bool:
        return bool(self.link()) and self.mode() != "local"

    def reset(self) -> None:
        with self._lock:
            self.folder, self.listing, self.matched, self._refs_key = None, None, None, None

    def _folder(self, link: str | None = None) -> SharePointFolder:
        link = link or self.link()
        if self.folder is None or self.folder.link != link:
            self.folder = SharePointFolder(link, session_factory=self._factory)
        return self.folder

    def _listing_path(self, link: str) -> Path:
        return self.cache.root / f"listing-{hashlib.sha256(link.encode()).hexdigest()[:16]}.json"

    def _save_listing(self, link: str, l: Listing) -> None:
        try:
            self.cache.root.mkdir(parents=True, exist_ok=True)
            p = self._listing_path(link)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"root": l.root, "folders": l.folders, "seconds": l.seconds,
                                       "at": l.at, "complete": l.complete, "listed": l.listed,
                                       "files": [[f.rel, f.name, f.size, f.server_url] for f in l.files]}))
            os_replace(tmp, p)
        except OSError as e:
            log(f"listing not saved: {e}")

    def _load_listing(self, link: str) -> Listing | None:
        try:
            d = json.loads(self._listing_path(link).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if time.time() - float(d.get("at") or 0) > LIST_TTL:
            return None
        files = [RemoteFile(rel=r, name=n, size=int(z), server_url=u) for r, n, z, u in d["files"]]
        return Listing(files, int(d["folders"]), d["root"], float(d["seconds"]), float(d["at"]),
                       bool(d.get("complete", True)), int(d.get("listed") or 0))

    def _walk(self, folder: SharePointFolder, full: bool = False) -> tuple[Listing, dict]:
        refs = list(self._refs()) if self._refs else []
        want = len(refs)

        def stop(files):
            return want > 0 and len(match(refs, files)["matched"]) >= want

        listing = folder.list_tree(stop=None if full else stop)
        return listing, match(refs, listing.files)

    @staticmethod
    def _stale(l: Listing, m: dict) -> bool:
        """P5.12c: books of the library are missing and the listing is old enough to try again."""
        if not m["missing"]:
            return False
        return time.time() - l.at > (RELIST_MISSING if l.complete else RELIST_INCOMPLETE)

    def refresh(self, link: str | None = None, force: bool = False) -> dict:
        """List the folder and match it to the library. The listing is kept in memory and on
        disk (the cache folder, file names only, not the link) for LIST_TTL; `force` lists
        again. The walk stops once every library book is found."""
        with self._lock:
            link = link or self.link()
            if not link:
                raise ValueError("no PDF folder link set")
            refs = list(self._refs()) if self._refs else []
            key = hash(tuple((r.book_id, r.source, r.size_mb) for r in refs))
            if (not force and self.listing and self.folder and self.folder.link == link
                    and time.time() - self.listing.at < LIST_TTL):
                if key != self._refs_key:                            # new books since the last call
                    self.matched, self._refs_key = match(refs, self.listing.files), key
                if not self._stale(self.listing, self.matched):
                    return self.matched
                force = True                                         # P5.12c: list again
            folder = self._folder(link)
            listing = None if force else self._load_listing(link)
            if listing is not None:
                m = match(refs, listing.files)
                if not self._stale(listing, m):
                    self.listing, self.matched, self._refs_key = listing, m, key
                    return m
            try:
                listing, m = self._walk(folder)
            except Exception as e:  # noqa: BLE001  keep the older listing when listing again fails
                old = self.listing or listing
                if old is None:
                    raise
                log(f"listing again failed, the older listing stays: {type(e).__name__}: {e}")
                old.at = time.time()                                 # try again later, not on every call
                self.listing, self.matched, self._refs_key = old, match(refs, old.files), key
                return self.matched
            self._save_listing(link, listing)
            self.listing, self.matched, self._refs_key = listing, m, key
            log(f"listed {mask_link(link)}: {len(listing.files)} files, {listing.listed} folders listed "
                f"of {listing.folders + 1} seen{'' if listing.complete else ' (stopped: every book found)'}, "
                f"{len(m['matched'])} matched, {len(m['missing'])} missing ({listing.seconds} s)")
            return m

    def summary(self, m: dict | None = None, l: Listing | None = None) -> dict:
        m, l = m or self.matched, l or self.listing
        if not m or not l:
            return {}
        return {"files": len(l.files), "folders": l.folders, "pdfs": len(l.files) - m["other_files"],
                "matched": len(m["matched"]), "missing": len(m["missing"]),
                "unmatched": len(m["unmatched"]), "size_mismatch": len(m["size_mismatch"]),
                "by_name": sum(1 for v in m["how"].values() if v == "name"),
                "unmatched_sample": m["unmatched"][:10], "list_s": l.seconds,
                "complete": l.complete, "listed": l.listed,
                "listed_at": time.strftime("%Y-%m-%d %H:%M", time.localtime(l.at))}

    def test(self, link: str) -> dict:
        """Settings > Test: open and list a link without saving it (the walk stops once every
        library book is found). When it is the saved link, the listing is kept for the Reader."""
        folder = SharePointFolder(link, session_factory=self._factory)
        listing, m = self._walk(folder)
        self._save_listing(link, listing)      # reused by the Reader once the link is saved
        if link == self.link():
            with self._lock:
                self.folder, self.listing, self.matched, self._refs_key = folder, listing, m, None
                self.last_error = ""
        log(f"test {mask_link(link)}: {len(listing.files)} files, {len(m['matched'])} matched "
            f"({listing.seconds} s)")
        return self.summary(m, listing)

    def remote_file(self, book_id: str) -> RemoteFile | None:
        if not self.use_remote():
            return None
        try:
            m = self.refresh()
        except Exception as e:  # noqa: BLE001  shown in Settings
            self.last_error = f"{type(e).__name__}: {e}"
            log(f"listing failed: {self.last_error}")
            return None
        return m["matched"].get(book_id)

    # per book
    def state(self, book_id: str, local: Path | None) -> dict:
        """Where this book's PDF is now: local, cached, downloading, range, remote, or none."""
        if local is not None and self.use_local():
            return {"state": "local"}
        w = self.cache.whole(book_id)
        if w.exists() and self.use_remote():
            return {"state": "cached", "bytes": w.stat().st_size}
        d = self.downloads.get(book_id)
        if d and not d.get("error") and not d.get("finished"):
            return {"state": "downloading", "done": d["done"], "total": d["total"]}
        f = self.remote_file(book_id)
        if f is None:
            out = {"state": "none"}
            if d and d.get("error"):
                out["error"] = d["error"]
            return out
        out = {"state": "range" if f.size > WHOLE_MAX else "remote", "total": f.size}
        if d and d.get("error"):
            out["error"] = d["error"]
        return out

    def prepare(self, book_id: str, sha256: str | None) -> dict:
        """Start the whole-file download of a remote book below WHOLE_MAX (in the background)."""
        st = self.state(book_id, None)
        if st["state"] != "remote":
            return st
        with self._lock:
            d = self.downloads.get(book_id)
            if d and not d.get("error") and not d.get("finished"):
                return {"state": "downloading", "done": d["done"], "total": d["total"]}
            f = self.matched["matched"][book_id]
            self.downloads[book_id] = d = {"done": 0, "total": f.size, "t0": time.time()}
        threading.Thread(target=self._download, args=(book_id, f, sha256, d), daemon=True).start()
        return {"state": "downloading", "done": 0, "total": f.size}

    def download_whole(self, book_id: str, sha256: str | None) -> dict:
        """Download a remote book whole, whatever its size (the --pdf-source-test timing)."""
        f = self.remote_file(book_id)
        if f is None:
            raise FileNotFoundError(f"{book_id}: not in the shared folder")
        d = {"done": 0, "total": f.size, "t0": time.time()}
        self.downloads[book_id] = d
        self._download(book_id, f, sha256, d)
        if d.get("error"):
            raise RuntimeError(d["error"])
        return d

    def _download(self, book_id: str, f: RemoteFile, sha256: str | None, d: dict) -> None:
        tmp = self.cache.root / f"{book_id}.pdf.tmp"
        try:
            self.cache.root.mkdir(parents=True, exist_ok=True)
            folder = self._folder()
            r = folder.request(folder.download_url(f), stream=True)
            if r.status_code == 404:
                self.forget_listing()
                raise IOError("the file is no longer at its place in the shared folder; "
                              "the folder will be listed again on the next try")
            if r.status_code != 200:
                raise IOError(f"download failed: HTTP {r.status_code}")
            h = hashlib.sha256()
            with open(tmp, "wb") as out:
                for chunk in r.iter_content(1 << 16):
                    out.write(chunk)
                    h.update(chunk)
                    d["done"] += len(chunk)
            r.close()
            if d["done"] != f.size:
                raise IOError(f"short download: {d['done']} of {f.size} bytes")
            if sha256 and h.hexdigest() != sha256:
                raise IOError("the downloaded file's sha256 differs from the library's: a different "
                              "edition or a changed file in the shared folder")
            os_replace(tmp, self.cache.whole(book_id))
            d["seconds"] = round(time.time() - d["t0"], 2)
            log(f"{book_id}: downloaded {f.size:,} bytes in {d['seconds']} s")
            self.cache.evict(keep={book_id})
        except Exception as e:  # noqa: BLE001  reported to the Reader
            d["error"] = f"{type(e).__name__}: {e}"
            log(f"{book_id}: {d['error']}")
            with _suppress():
                tmp.unlink()
        finally:
            d["finished"] = True

    def wait(self, book_id: str, timeout: float = 120.0) -> None:
        t = time.time() + timeout
        while time.time() < t:
            d = self.downloads.get(book_id)
            if not d or d.get("finished"):
                return
            time.sleep(0.05)

    def range_spec(self, book_id: str) -> dict | None:
        """What the render worker needs to read a big remote book over Range."""
        f = self.remote_file(book_id)
        if f is None:
            return None
        folder = self._folder()
        if folder.s is None:
            folder.open()
        part, blocks = self.cache.ensure_part(book_id, f.size)
        self.cache.touch(part)
        return {"url": folder.download_url(f), "cookies": folder.cookies(), "size": f.size,
                "part": str(part), "blocks": str(blocks)}

    def forget_listing(self) -> None:
        with self._lock:
            if self.listing is not None:
                self.listing.at = 0.0
        link = self.link()
        if link:
            with _suppress():
                self._listing_path(link).unlink()

    def rematch(self) -> None:
        """Match the kept folder listing to the library again (after a data reload, P8.5a)."""
        with self._lock:
            if self.listing is not None:
                self.matched = match(list(self._refs()) if self._refs else [], self.listing.files)

    def reopen(self) -> None:
        self._folder().open()

    def after_range(self, book_id: str, sha256: str | None) -> None:
        if self.cache.part_complete(book_id):
            self.cache.promote(book_id, sha256)
        self.cache.evict(keep={book_id})
