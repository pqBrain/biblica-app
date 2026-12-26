# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "numpy>=1.26",
#   "sqlite-vec>=0.1.6",
#   "torch>=2.3",
#   "transformers>=4.44",
#   "citeproc-py>=0.6",
#   "citeproc-py-styles>=0.1",
#   "pybtex>=0.24",
#   "jsonschema>=4",
#   "pypdfium2>=4.30",
#   "pillow>=10",
#   "requests>=2.31",
#   "anthropic>=2.14,<3",
#   "python-docx>=1.1",
#   "openpyxl>=3.1",
#   "python-pptx>=1.0",
#   "fpdf2>=2.8",
#   "zstandard>=0.22",
# ]
# ///
"""Biblica web UI v0 (P8.3a, decisions 0026, 0027, 0041): search, read, cite, verse workspace.

    uv run tools/webapp/server.py            # then open http://127.0.0.1:8770
    uv run tools/webapp/server.py --port 8771 --no-preload

One process keeps bge-m3, the reranker and the SQLite connections warm. The JSON API is a thin
layer over the MCP tool functions in tools/biblica_mcp.py (search, read, passage_map,
bible_text, cite), imported read-only, so the web UI and Claude Desktop see the same results.
The front end is static files in tools/webapp/static/ (plain HTML, CSS and JS, no build step),
so the Electron app (P8.3) can load the same folder.

Access (decision 0041): binds 127.0.0.1 only; a non-loopback host is refused. Config from the
environment (or flags): BIBLICA_WEB_HOST (default 127.0.0.1), BIBLICA_WEB_PORT (8770),
BIBLICA_WEB_TOKEN (off by default; when set every /api call needs the header
`X-Biblica-Token`, or open the page once with `?token=…`, which sets a cookie).
PDFs are served only for books in the library: from the two book folders, else (P8.3b,
decision 0047) from one shared OneDrive/SharePoint folder link set in Settings (pdf_source.py).
`--pdf-source-test <link>` checks such a link and exits.
Public mode (P8.3c, Cloudflare tunnel; off unless `--public-host` is given): also accept that
Host, still bound to 127.0.0.1. Decision 0051 (supersedes the key gate of 0050): the public site
is open, with no key; Host check, CSP, X-Frame-Options, HSTS, no-store, Origin checks on POST and
request size limits stay, and Settings stay local (403 through the tunnel). `--require-key` (or
`"require_key": true` in web.json) puts the old key gate back: the access key (>= 32
characters) via the /login page (HttpOnly, Secure, SameSite=Strict cookie), failed logins
rate limited. See tools/tunnel.sh and docs/webapp.md, "Use outside this Mac".

API (all GET, JSON unless noted)
    /api/status                         library, index and model state; `chat`: provider,
                                        ready, cli_logged_in (claude auth status, 60 s cache), note
    /api/search?q=&mode=&gospel=&lang=&author=&xauthor=&xbook=&year_from=&year_to=&genre=&where=&k=&lemma=0|1
                                        mode auto|hybrid|semantic|rg|rerank; where = comma list
                                        of body,footnote,scripture,heading,back
    /api/read?book=&pdf=|printed=|line=&hl=
                                        one page: markdown, flags, neighbours, blocks with bbox
    /api/page.png?book=&pdf=&w=         the original PDF page as an image (rendered in a worker
                                        process, so a bad PDF cannot crash the server)
    /api/pdf?book=                      the source PDF (application/pdf; a big remote book is
                                        proxied with Range)
    /api/pdf_state?book=                where the book's PDF is (local, cached, downloading with
                                        progress, range, none); starts the download of a remote
                                        book below 50 MB (P8.3b)
    /api/settings                       PDF source settings (the folder link is shown masked)
    POST /api/settings                  {link, mode, cache_gb}: save to ~/.config/biblica/web.json
    POST /api/settings/test             {link}: list the folder and match it, nothing saved
    /api/cite?book=&printed=&pdf=&style=  full and short notes and bibliography (tools/cite.py),
                                        style chicago (default) or biblicum
    /api/passage_map?ref=               books that discuss a verse range
    /api/visual?ref= | ?map=1           places, cross references, parallels of a passage; the base map
    /api/bible_text?ref=&versions=      the open Bible texts side by side
    /api/bible_chapter?book=&ch=&versions=&num=   a chapter in parallel, verses matched (P8.36)
    /api/book?book=                     front matter of one book
    /api/citations?author=|book=&direction=cited_by|cites|work=|ref=&limit=
                                        citation graph (P7.1, MCP citations): who cites a
                                        scholar, a work or a book; what a book cites; the works
                                        cited most on a verse range
    /api/compare?ref=&books=a,b[,c,d]&pin=book:chunk
                                        the passages of 2-4 books on a range, side by side
    /api/positions?claim=&ref=&k_authors=
                                        one best passage per author (MCP positions, P8.1b)
    /api/word?w=&k=&gospel=&lang=       Greek or Hebrew word study (P7.3, MCP word_study):
                                        lemma, gloss, corpus forms with counts, top passages
    POST /api/chat                      Ask chatbot (P8.3d, chat.py): {message, conversation} ->
                                        Server-Sent Events from `claude -p` with only the
                                        Biblica MCP tools; /api/chat/stop, /api/chat/info;
                                        GET /api/chat/stream?turn=&after= resumes a kept turn
                                        (P8.3i), /api/chat/turns?conversation=
    GET  /api/update                    the updater's status.json (P8.5e) with the versions
    POST /api/report                    an error report (JSON) appended to
                                        feedback/user-reports.jsonl (feature 12)
    GET  /api/me                        {email, role, beta, enforce, local} (P8.16, access.py): the
                                        role is "admin" with the switch off (today's open site)
Roles (P8.16, decision 0113): web.json `access.enforce` (off by default). On, every request needs the
Cloudflare Access JWT (or comes from this computer) and a reader gets 403 on /api/sources,
/api/pipeline, /api/settings, /api/update, POST /api/settings[/test], /api/update/check,
/api/_reload and everything under /admin and /api/admin (access.ADMIN_GET, ADMIN_POST).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
from concurrent.futures.process import BrokenProcessPool
import contextlib
import http.cookies
import io
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import unicodedata
from collections import OrderedDict
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import biblica_mcp as M  # noqa: E402
import bible_align as BA  # noqa: E402  (P8.36: the Bible page)
import visual as VIS  # noqa: E402  (the visuals of the Verse workspace)
import media as MEDIA  # noqa: E402  (their satellite tiles and photos, P8.68)
import libsearch as LS  # noqa: E402
import semsearch as S  # noqa: E402
import oscompat as OSC  # noqa: E402  (P8.5a: Windows, macOS, Linux)
import gospel_folders as GF  # noqa: E402  (P5.9: the one folder -> Gospel map)
from oscompat import ro_uri  # noqa: E402

sys.path.insert(0, str(HERE))
import render_worker  # noqa: E402
import sources as SRC  # noqa: E402  (P5.11 Library sources view)
import pipeline_feed as PIPE  # noqa: E402  (P4.40 live OCR pipeline status)
import pdf_source as PS  # noqa: E402
import lazy_books as LB  # noqa: E402  (P8.33 book JSON fetched on demand)
import chat as CHAT  # noqa: E402  (P8.3d Ask chatbot: chat.py)
import mcp_app as MA  # noqa: E402  (the page view in the chat, decision 0164)
import mcp_extra as MX  # noqa: E402  (the MCP-only tools, decision 0164)
import admin as ADMIN  # noqa: E402  (P8.3l /admin: providers, keys, logs, history)
import access as ACCESS  # noqa: E402  (P8.16 roles: Cloudflare Access JWT, admin / reader; off by default)
import applog  # noqa: E402  (P8.3l structured logs)
import mcp_http as MCP  # noqa: E402
from turns import TurnLock  # noqa: E402
from providers import tools as TOOLS  # noqa: E402

STATIC = HERE / "static"
BOOK_DIRS = GF.ALL   # P5.9: tools/gospel_folders.py (P5.12: multi-Gospel folders too)
MODES = ("hybrid", "semantic", "rg", "rerank")
WHERE_ALL = ("body", "footnote", "scripture", "heading", "back")
WHERE_ROUNDS = 4                    # searches at most for one page of results kept by `where`
WHERE_SECONDS = 2.0                 # past this, a page with something to show is not filled further
KIND_OF_MARKER = {
    "footnote": "footnote", "scripture_quote": "scripture", "pericope_heading": "heading",
    "heading": "heading", "bibliography": "back", "index": "back", "toc": "back",
}
GREEK_RX = re.compile(r"[Ͱ-Ͽἀ-῿]")
HEBREW_RX = re.compile(r"[֐-׿]")
PAGE_CACHE = 64                     # rendered PNGs kept in memory
BOOK_JSON_CACHE = 6


def log(*a) -> None:
    print(time.strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


def iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def app_version() -> str:
    """The app version: the VERSION file of a release (P8.5b), else the newest release tag of the
    exported app repo (a build on the build station shows the release it was shipped as), else "dev".
    Never a git hash: the users are not technical (owner, 2026-12-07)."""
    v = ROOT / "VERSION"
    try:
        s = v.read_text(encoding="utf-8").strip()
        if s:
            return s
    except OSError:
        pass
    import subprocess
    try:
        app = Path(os.environ.get("BIBLICA_APP_REPO") or ROOT / "build" / "app-repo")
        out = subprocess.run(["git", "-C", str(app), "describe", "--tags", "--abbrev=0"],
                             capture_output=True, text=True, timeout=5)
        tag = out.stdout.strip() if out.returncode == 0 else ""
        if re.fullmatch(r"v?\d+(\.\d+)*", tag):
            return tag.lstrip("v")
    except (OSError, subprocess.SubprocessError):
        pass
    return "dev"


APP_VERSION = app_version()

DATA_RELEASE_RE = re.compile(r"\d{4}\.\d{2}\.\d{2}\.\d+")


def data_release(dv: str | None) -> str | None:
    """The data release name (YYYY.MM.DD.N, owner 2026-12-07: dated, easy to follow) for the
    status popover. On the PC it is the manifest's `data_version`. On the build station there is
    no manifest: the newest publish report (`build/P8.5c/publish-<v>.json`, publish.py) names the
    release when it was written after the live index, i.e. it holds this index. Else None."""
    if dv and DATA_RELEASE_RE.fullmatch(dv):
        return dv
    work = Path(os.environ.get("BIBLICA_PUBLISH_WORK") or ROOT / "build" / "P8.5c")
    try:
        reps = [p for p in work.glob("publish-*.json")
                if DATA_RELEASE_RE.fullmatch(p.stem[len("publish-"):])]
        if not reps:
            return None
        key = lambda p: tuple(int(x) for x in p.stem[len("publish-"):].split("."))  # noqa: E731
        last = max(reps, key=key)
        if last.stat().st_mtime >= M.index_db().stat().st_mtime:
            return last.stem[len("publish-"):]
    except (OSError, ValueError):
        pass
    return None
UPDATE_MIN_GAP_S = 60.0              # a second "check for updates" within this is not recorded


def update_dir() -> Path:
    """Where the update request is recorded and P8.5e's updater writes its status.json."""
    v = os.environ.get("BIBLICA_UPDATE_DIR")
    return Path(v).expanduser() if v else OSC.cache_root() / "biblica" / "update"


# ---------------------------------------------------------------- helpers over the library

def book_meta(b: M.Book) -> dict:
    m = b.meta
    out = b.brief()
    for k in ("gospel", "series", "series_number", "publisher", "place", "edition", "pages",
              "printed_pages", "pipeline", "quality", "needs_review_pages",
              "metadata_confidence", "kind", "source_kind"):
        if m.get(k) not in (None, "", []):
            out[k] = m[k]
    out["has_pdf"] = has_pdf(b)
    return out


def has_pdf(b: M.Book) -> bool:
    """A page image can be shown: the PDF is in a local book folder or (P8.3b) in the shared
    folder (optimistic until the folder has been listed)."""
    if not str(b.meta.get("source") or "").lower().endswith(".pdf"):
        return False
    if SOURCE.use_local() and pdf_path(b) is not None:
        return True
    if SOURCE.use_remote():
        m = SOURCE.matched
        return m is None or b.book_id in m["matched"]
    return False


def local_pdf(b: M.Book) -> Path | None:
    return pdf_path(b) if SOURCE.use_local() else None


def library_refs() -> list[PS.BookRef]:
    """Library books with a source PDF, for matching the shared folder (P8.3b)."""
    sizes = PS.catalog_sizes(M.catalog_db())
    out = []
    for b in M.books().values():
        src = str(b.meta.get("source") or "")
        if src.lower().endswith(".pdf"):
            sha = b.meta.get("sha256") or None
            out.append(PS.BookRef(b.book_id, src, sizes.get(sha) if sha else None, sha))
    return out


SOURCE = PS.PdfSource(refs=library_refs)


def pdf_roots() -> list[Path]:
    """Where the book folders are looked for: the checkout, the data root (P8.5a), then each
    folder of BIBLICA_PDF_ROOTS (P8.5r, os.pathsep-separated; the e2e tests point it at the few
    books they open, experiments/e2e-books, since the book folders may be absent)."""
    extra = [Path(p) for p in (os.environ.get("BIBLICA_PDF_ROOTS") or "").split(os.pathsep) if p]
    return list(dict.fromkeys((ROOT, M.data_root(), *extra)))


def pdf_path(b: M.Book) -> Path | None:
    """The source PDF of a library book, only inside the two book folders (in the checkout or,
    P8.5a, in the data root, or P8.5r, in BIBLICA_PDF_ROOTS)."""
    src = str(b.meta.get("source") or "").replace("\\", "/")
    parts = Path(src).parts
    if not src.lower().endswith(".pdf") or not parts or parts[0] not in BOOK_DIRS or ".." in parts:
        return None
    for base in pdf_roots():
        p = (base / src).resolve()
        try:
            p.relative_to((base / parts[0]).resolve())
        except ValueError:
            continue
        if p.is_file():
            return p
    return None


_json_lock = threading.Lock()
_json_cache: OrderedDict[str, dict] = OrderedDict()


BOOKS = LB.LazyBooks()


def book_json(b: M.Book) -> dict | None:
    """The book JSON (blocks with bbox), from `source_json` in the front matter; cached. P8.33:
    the file in the data folder, else its `.zst`, else fetched once from the data source and
    kept compressed in the book cache (lazy_books.py); None when none of these works."""
    rel = str(b.meta.get("source_json") or "")
    if not rel.startswith("build/books/") or ".." in Path(rel).parts:
        return None
    root = M.data_root()
    p = root / rel
    key = str(p)
    with _json_lock:
        if key in _json_cache:
            _json_cache.move_to_end(key)
            return _json_cache[key]
    raw = BOOKS.read(root, rel)
    if raw is None:
        return None
    try:
        d = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    idx = {pg.get("pdf_page"): pg for pg in d.get("pages") or []}
    out = {"pages": idx}
    with _json_lock:
        _json_cache[key] = out
        while len(_json_cache) > BOOK_JSON_CACHE:
            _json_cache.popitem(last=False)
    return out


def words(s: str) -> list[str]:
    return [w for w in re.findall(r"[\wͰ-Ͽἀ-῿]+", LS.fold(s or "")) if len(w) > 2]


def overlap(a: list[str], b: set[str]) -> float:
    """Set cosine of a block's words and the wanted words."""
    sa = set(a)
    if not sa or not b:
        return 0.0
    return len(sa & b) / (len(sa) * len(b)) ** 0.5


PASSAGE_HL_MIN = 30                  # wanted words from which `hl` is a passage, not a snippet
PASSAGE_HL_CHARS = 4000              # of the URL-encoded passage words /open puts in a link


def inside(block: list[str], want: set[str]) -> bool:
    """Most of a block's words are among the wanted ones."""
    sa = set(block)
    return len(sa) >= 6 and len(sa & want) >= 0.8 * len(sa)


def passage_words(book: str, chunk_id: int) -> str:
    """The words of one indexed passage of `book`, short enough for a URL; "" when the chunk is
    gone or belongs to another book (the index was rebuilt since the link was made)."""
    try:
        with M.pinned():
            bk, idx = M.resolve(book), _con("idx", M.index_db())
            row = idx.execute("select text from chunks where id = ? and path = ?",
                              (chunk_id, S.index_rel(idx, bk.rel))).fetchone()
    except (ValueError, OSError, sqlite3.Error, AttributeError):    # AttributeError: no index
        return ""
    if not row:
        return ""
    text = row[0] or ""
    text = re.sub(r"<!--.*?-->|\[\^[^\]]*\]:?", " ", text, flags=re.S)
    out, size = [], 0
    for w in words(text):
        size += len(quote(w)) + 1
        if size > PASSAGE_HL_CHARS:
            break
        out.append(w)
    return " ".join(out)


def block_kind(lines: list[str], line: int) -> str:
    """Kind of the block holding a 1-based line: the marker right before its paragraph."""
    i = line - 1
    if 0 <= i < len(lines) and lines[i].startswith("[^"):
        return "footnote"
    if 0 <= i < len(lines) and lines[i].startswith("#"):
        return "heading"
    while i > 0 and lines[i - 1].strip() and not lines[i - 1].startswith("<!--"):
        i -= 1
    if i > 0 and lines[i - 1].startswith("<!-- "):
        m = re.match(r"<!-- ([a-z_]+)", lines[i - 1])
        if m and not lines[i - 1].startswith("<!-- p."):
            return KIND_OF_MARKER.get(m.group(1), "body")
    if 0 <= i < len(lines) and lines[i].startswith("#"):
        return "heading"
    return "body"


BIB_ENTRY = re.compile(r"(?m)^\s*[A-ZÀ-Ý][\w'’-]+,? (?:[A-Z]\.\s?){1,3}(?:[-–(]|,|\s[A-Z])")


def looks_like_bibliography(text: str) -> bool:
    """A chunk made of bibliography entries (`Dieterlé C., Le jeu …`) that the pipeline typed
    as body (a chapter's own reading list): three or more entry-shaped lines, and they are
    at least a third of the lines."""
    lines = [x for x in (text or "").splitlines() if x.strip() and not x.startswith("<!--")]
    n = sum(1 for x in lines if BIB_ENTRY.match(x))
    return n >= 3 and n * 3 >= len(lines)


# Index pages (decision 0104): a book's index of Bible passages, authors or subjects that the
# pipeline typed as body. A line is an index line when half of its words are numbers or
# references (`13,9: 19, 180, 364`, `25:34 228, 230`), or when it is a short name followed by
# page numbers only (`Lohse, E. 9, 96, 197`).
INDEX_NUM = re.compile(r"[\(\[]?(?:[\dIVXLCivxlc]+[a-z]?|n\.?|nn\.?|nota|ff?\.?|s{1,2}\.?)"
                       r"(?:[.,:]\d+[a-z]?)*(?:[-–—]+\d+[a-z]?(?:[.,:]\d+[a-z]?)*)*"
                       r"(?:f{1,2}\.?|s{1,2}\.?|n\.?\d*)?[\)\]]?[,;.:]?")
INDEX_NAME_PAGES = re.compile(r"^[^\d]{2,70}?[,:.]?\s+(?:[\[\(]?\d+[a-z]?(?:[-–]\d+)?"
                              r"(?:\s?nn?\.?\s?\d+)?[\]\)]?[,;.]?\s*)+$")


def _index_line(s: str) -> bool:
    toks = s.split()
    num = sum(1 for t in toks if any(c.isdigit() for c in t) and INDEX_NUM.fullmatch(t))
    return num * 2 >= len(toks) or (len(s) <= 90 and bool(INDEX_NAME_PAGES.match(s)))


def looks_like_index(text: str) -> bool:
    """A chunk that is a page of a book's index (decision 0104): at least six lines, 60% or
    more of them index lines, and short lines (median 70 characters or less). Footnotes,
    headings and footnote continuation lines are left out of the count, so a footnote that
    lists many references (`Cf. 1:1, 5, 14-15; 2:1-2, 13 …`) is not an index. Measured on
    every 13th chunk of the index (54,581): 1.0% flagged, 40 of 40 sampled were index or
    bibliography pages."""
    lines = []
    for x in (text or "").splitlines():
        s = x.strip()
        if not s or s.startswith(("<!--", "[^", "#")) or x.startswith("    "):
            continue
        lines.append(s)
    if len(lines) < 6:
        return False
    n = sum(1 for s in lines if _index_line(s))
    med = sorted(len(s) for s in lines)[len(lines) // 2]
    return n >= 6 and n * 10 >= len(lines) * 6 and med <= 70


def chunk_kind(lines: list[str], line_start: int, line_end: int) -> str:
    """Block kind of a chunk: the kind of most of its text lines ("back" for bibliography,
    index and contents)."""
    kinds: dict[str, int] = {}
    for ln in range(line_start, min(line_end, len(lines)) + 1):
        t = lines[ln - 1]
        if t.strip() and not t.startswith("<!--"):
            k = block_kind(lines, ln)
            kinds[k] = kinds.get(k, 0) + 1
    return max(kinds, key=kinds.get) if kinds else "body"


# ---------------------------------------------------------------- page images (worker process)

def stop_pool(pool) -> None:
    """Shut a ProcessPoolExecutor down without waiting for its queue, then end its workers
    (terminate, a short wait, kill). Never raises."""
    if pool is None:
        return
    procs = list((getattr(pool, "_processes", None) or {}).values())
    try:
        pool.shutdown(wait=False, cancel_futures=True)
    except Exception:  # noqa: BLE001
        pass
    for p in procs:
        try:
            p.terminate()
        except Exception:  # noqa: BLE001
            pass
    deadline = time.monotonic() + 3
    for p in procs:
        try:
            p.join(max(0.0, deadline - time.monotonic()))
            if p.is_alive():
                p.kill()
                p.join(1)
        except Exception:  # noqa: BLE001
            pass


class Renderer:
    def __init__(self):
        self._lock = threading.Lock()
        self._pool = None
        self._cache: OrderedDict[tuple, tuple] = OrderedDict()

    def pool(self):
        with self._lock:
            if self._pool is None:
                import multiprocessing as mp
                # P8.5o: the workers watch the server and exit when it dies (render_worker)
                self._pool = cf.ProcessPoolExecutor(max_workers=2, mp_context=mp.get_context("spawn"),
                                                    initializer=render_worker.watch_parent)
            return self._pool

    def close(self) -> None:
        """Stop the worker processes now (P8.5o: at SIGTERM, SIGINT and exit). Never raises."""
        with self._lock:
            pool, self._pool = self._pool, None
        stop_pool(pool)

    def render(self, pdf, index: int, width: int, key: str | None = None):
        """`pdf` is a path or a Range spec (dict, P8.3b); `key` names it in the image cache."""
        key = (key or str(pdf), index, width)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        try:
            arg = pdf if isinstance(pdf, dict) else str(pdf)
            out = self.pool().submit(render_worker.render, arg, index, width).result(timeout=120)
        except BrokenProcessPool:
            with self._lock:
                broken, self._pool = self._pool, None    # the next call starts a fresh worker
            stop_pool(broken)                   # P8.5o: and the old one leaves no process behind
            raise RuntimeError("the PDF renderer crashed on this page")
        with self._lock:
            self._cache[key] = out
            while len(self._cache) > PAGE_CACHE:
                self._cache.popitem(last=False)
        return out


RENDER = Renderer()


def render_page(b: M.Book, index: int, width: int) -> tuple[bytes, float, float, str]:
    """The page image from the first source that has the PDF (P8.3b): a local book folder,
    the PDF cache, a whole download of a remote book below 50 MB, or HTTP Range above it."""
    p = local_pdf(b)
    if p is not None:
        return (*RENDER.render(p, index, width), "local")
    if not str(b.meta.get("source") or "").lower().endswith(".pdf"):
        raise FileNotFoundError("no source PDF for this book")
    whole = SOURCE.cache.whole(b.book_id)
    if not whole.exists() and SOURCE.use_remote():
        st = SOURCE.state(b.book_id, None)
        if st["state"] in ("remote", "downloading"):
            SOURCE.prepare(b.book_id, b.meta.get("sha256"))
            SOURCE.wait(b.book_id, 300)
            d = SOURCE.downloads.get(b.book_id) or {}
            if d.get("error"):
                raise RuntimeError(d["error"])
    if whole.exists() and SOURCE.use_remote():
        SOURCE.cache.touch(whole)
        return (*RENDER.render(whole, index, width, key=f"cache:{b.book_id}"), "cached")
    return (*render_range(b, index, width), "range")


def render_range(b: M.Book, index: int, width: int) -> tuple[bytes, float, float]:
    spec = SOURCE.range_spec(b.book_id)
    if spec is None:
        raise FileNotFoundError("no source PDF for this book: not in a local book folder "
                                "and not in the shared PDF folder")
    try:
        out = RENDER.render(spec, index, width, key=f"range:{b.book_id}")
    except PermissionError:             # the anonymous session ended: re-open the link once
        SOURCE.reopen()
        out = RENDER.render(SOURCE.range_spec(b.book_id), index, width, key=f"range:{b.book_id}")
    SOURCE.after_range(b.book_id, b.meta.get("sha256"))
    return out
SEARCH_LOCK = TurnLock()             # one search at a time; `.bot` lets waiting people go first
MAX_COMPARE = 4
COMPARE_CHARS = 1800                # characters of each compared passage
REPORT_KINDS = ("wrong_word", "missing_verse_number", "wrong_order", "wrong_type", "other")
REPORT_SPAN = 200                   # characters of book text a report may keep (the selection)
REPORT_TEXT = 500                   # correction and note
_report_lock = threading.Lock()


def reports_path() -> Path:
    """Where error reports go: feedback/user-reports.jsonl, one JSON object per line,
    appended; the owner's normal flow commits it (BIBLICA_REPORTS moves it, for tests)."""
    v = os.environ.get("BIBLICA_REPORTS")
    return Path(v).expanduser() if v else ROOT / "feedback" / "user-reports.jsonl"


def page_quality(b: M.Book, flags: list[str], jp: dict | None) -> dict:
    """Where the page text comes from and whether to check it against the PDF: the page route
    and `escalated` from the book JSON, the page flags of the markdown, the book's engines."""
    route = str((jp or {}).get("route") or "")
    engines = " ".join((b.meta.get("engines") or {}).keys()) if isinstance(b.meta.get("engines"), dict) else ""
    if str(b.meta.get("kind") or "").lower() in ("docx", "txt"):
        source = "digital"
    elif route:
        source = ("text_layer" if route.startswith("text_layer")
                  else "ocr_claude" if ("claude" in route or (jp or {}).get("escalated")) else "ocr")
    elif engines:
        source = ("text_layer" if all(e.startswith("text_layer") for e in engines.split())
                  else "ocr_claude" if "claude" in engines else "ocr")
    else:
        source = "unknown"
    reasons = [f for f in flags if f in ("review", "no text")]
    return {"source": source, "route": route or None, "review": "review" in flags,
            "weak": source in ("ocr", "ocr_claude", "unknown") or bool(reasons), "reasons": reasons}

MAX_AFTER = 450                     # P8.3h: "load more" stops after this many passages (exclude_ids takes 500)
LOADING_WAIT_S = 45.0               # a search during preload waits this long (the load
                                    # takes 5-20 s), then gets 503 and the page retries


# ---------------------------------------------------------------- refs of a hit (verse index)

_refs_local = threading.local()


def _con(name: str, path: Path) -> sqlite3.Connection | None:
    """A read-only connection per thread, per data state (a reload opens new ones) and path."""
    key = (M.state().gen, str(path))
    held = getattr(_refs_local, name, None)
    if held is not None and held[0] == key:
        return held[1]
    if held is not None:
        with contextlib.suppress(sqlite3.Error):
            held[1].close()
        setattr(_refs_local, name, None)
    if not path.exists():
        return None
    c = sqlite3.connect(ro_uri(path), uri=True, check_same_thread=False)
    setattr(_refs_local, name, (key, c))
    return c


def hit_refs(path: str, line: int, pdf: int | None, focus: tuple[int, int] | None = None) -> list[str]:
    """OSIS refs the verse index found in the chunk holding this line (on this pdf page), the
    ones overlapping `focus` (verse keys of the searched reference) first, then by line."""
    try:
        idx = _con("idx", M.index_db())
        refs = _con("refs", M.ref_index_db())
        if idx is None or refs is None:
            return []
        row = idx.execute("select id from chunks where path = ? and line_start <= ? and line_end >= ? "
                          "limit 1", (S.index_rel(idx, path), line, line)).fetchone()
        if not row:
            return []
        q = "select osis, k1, k2, implicit, line from verses where chunk_id = ?"
        args: list = [row[0]]
        if pdf is not None:
            q += " and (pdf = ? or pdf is null)"
            args.append(pdf)
        rows = refs.execute(q, args).fetchall()
    except sqlite3.Error:
        return []
    f1, f2 = focus or (None, None)

    def rank(r):
        hit = focus is not None and r[1] <= f2 and r[2] >= f1
        return (not hit, r[3], r[4] or 0)
    out: list[str] = []
    for r in sorted(rows, key=rank):
        if r[3] and not (focus and r[1] <= f2 and r[2] >= f1):
            continue                                   # implicit and off-topic: skip
        if r[0] not in out:
            out.append(r[0])
        if len(out) >= 8:
            break
    return out


# ---------------------------------------------------------------- query understanding

def detect(q: str) -> dict:
    """What kind of query this is: a Bible reference (and the rest of the words), Greek,
    Hebrew, a quoted phrase, or free text."""
    from bibleref import query_refs
    s = (q or "").strip()
    out: dict = {"kind": "text"}
    if not s:
        return out
    if GREEK_RX.search(s):
        out["kind"] = "greek"
    elif HEBREW_RX.search(s):
        out["kind"] = "hebrew"
    elif s[0] in '"“«' and s[-1] in '"”»' and len(s) > 2:
        out["kind"] = "phrase"
    try:
        refs = query_refs(s)          # `mc 4,13` in lower case reads like `Mc 4,13`
    except Exception:  # noqa: BLE001
        refs = []
    if refs:
        r = refs[0]
        rest = re.sub(r"\s+", " ", s[:r.start] + " " + s[r.end:]).strip(" ,;.")
        try:
            bk, a, z, osis = M.parse_range(r.text)
        except ValueError:
            return out
        # a reference filters to the passages that cite or comment it (verse index); the
        # other words, if any, are searched inside those passages
        out.update({"kind": "ref", "ref": osis, "ref_text": r.text, "rest": rest, "book": bk,
                    "also": out["kind"] if out["kind"] != "text" else None})
    return out


def typed(s: str | None) -> str:
    """The words of a query: accents pasted as characters of their own (a Mac, a PDF) are put back
    on their letters, as the library writes them."""
    return unicodedata.normalize("NFC", s or "").strip()


def left_out(q: dict) -> dict:
    """P8.3q: the authors (family names) and books (book ids) to leave out, comma-separated."""
    out = {}
    for key, arg in (("xauthor", "not_author"), ("xbook", "not_book")):
        vals = [v.strip() for v in (q.get(key) or "").split(",") if v.strip()]
        if vals:
            out[arg] = vals[:50]
    return out


# ---------------------------------------------------------------- the app

def is_bible_text(m: dict) -> bool:
    return m.get("source_kind") == "bible_text" or "bible text" in (m.get("genre") or [])


def library_counts() -> dict:
    """P8.5l: the library as the user sees it: commentaries ("books", the sidebar count),
    those made from a PDF, and the open Bible-text files that make up the rest of "files"."""
    bs = list(M.books().values())
    comm = [b.meta for b in bs if not is_bible_text(b.meta)]
    return {"files": len(bs), "books": len(comm),
            "books_pdf": sum(str(m.get("source") or "").lower().endswith(".pdf") for m in comm),
            "bible_text_files": len(bs) - len(comm)}


class App:
    def __init__(self, preload: bool):
        self.t0 = time.time()
        self._reload_lock = threading.Lock()
        self._update_lock = threading.Lock()
        self._update_last = 0.0
        self.ready = threading.Event()
        self.preload_error = None
        c = library_counts()
        log(f"{c['files']} library files: {c['books']} commentaries ({c['books_pdf']} from PDF), "
            f"{c['bible_text_files']} Bible-text files")
        if preload:
            threading.Thread(target=self._preload, daemon=True).start()
        else:
            self.ready.set()

    def _preload(self):
        try:
            t = time.perf_counter()
            with SEARCH_LOCK:                   # the only thread that imports torch/transformers
                M.preload()
                # one query of each kind warms SQLite pages, FTS5 and the verse index
                M.tool_search("regno di Dio", mode="hybrid", k=3)
                M.tool_search("", ref="Mark.4.26", k=3)
            RENDER.pool().submit(int, 0).result()       # start the PDF worker
            log(f"models loaded and warm in {time.perf_counter() - t:.1f} s")
        except Exception as e:  # noqa: BLE001
            self.preload_error = str(e)
            log(f"preload failed: {e}")
        finally:
            self.ready.set()

    # -- endpoints --

    # -- version, update request, reload (P8.5a) --

    def version(self, q: dict | None = None) -> dict:
        st = M.state()
        return {"app_version": APP_VERSION, "data_version": M.data_version(st), "generation": st.gen,
                "started_at": iso(self.t0), "reloaded_at": iso(st.reloaded_at) if st.reloaded_at else None,
                "python": sys.version.split()[0], "os": sys.platform}

    def update_check(self, body) -> dict:
        """Record a "check for updates" request (the UI button). P8.5e's updater watches
        `<update dir>/check-requested` and writes `status.json` there; until then this only
        records the request and returns the current state."""
        now = time.time()
        with self._update_lock:
            if now - self._update_last < UPDATE_MIN_GAP_S:
                return {**self.update_state(), "recorded": False, "note": "asked less than a minute ago"}
            self._update_last = now
        d = update_dir()
        try:
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / f"check-requested.{os.getpid()}.tmp"
            tmp.write_text(json.dumps({"at": iso(now), "app_version": APP_VERSION,
                                       "data_version": M.data_version()}), encoding="utf-8")
            OSC.replace(tmp, d / "check-requested")
        except OSError as e:
            log(f"update check not recorded: {e}")
            return {**self.update_state(), "recorded": False, "error": f"not recorded: {e}"}
        log("update check requested")
        return {**self.update_state(), "recorded": True}

    def update_state(self) -> dict:
        out = self.version()
        try:
            out["updater"] = json.loads((update_dir() / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out["updater"] = {"state": "none", "note": "no updater on this machine yet (P8.5e)"}
        try:
            out["check_requested_at"] = json.loads(
                (update_dir() / "check-requested").read_text(encoding="utf-8")).get("at")
        except (OSError, ValueError, AttributeError):
            out["check_requested_at"] = None
        return out

    def reload(self, body) -> dict:
        """Reopen the index, FTS5, verse index, lemmas, catalog and library from their files
        (or the paths in `body`) without a restart: the new files are opened and checked, warmed
        with one query, then swapped in; requests in flight finish on the old ones."""
        body = body if isinstance(body, dict) else {}
        unknown = set(body) - {"index", "catalog", "library", "verses", "refs", "data", "reset", "warm"}
        if unknown:
            return {"ok": False, "error": f"unknown keys {sorted(unknown)}", "_code": 400}
        if not self._reload_lock.acquire(timeout=1):
            return {"ok": False, "error": "a reload is already running", "_code": 409}
        try:
            t0 = time.perf_counter()
            kept = M.state().gen
            st = M.next_state(**{k: body.get(k) for k in ("index", "catalog", "library", "verses", "refs", "data")},
                              reset=bool(body.get("reset")))
            try:
                info = M.check_state(st)
                if body.get("warm", True):
                    self._warm(st)
            except M.ReloadError as e:
                log(f"reload refused: {e}")
                return {"ok": False, "error": str(e), "kept_generation": kept, "_code": 409}
            except Exception as e:  # noqa: BLE001  a broken copy must not take the site down
                log(f"reload refused: {e!r}")
                return {"ok": False, "error": f"{type(e).__name__}: {e}", "kept_generation": kept, "_code": 409}
            M.swap_state(st)
            with _json_lock:
                _json_cache.clear()
            with contextlib.suppress(Exception):
                SOURCE.rematch()
            out = {"ok": True, "generation": st.gen, "data_version": info.get("data_version"),
                   "books": info["books"], "chunks": info["chunks"], "files": info["files"],
                   "warnings": info["warnings"], "paths": info["paths"],
                   "check_s": info["check_s"], "reload_s": round(time.perf_counter() - t0, 2)}
            log(f"reloaded data: generation {st.gen}, {info['books']} books, {info['chunks']} chunks, "
                f"{out['reload_s']} s" + (f"; {'; '.join(info['warnings'])}" if info["warnings"] else ""))
            return out
        finally:
            self._reload_lock.release()

    def _warm(self, st) -> None:
        """One query on the new state, so the first visitor after the swap does not pay for
        cold pages (and a broken copy fails here, before the swap)."""
        with M.pinned(st):
            if self.ready.is_set() and not self.preload_error:
                with SEARCH_LOCK.bot:           # a warm-up gives way to people's searches
                    M.tool_search("regno di Dio", mode="hybrid", k=3)
            else:
                M.tool_search("regno di Dio", mode="rg", k=3)

    def status(self, q: dict) -> dict:
        bs = M.books().values()
        langs, gospels, genres = {}, {}, {}
        n_comm = n_pdf = 0
        for b in bs:
            m = b.meta
            if is_bible_text(m):
                continue
            n_comm += 1
            n_pdf += str(m.get("source") or "").lower().endswith(".pdf")
            langs[m.get("lang") or "?"] = langs.get(m.get("lang") or "?", 0) + 1
            for g in m.get("gospel") or []:
                gospels[g] = gospels.get(g, 0) + 1
            for g in m.get("genre") or []:
                genres[g] = genres.get(g, 0) + 1
        # P8.5l: "books" is what the sidebar shows (commentaries); "files" also counts the
        # open Bible-text files (one per biblical book and translation)
        return {"books": n_comm, "books_pdf": n_pdf, "bible_text_files": len(M.books()) - n_comm,
                "files": len(M.books()), "langs": langs, "gospels": gospels,
                "genres": genres, "index": M.index_db().exists(),
                "verse_index": M.ref_index_db().exists(), "bible_texts": M.verses_db().exists(),
                "models_ready": self.ready.is_set(), "preload_error": self.preload_error,
                "uptime_s": round(time.time() - self.t0), "app_version": APP_VERSION,
                "data_version": (dv := M.data_version()), "data_release": data_release(dv),
                "generation": M.state().gen, "update": self.update_brief()}

    def machine(self) -> dict:
        """P8.48, GET /api/admin/machine: this server, for the admin area's Servers tab."""
        dv = M.data_version()
        return {"app_version": APP_VERSION, "data_version": dv, "data_release": data_release(dv), "started": round(self.t0)}

    def update_brief(self) -> dict | None:
        """The updater's state for the UI banner (P8.5e): state, the last event, when."""
        try:
            u = json.loads((update_dir() / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return {k: u.get(k) for k in ("state", "target", "channel", "last", "last_check", "updated_at")}

    def search(self, q: dict) -> dict:
        # While the models load in the preload thread, a search must not load them a second
        # time from a request thread: two threads importing torch/transformers at once crash
        # with RecursionError (bug found by P8.1b on 45c30b0). Wait for the load; only if it
        # takes longer than LOADING_WAIT_S answer "loading" (HTTP 503), which the page shows
        # and retries.
        if not self.ready.wait(timeout=LOADING_WAIT_S):
            return {"status": "loading", "retry_after_s": 2,
                    "error": "the search models are still loading (about 20 s after start)"}
        t0 = time.perf_counter()
        query = typed(q.get("q"))
        mode = (q.get("mode") or "auto").lower()
        k = max(1, min(int(q.get("k") or 20), M.MAX_K))
        where = [w for w in (q.get("where") or "").split(",") if w in WHERE_ALL]
        # decision 0104: with no `where`, the default of the Filters popup (everything but the
        # bibliography and index); index pages typed as body go with "back"
        if not where:
            where = [w for w in WHERE_ALL if w != "back"]
        filt_where = set(where) != set(WHERE_ALL)
        info = detect(query)
        ref = q.get("ref") or (info.get("ref") if info["kind"] == "ref" else None)
        text = info.get("rest", query) if info["kind"] == "ref" and not q.get("ref") else query
        if mode == "auto":
            mode = "hybrid"
        if mode not in MODES:
            return {"error": f"mode must be auto, {', '.join(MODES)}"}
        args = {"gospel": q.get("gospel") or None, "lang": q.get("lang") or None,
                "author": q.get("author") or None,
                "year_from": int(q["year_from"]) if (q.get("year_from") or "").isdigit() else None,
                "year_to": int(q["year_to"]) if (q.get("year_to") or "").isdigit() else None}
        args |= left_out(q)
        genre = q.get("genre") or None
        lemma = None if q.get("lemma") in (None, "") else q.get("lemma") not in ("0", "false", "off")
        # P8.3h "load more": the chunk ids already shown come back as `after`; the next page is the
        # same search without them (tool_search's exclude_ids), so results go past MAX_K page by page
        after = sorted(M.norm_ids((q.get("after") or "").split(",")))
        if len(after) >= MAX_AFTER:
            return {"error": f"at most {MAX_AFTER} passages per search: refine the query or the filters",
                    "detected": info, "hits": [], "n": 0, "end": True}
        fetch = (M.MAX_K if q.get("where") else min(M.MAX_K, k + max(5, k // 2))) if filt_where else k
        # the passages outside `where` are dropped after the ranking: when they leave the page short,
        # the search goes on below them (a page of footnotes only), a few rounds at most. One large
        # fetch costs less than several small ones; a short page is shown soon, "load more" goes on
        rounds, seen, hits, res, end = 1 if mode == "rerank" or not filt_where else WHERE_ROUNDS, set(after), [], None, False
        while (rounds and not end and len(hits) < k and len(seen) <= M.MAX_EXCLUDE
               and (not hits or time.perf_counter() - t0 < WHERE_SECONDS)):
            rounds -= 1
            with SEARCH_LOCK:                   # one model, one query at a time
                if genre:
                    part = self._search_genre(text, mode, args, genre, fetch, ref, seen)
                else:
                    part = M.tool_search(text, mode=mode, k=fetch, ref=ref, lemma=lemma, exclude_ids=sorted(seen), **args)
            if "error" in part:
                if res is None:
                    return {**part, "detected": info}
                break
            res = res or part
            got = part.get("hits") or []
            self._describe(got)
            end = len(got) < fetch                # the index has nothing more for this search
            hits += [h for h in got if h["kind"] in where]
            new = {h["chunk_id"] for h in got if h.get("chunk_id") is not None}
            if not new:                           # rg over the files (no index): the same lines would come again
                break
            seen |= new
        end = end and len(hits) <= k              # what does not fit this page is on the next one
        hits = hits[:k]
        focus = None
        if ref:
            try:
                import verse_index as VI
                bk, a, z, _ = M.parse_range(ref)
                focus = VI.span_keys(bk, a, z)
            except Exception:  # noqa: BLE001
                focus = None
        for h in hits:
            h["refs"] = hit_refs(h["path"], h["line"], h.get("pdf_page"), focus)
        return {"query": query, "text_query": text, "mode": res.get("mode", mode), "ref": ref,
                "detected": info, "n": len(hits), "hits": hits, "note": res.get("note"), "end": end,
                "after": len(after),
                "lemma": res.get("lemma"),
                "search_s": res.get("elapsed_s"),
                "elapsed_s": round(time.perf_counter() - t0, 3)}

    def _describe(self, hits: list[dict]) -> None:
        """Add to each hit what its book and page say: kind, language, genre, whether it has a PDF."""
        texts = {}
        idx = _con("idx", M.index_db())
        ids = [h["chunk_id"] for h in hits if h.get("chunk_id") is not None]
        if idx is not None and ids:
            texts = dict(idx.execute(f"select id, text from chunks where id in ({','.join('?' * len(ids))})", ids))
        for h in hits:
            b = M._by_rel().get(h.get("path"))
            if b is not None:
                try:
                    lines, _ = M.load(b.path)
                    h["kind"] = block_kind(lines, h["line"])
                except OSError:
                    h["kind"] = "body"
                if h["kind"] in ("body", "heading") and looks_like_index(texts.get(h.get("chunk_id"), "")):
                    h["kind"] = "back"          # an index page typed as body (decision 0104)
                h["lang"] = b.meta.get("lang")
                h["genre"] = b.meta.get("genre") or []
                h["has_pdf"] = has_pdf(b)
            else:
                h["kind"] = "body"

    def _search_genre(self, text, mode, args, genre, k, ref, exclude=None) -> dict:
        """tool_search has no genre parameter yet (P8.1b may add one): call the same
        search_index it calls, with semsearch's genre filter."""
        flt = {"gospel": args["gospel"], "lang": args["lang"], "author": args["author"],
               "year": M.year_range(args["year_from"], args["year_to"]), "genre": genre,
               "not_author": args.get("not_author"), "not_book": args.get("not_book")}
        t0 = time.perf_counter()
        allowed, note = None, None
        if ref:
            try:
                bk, a, z, osis = M.parse_range(ref)
                allowed = M.ref_chunks(bk, a, z)
                note = f"ref filter {osis}: {len(allowed)} chunks cite or comment it"
            except Exception as e:  # noqa: BLE001  verse index missing: search the ref as text
                text, note = f"{text} {ref}".strip(), f"ref searched as text ({e})"
        if not text.strip() and allowed is None:
            return {"error": "empty query"}
        hits = M.search_index(text, mode, flt, k, allowed, exclude=exclude or None)
        return {"mode": mode, "hits": hits, "note": note,
                "elapsed_s": round(time.perf_counter() - t0, 2)}

    def read(self, q: dict) -> dict:
        book = q.get("book") or ""
        pdf = int(q["pdf"]) if (q.get("pdf") or "").isdigit() else None
        line = int(q["line"]) if (q.get("line") or "").isdigit() else None
        printed = q.get("printed") or None
        b = M.resolve(book)
        lines, pages = M.load(b.path)
        top = 1                             # the first line of a DOCX or TXT under its front matter
        if not pages:
            if lines[0] == "---" and "---" in lines[1:]:
                top = lines.index("---", 1) + 2
            line = max(line or top, top)    # no line in the link (or a page): the start
            if line > len(lines) + 19:      # up to 19 past the end is the last `next_line`: tool_read
                line = len(lines)           # shows only the lines not shown yet
        elif pdf is None and not printed and line is None:
            line = 1                        # a link to the book: its first page
        res = M.tool_read(book, printed_page=printed if pdf is None else None, pdf_page=pdf,
                          context_pages=0, line=line if not pages or (pdf is None and not printed) else None,
                          whole=True)            # the Reader has no "cut here": show it all
        if "error" in res:
            return res
        if "pages" not in res:              # DOCX and TXT: no page markers, read by line
            a, z = res.get("lines") or [1, 1]
            a = max(a, top)
            # the whole window: tool_read cuts it for a model's context (PAGE_CHARS)
            res.update({"lines": [a, z], "markdown": "\n".join(lines[a - 1:z]).strip("\n")})
            res.update({"pageless": True, "meta": book_meta(b), "n_lines": len(lines),
                        "quality": page_quality(b, [], None),
                        "line": int(line) if line else a,
                        # tool_read shows lines [line-19, line+40]: these lines make the
                        # previous and next windows meet this one exactly
                        "prev_line": max(top, a - 41) if a > top else None,
                        "next_line": z + 20 if z < len(lines) else None})
            return res
        pg = res["pages"][0]
        i = next((j for j, p in enumerate(pages) if p.pdf == pg["pdf_page"]), None)
        if i is not None and pg.pop("truncated", None):     # the whole page, as above
            end = pages[i + 1].line - 1 if i + 1 < len(pages) else len(lines)
            pg["markdown"] = "\n".join(lines[pages[i].line:end]).strip("\n")
        res["prev"] = pages[i - 1].pdf if i else None
        res["next"] = pages[i + 1].pdf if i is not None and i + 1 < len(pages) else None
        res["n_pages"] = len(pages)
        res["first_pdf"], res["last_pdf"] = pages[0].pdf, pages[-1].pdf
        res["meta"] = book_meta(b)
        bj0 = book_json(b)
        res["quality"] = page_quality(b, pg.get("flags") or [],
                                      (bj0 or {}).get("pages", {}).get(pg["pdf_page"]))
        # blocks with bbox from the book JSON, and the block that best matches `hl`
        bj = book_json(b)
        jp = (bj or {}).get("pages", {}).get(pg["pdf_page"])
        if jp:
            blocks = []
            for bl in jp.get("blocks") or []:
                bb = bl.get("bbox")
                blocks.append({"id": bl.get("id"), "type": bl.get("type"),
                               "bbox": bb if isinstance(bb, list) and len(bb) == 4 else None,
                               "text": (bl.get("text") or "")[:600],
                               "refs": [r.get("osis") for r in bl.get("refs") or [] if not r.get("implicit")]})
            res["geometry"] = {"width": jp.get("width"), "height": jp.get("height"),
                               "rotation": jp.get("rotation") or 0, "route": jp.get("route")}
            res["blocks"] = blocks
            hl = q.get("hl") or ""
            if hl.strip():
                want = set(words(hl))
                full = {bl.get("id"): bl.get("text") or "" for bl in jp.get("blocks") or []}
                best = sorted(((overlap(words(full[x["id"]]), want), x["id"])
                               for x in blocks if x["bbox"]), reverse=True)
                res["hl_blocks"] = [bid for sc, bid in best[:1] if sc >= 0.2]
                if len(want) >= PASSAGE_HL_MIN:     # a whole passage: every block that is part of it
                    res["hl_blocks"] += [x["id"] for x in blocks if x["bbox"] and x["id"] not in res["hl_blocks"]
                                         and inside(words(full[x["id"]]), want)]
        return res

    def pages(self, q: dict) -> dict:
        """P8.3e, the PDF reader: every page of a book as [pdf, printed, width, height] (the
        size in PDF points from the book JSON, null when unknown), so the Reader lays out the
        whole book as a strip of page images and jumps by printed or pdf page."""
        b = M.resolve(q.get("book") or "")
        _, pages = M.load(b.path)
        jp = (book_json(b) or {}).get("pages", {})
        out = []
        for p in pages:
            g = jp.get(p.pdf) or {}
            w, h = g.get("width"), g.get("height")
            if g.get("rotation") in (90, 270) and w and h:
                w, h = h, w
            out.append([p.pdf, p.printed, round(w, 1) if w else None, round(h, 1) if h else None])
        return {"book": b.book_id, "has_pdf": has_pdf(b), "pages": out}

    def page_png(self, q: dict) -> tuple[bytes, dict]:
        b = M.resolve(q.get("book") or "")
        pdf = int(q.get("pdf") or 1)
        width = max(300, min(int(q.get("w") or 1100), 2000))
        png, w, h, src = render_page(b, pdf - 1, width)
        return png, {"X-Page-Width": f"{w:.2f}", "X-Page-Height": f"{h:.2f}", "X-Pdf-Source": src}

    def pdf_state(self, q: dict) -> dict:
        """Reader, before it asks for the page image: where the PDF is; a remote book below
        50 MB starts downloading here, and the Reader polls this for the progress."""
        b = M.resolve(q.get("book") or "")
        if not str(b.meta.get("source") or "").lower().endswith(".pdf"):
            return {"state": "none", "reason": "not a PDF book"}
        st = SOURCE.state(b.book_id, local_pdf(b))
        if st["state"] == "remote":
            st = SOURCE.prepare(b.book_id, b.meta.get("sha256"))
        if st["state"] == "none":
            st["reason"] = ("not found in the shared PDF folder" if SOURCE.use_remote() and SOURCE.matched
                            else SOURCE.last_error or "no local book folder and no PDF folder link "
                            "(set one in Settings)")
        return st

    def settings(self, q: dict) -> dict:
        link = SOURCE.link()
        return {"link_set": bool(link), "link_masked": PS.mask_link(link), "mode": SOURCE.mode(),
                "local_folders": [d for d in BOOK_DIRS if (ROOT / d).is_dir()],
                "local_disabled": SOURCE.local_disabled, "cache": SOURCE.cache.usage(),
                "whole_max_mb": PS.WHOLE_MAX // 1_000_000, "folder": SOURCE.summary(),
                "last_error": SOURCE.last_error, "config": str(SOURCE.config.path)}

    def save_settings(self, body: dict) -> dict:
        if not isinstance(body, dict):
            return {"error": "send a JSON object"}
        upd = {}
        if "link" in body:
            link = (body.get("link") or "").strip()
            if link and not PS.link_allowed(link):
                return {"error": "not a SharePoint/OneDrive folder link (https://<tenant>.sharepoint.com/…)"}
            upd["pdf_source_link"] = link or None
        if "mode" in body:
            if body["mode"] not in ("auto", "remote", "local"):
                return {"error": "mode is auto, remote or local"}
            upd["pdf_source_mode"] = body["mode"]
        if "cache_gb" in body:
            try:
                gb = float(body["cache_gb"])
            except (TypeError, ValueError):
                return {"error": "cache_gb is a number"}
            if not 0.5 <= gb <= 500:
                return {"error": "cache_gb between 0.5 and 500"}
            upd["pdf_cache_gb"] = gb
            SOURCE.cache.cap = int(gb * 1000 ** 3)
        SOURCE.config.save(upd)
        SOURCE.reset()
        SOURCE.last_error = ""
        log(f"settings saved: link {PS.mask_link(SOURCE.link()) or 'none'}, mode {SOURCE.mode()}")
        return self.settings({})

    def test_source(self, body: dict) -> dict:
        link = ((body or {}).get("link") or "").strip() or SOURCE.link()
        if not link:
            return {"error": "paste the folder link first"}
        if not PS.link_allowed(link):
            return {"error": "not a SharePoint/OneDrive folder link (https://<tenant>.sharepoint.com/…)"}
        try:
            return {"ok": True, "link_masked": PS.mask_link(link), **SOURCE.test(link)}
        except Exception as e:  # noqa: BLE001  shown in Settings
            return {"error": f"{type(e).__name__}: {e}", "link_masked": PS.mask_link(link)}

    def cite(self, q: dict) -> dict:
        pdf = int(q["pdf"]) if (q.get("pdf") or "").isdigit() else None
        res = M.tool_cite(q.get("book") or "", page=q.get("printed") or None, pdf_page=pdf,
                          style=q.get("style") or None, ref=q.get("ref") or None)
        if "error" not in res:
            _, pages = M.load(M.resolve(q.get("book") or "").path)
            if not pages:                   # DOCX and TXT: there is no page to cite
                res["pageless"] = True
                res["warning"] = ("no printed page: this source (DOCX or TXT) has no page "
                                  "numbers; cite it as unpaginated, or find the page in the printed book")
        return res

    def passage_map(self, q: dict) -> dict:
        res = M.tool_passage_map(q.get("ref") or "", limit=int(q.get("limit") or 200))
        if "error" in res:
            return res
        for r in res.get("books") or []:
            b = M.books().get(r.get("book_id"))
            if b is not None:
                r["has_pdf"] = has_pdf(b)
                r["genre"] = b.meta.get("genre") or []
                r["lang"] = b.meta.get("lang")
        return res

    def visual(self, q: dict) -> dict:
        """Verse workspace, Visuals: places, cross references and Gospel parallels of a passage
        (tools/visual.py). `map=1` gives the base map, which does not depend on the passage."""
        if q.get("map"):
            return VIS.map_data()
        if q.get("list"):
            return VIS.catalogue(q["list"])
        if q.get("pair"):
            return VIS.xref_pair(*(q["pair"].split("~") + [""])[:2])
        if q.get("about"):
            kind, _, key = q["about"].partition(":")
            return VIS.profile(kind, key)
        if q.get("who"):
            return VIS.namesakes(q["who"])
        if q.get("person"):
            return VIS.person(q["person"])
        try:
            book, a, z, osis = M.parse_range(q.get("ref") or "")
        except ValueError as e:
            return {"error": str(e)}
        if book == "Dan":
            span = VIS.catholic_daniel(q.get("ref") or "", a, z)
            if span is None:
                return {"error": "Daniel 3,24-90 is the Greek song; the visuals have no data for it."}
            if span != (a, z):
                a, z = span
                osis = f"Dan.{a[0]}.{a[1]}" + (f"-Dan.{z[0]}.{z[1]}" if a != z else "")
        return {"osis": osis, **VIS.visual(book, a, z)}

    def positions(self, q: dict) -> dict:
        """Verse workspace, Positions tab: the MCP's positions(claim, ref, k_authors) (P8.1b,
        read-only), one best passage per author. Ranked by relevance, not by stance."""
        if not self.ready.wait(timeout=LOADING_WAIT_S):
            return {"status": "loading", "retry_after_s": 2,
                    "error": "the search models are still loading (about 20 s after start)"}
        claim = typed(q.get("claim"))
        ref = (q.get("ref") or "").strip() or None
        if not claim and not ref:
            return {"error": "write a claim"}
        k = max(1, min(int(q["k_authors"]) if (q.get("k_authors") or "").isdigit() else 8, 20))
        flt = {**left_out(q), **{a: q[a] for a in ("author", "genre") if q.get(a)},      # By author in the Library
               **{a: int(q[a]) for a in ("year_from", "year_to") if (q.get(a) or "").isdigit()}}
        with SEARCH_LOCK:
            res = M.tool_positions(claim or None, ref=ref, k_authors=k,
                                   lang=q.get("lang") or None, gospel=q.get("gospel") or None, **flt)
        if "error" in res:
            return res
        for p in res.get("positions") or []:
            b = M.books().get(p.get("book_id"))
            if b is not None:
                p["genre"] = b.meta.get("genre") or []
                p["lang"] = b.meta.get("lang")
                p["full_title"] = b.meta.get("title")
        return res

    def word(self, q: dict) -> dict:
        """Verse workspace word study (decision 0027 point 3, P7.3): the MCP's word_study, read
        only; lexical (bm25 on the word and its lemma), so it needs no model."""
        w = (q.get("w") or "").strip()
        if not w:
            return {"error": "give a word (w=)"}
        k = max(1, min(int(q["k"]) if (q.get("k") or "").isdigit() else 10, 30))
        with SEARCH_LOCK:
            res = M.tool_word_study(w, k=k, gospel=q.get("gospel") or None,
                                    lang=q.get("lang") or None)
        for h in res.get("passages") or []:
            b = M.books().get(h.get("book_id"))
            if b is not None:
                h["genre"] = b.meta.get("genre") or []
                h["lang"] = b.meta.get("lang")
        return res

    def compare(self, q: dict) -> dict:
        """Verse workspace, Compare tab: for 2-4 books, the chunks of each that cite or comment
        the range (verse index, the same scores as search(ref=…)), best first, at most
        `per_book`, then in reading order."""
        t0 = time.perf_counter()
        ref = q.get("ref") or ""
        ids = [x for x in (q.get("books") or "").split(",") if x][:MAX_COMPARE]
        if not ids:
            return {"error": "choose 2 to 4 books"}
        per = max(1, min(int(q.get("per_book") or 3), 6))
        pins: dict[str, int] = {}                       # book_id:chunk_id from Positions
        for x in (q.get("pin") or "").split(","):
            bid, _, cid = x.partition(":")
            if bid and cid.isdigit():
                pins[bid] = int(cid)
        try:
            import verse_index as VI
            bk, a, z, osis = M.parse_range(ref)
            scores = M.ref_chunks(bk, a, z)
            k1, k2 = VI.span_keys(bk, a, z)
        except Exception as e:  # noqa: BLE001  bad reference, or the verse index is missing
            return {"error": str(e)}
        idx = _con("idx", M.index_db())
        refs = _con("refs", M.ref_index_db())
        out = []
        for bid in ids:
            try:
                b = M.resolve(bid)
            except ValueError as e:
                out.append({"book_id": bid, "error": str(e), "passages": []})
                continue
            rows = idx.execute("select id, line_start, line_end, pdf_start, printed_start, text "
                               "from chunks where path = ?", (S.index_rel(idx, b.rel),)).fetchall()
            hits = sorted((r for r in rows if r[0] in scores), key=lambda r: (-scores[r[0]], r[1]))
            try:
                lines, _ = M.load(b.path)
            except OSError:
                lines = []
            chosen, pages = [], set()
            pin = pins.get(b.book_id)
            pinned = next((r for r in rows if r[0] == pin), None) if pin is not None else None
            if pinned is not None:                     # the passage chosen in Positions comes first
                chosen.append(pinned)
                pages.add(pinned[3])
            for r in hits:
                if pinned is not None and r[0] == pinned[0]:
                    continue
                if r[3] is not None and r[3] in pages:
                    continue
                if (lines and chunk_kind(lines, r[1], r[2]) == "back") or looks_like_bibliography(r[5]):
                    continue                        # bibliography and index entries cite it too
                pages.add(r[3])
                chosen.append(r)
                if len(chosen) >= per:
                    break
            chosen.sort(key=lambda r: (r[0] != pin, r[1]))   # pinned first, then reading order
            passages = []
            for cid, ls, le, pdf, printed, text in chosen:
                cited = [x[0] for x in refs.execute(
                    "select distinct ref from verses where chunk_id = ? and k1 <= ? and k2 >= ?",
                    (cid, k2, k1))] if refs else []
                body = re.sub(r"<!--.*?-->", " ", text or "")
                body = re.sub(r"(?m)^#{1,6}\s+", "", body)
                body = re.sub(r"\s+", " ", body).strip()
                passages.append({"chunk_id": cid, "line": ls, "pdf_page": pdf, "printed_page": printed,
                                 "score": round(scores.get(cid, 0.0), 3), "cited": cited[:6],
                                 "pinned": cid == pin,
                                 "text": body[:COMPARE_CHARS] + (" …" if len(body) > COMPARE_CHARS else "")})
            out.append({**book_meta(b), "n_citing_chunks": len(hits), "passages": passages})
        return {"ref": ref, "osis": osis, "books": out, "elapsed_s": round(time.perf_counter() - t0, 3)}

    def bible_text(self, q: dict) -> dict:
        v = [x for x in (q.get("versions") or "").split(",") if x] or None
        return M.tool_bible_text(q.get("ref") or "", v, align=True)

    def bible_chapter(self, q: dict) -> dict:
        """A whole chapter in up to 4 texts, the verses matched across numberings (P8.36)."""
        book, ch = q.get("book") or "Mark", str(q.get("ch") or "1")
        if book not in BA.ORDER or not ch.isascii() or not ch.isdigit() or len(ch) > 3:
            return {"error": "give book (OSIS, e.g. Mark) and ch (a number)"}
        if not M.verses_db().exists():
            return {"status": "not_available"}
        v = [x for x in (q.get("versions") or "").split(",") if x] or None
        return BA.chapter(M.verses_db(), book, int(ch), v, q.get("num") or None)

    def report(self, body: dict) -> dict:
        """Save one error report (feature 12) as a JSON line. Only the selected span of book text
        is kept, cut to REPORT_SPAN characters."""
        if not isinstance(body, dict):
            return {"error": "send a JSON object"}
        kind = str(body.get("kind") or "")
        if kind not in REPORT_KINDS:
            return {"error": f"kind must be one of {', '.join(REPORT_KINDS)}"}
        try:
            b = M.resolve(str(body.get("book") or ""))
        except ValueError as e:
            return {"error": str(e)}

        def num(k):
            v = body.get(k)
            return int(v) if isinstance(v, int) or (isinstance(v, str) and v.isdigit()) else None

        def txt(k, n):
            v = re.sub(r"\s+", " ", str(body.get(k) or "")).strip()
            return v[:n] or None
        pdf = num("pdf_page")
        printed = txt("printed_page", 20)
        if pdf is not None and printed is None:
            _, pages = M.load(b.path)
            printed = next((p.printed for p in pages if p.pdf == pdf), None)
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "book_id": b.book_id,
               "source": b.meta.get("source"), "pdf_page": pdf, "printed_page": printed,
               "line": num("line"), "block_id": txt("block_id", 40), "kind": kind,
               "selected": txt("selected", REPORT_SPAN), "correction": txt("correction", REPORT_TEXT),
               "note": txt("note", REPORT_TEXT), "route": txt("route", 80), "client": "webapp-v0"}
        path = reports_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with _report_lock, path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return {"ok": True, "saved_to": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
                "report": rec}

    def citations(self, q: dict) -> dict:
        """Citation graph (P7.1, tools/citations.py): the MCP's citations tool, read only, no
        model. Book results get the titles the web app shows."""
        lim = int(q["limit"]) if (q.get("limit") or "").isdigit() else 20
        res = M.tool_citations(author=(q.get("author") or "").strip() or None,
                               book=(q.get("book") or "").strip() or None,
                               ref=(q.get("ref") or "").strip() or None,
                               work_id=(q.get("work") or "").strip() or None,
                               direction="cites" if q.get("direction") == "cites" else "cited_by",
                               limit=lim)
        bs = M.books()
        for r in res.get("citing_books") or []:
            b = bs.get(r.get("book_id"))
            r["in_library"] = b is not None
        for w in res.get("works") or []:
            w["in_library"] = w.get("in_library") if w.get("in_library") in bs else None
        return res

    def book(self, q: dict) -> dict:
        try:
            return book_meta(M.resolve(q.get("book") or ""))
        except ValueError as e:
            return {"error": str(e)}


# ---------------------------------------------------------------- HTTP

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
MIN_PUBLIC_TOKEN = 32               # characters (decision 0050); `secrets.token_urlsafe(32)` gives 43
SESSION_DAYS = 30
LOGIN_FAILS = 5                     # failed logins per client IP before a lockout
LOGIN_WINDOW = 15 * 60              # seconds a failure counts
LOCKOUT_FIRST = 60                  # first lockout, seconds; it doubles at each new lockout ...
LOCKOUT_MAX = 60 * 60               # ... up to an hour (backoff), reset by a right key
LOGIN_FAILS_ALL = 50                # all clients together in LOGIN_WINDOW (a spread-out guess)
TT_POLICY = "biblica"          # the one Trusted Types policy: POLICY_NAME in static/html.js (a test keeps them equal)
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'; object-src 'none'; "
       # P8.15: only static/html.js writes markup, through its one Trusted Types policy
       f"require-trusted-types-for 'script'; trusted-types {TT_POLICY}")
LOCAL_ONLY_PATHS = ("/api/settings", "/api/settings/test", "/api/_reload")   # the OneDrive link: this Mac only


def host_matches(host: str, patterns) -> bool:
    """`host` is one of `patterns`; a pattern `*.example.com` matches any subdomain."""
    host = host.lower().rstrip(".")
    for p in patterns:
        p = p.lower().rstrip(".")
        if p.startswith("*.") and host.endswith(p[1:]) and len(host) > len(p) - 1:
            return True
        if host == p:
            return True
    return False


def session_value(token: str, expires: int | None = None) -> str:
    """The login cookie: `<expiry>.<HMAC(token, expiry)>`. The token itself never sits in a
    cookie, the server checks the expiry (SESSION_DAYS), and a new token signs everyone out.
    Stateless: it survives a server restart."""
    import hashlib
    import hmac
    exp = int(expires if expires is not None else time.time() + SESSION_DAYS * 86400)
    mac = hmac.new(token.encode(), f"biblica-session-v2:{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{mac}"


def session_ok(token: str, value: str) -> bool:
    exp, _, _ = value.partition(".")
    if not exp.isdigit() or int(exp) < time.time():
        return False
    return secrets.compare_digest(value, session_value(token, int(exp)))


class LoginLimiter:
    """Failed logins (and failed key headers) per client IP. After LOGIN_FAILS failures in
    LOGIN_WINDOW the address is locked out for LOCKOUT_FIRST seconds, doubling at each new
    lockout up to LOCKOUT_MAX; a right key resets it. A global cap covers spread-out guessing."""

    def __init__(self, per_ip: int = LOGIN_FAILS, total: int = LOGIN_FAILS_ALL, window: float = LOGIN_WINDOW,
                 first: float = LOCKOUT_FIRST, cap: float = LOCKOUT_MAX):
        self.per_ip, self.total, self.window, self.first, self.cap = per_ip, total, window, first, cap
        self.fails: dict[str, list[float]] = {}
        self.locked: dict[str, float] = {}         # ip -> locked until
        self.lockouts: dict[str, int] = {}         # ip -> lockouts so far (backoff)
        self.lock = threading.Lock()

    def _prune(self, now: float) -> None:
        for ip in list(self.fails):
            self.fails[ip] = [t for t in self.fails[ip] if now - t < self.window]
            if not self.fails[ip]:
                del self.fails[ip]

    def wait(self, ip: str) -> int:
        """Seconds this address must still wait (0: may try)."""
        with self.lock:
            now = time.time()
            self._prune(now)
            left = self.locked.get(ip, 0) - now
            if left > 0:
                return int(left) + 1
            if sum(len(v) for v in self.fails.values()) >= self.total:
                oldest = min(t for v in self.fails.values() for t in v)
                return int(self.window - (now - oldest)) + 1
            return 0

    def blocked(self, ip: str) -> bool:
        return self.wait(ip) > 0

    def fail(self, ip: str) -> None:
        with self.lock:
            now = time.time()
            self.fails.setdefault(ip, []).append(now)
            if len([t for t in self.fails[ip] if now - t < self.window]) >= self.per_ip:
                n = self.lockouts.get(ip, 0)
                self.locked[ip] = now + min(self.cap, self.first * 2 ** n)
                self.lockouts[ip] = n + 1
                self.fails[ip] = []

    def ok(self, ip: str) -> None:
        with self.lock:
            for d in (self.fails, self.locked, self.lockouts):
                d.pop(ip, None)


class RateLimit:
    """At most `per_ip` events per client IP and `total` for everyone in `window` seconds
    (decision 0051: the open site still caps error reports, which are written to the repo)."""

    def __init__(self, per_ip: int, total: int, window: float):
        self.per_ip, self.total, self.window = per_ip, total, window
        self.events: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def take(self, ip: str) -> bool:
        with self.lock:
            now = time.time()
            for k in list(self.events):
                self.events[k] = [t for t in self.events[k] if now - t < self.window]
                if not self.events[k]:
                    del self.events[k]
            if len(self.events.get(ip, [])) >= self.per_ip or \
                    sum(len(v) for v in self.events.values()) >= self.total:
                return False
            self.events.setdefault(ip, []).append(now)
            return True


PUBLIC_REPORTS_PER_IP = 30          # error reports per visitor per hour through the tunnel
PUBLIC_REPORTS_ALL = 300            # all visitors together per hour
# Request bodies are at most 20,000 bytes, except: a question brings the last six questions and
# answers of its conversation (stream.js priorPairs: 60,000 characters, 3 bytes each), and the
# chat's make_file tool a whole document (filemaker.MAX_CONTENT, 6 bytes a character in JSON)
CHAT_BODY = 400_000
TOOL_BODY = 1_500_000


LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Biblica: sign in</title>
<style>:root{--bg:#FAFAF8;--ink:#1B1E24;--line:#DFE2E7;--acc:#2C4A8C;--err:#A1352A}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}
form{background:#fff;border:1px solid var(--line);border-radius:10px;padding:28px;width:min(360px,calc(100vw - 32px));box-sizing:border-box}
h1{font:600 20px Georgia,serif;margin:0 0 6px}p{margin:0 0 14px;color:#596170;font-size:14px}
input{width:100%;box-sizing:border-box;height:40px;border:1px solid var(--line);border-radius:8px;padding:0 10px;font-size:15px}
button{margin-top:12px;width:100%;height:40px;border:0;border-radius:8px;background:var(--acc);color:#fff;font-weight:600;font-size:15px}
.err{color:var(--err);font-size:14px;margin-top:10px}</style></head><body>
<form method="post" action="/login"><h1>Biblica</h1><p>Enter the access key the owner gave you.</p>
<input type="password" name="token" autocomplete="current-password" autofocus required aria-label="Access key">
<button type="submit">Sign in</button>%MSG%</form></body></html>"""


def static_version() -> int:
    """The front end's asset version (P8.3j): the newest mtime of the .js and .css files under
    static/. One version for all assets, because the modules import each other."""
    return max((int(f.stat().st_mtime) for f in STATIC.rglob("*") if f.suffix in (".js", ".css")), default=0)


# P8.5l: what a write raises when the client has closed the connection: WinError 10053
# (ConnectionAbortedError) and 10054 on Windows, EPIPE and ECONNRESET on the Mac
CLIENT_GONE = (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)


def make_handler(app: App, token: str | None, public_hosts: tuple[str, ...] = (), require_key: bool = False):
    """`require_key` (opt-in, decision 0051 makes the public site open): public requests need
    the access key `token` through /login, as under decision 0050."""
    ADMIN.MACHINE = app.machine
    routes = {"/api/status": app.status, "/api/search": app.search, "/api/read": app.read,
              "/api/cite": app.cite, "/api/passage_map": app.passage_map,
              "/api/bible_text": app.bible_text, "/api/bible_chapter": app.bible_chapter, "/api/book": app.book, "/api/compare": app.compare,
              "/api/citations": app.citations, "/api/visual": app.visual, "/api/media": lambda q: MEDIA.info(),
              "/api/positions": app.positions, "/api/pdf_state": app.pdf_state,
              "/api/settings": app.settings, "/api/word": app.word, "/api/pages": app.pages,
              "/api/version": app.version,
              "/api/sources": lambda q: SRC.query((M.data_root(), ROOT), q),
              "/api/pipeline": lambda q: PIPE.feed((M.data_root(), ROOT)), "/api/update": lambda q: app.update_state()}
    posts = {"/api/report": app.report, "/api/settings": app.save_settings,
             "/api/settings/test": app.test_source, "/api/update/check": app.update_check,
             "/api/_reload": app.reload}

    limiter = LoginLimiter()
    report_limit = RateLimit(PUBLIC_REPORTS_PER_IP, PUBLIC_REPORTS_ALL, 3600)

    class H(BaseHTTPRequestHandler):
        server_version = "biblica-web/0"
        public = False                  # set per request by gate()

        client_gone = False             # set when a write finds the client gone

        def handle_one_request(self):
            # P8.5a: each request runs on one data state; /api/_reload swaps in a new one
            # without changing the files a request in flight reads
            self.client_gone = False
            try:
                with M.pinned():
                    super().handle_one_request()
            except CLIENT_GONE as e:    # P8.5l: a write elsewhere (chat stream, admin) found it gone
                self.gone(e)

        def gone(self, e: BaseException) -> None:
            """P8.5l: the client closed the connection before the answer was written (a poll
            with a timeout, the tray, a closed tab). One short line, no traceback, no 500."""
            self.close_connection = True
            if not self.client_gone:
                self.client_gone = True
                path = getattr(self, "path", None)
                what = (f"the answer to {re.sub(r'([?&]token=)[^&]+', '<redacted>', path)}" if path
                        else "its request was read")
                log(f"{self.client_address[0]} client gone before {what} ({type(e).__name__})")

        def client_ip(self) -> str:
            """The visitor's IP: CF-Connecting-IP when the request came through the tunnel."""
            return (self.headers.get("CF-Connecting-IP") or self.client_address[0]).strip()

        def log_message(self, fmt, *args):
            ip = self.client_ip() if hasattr(self, "headers") and self.headers else self.client_address[0]
            line = re.sub(r"([?&]token=)[^&\s\"]+", r"\1<redacted>", fmt % args)   # never log the key
            log(f"{ip} " + line + (" [public]" if getattr(self, "public", False) else ""))

        def host(self) -> str:
            h = (self.headers.get("Host") or "").strip()
            if h.startswith("["):
                return h[1:h.find("]")] if "]" in h else h
            return h.rsplit(":", 1)[0] if h.count(":") == 1 else h

        def classify(self) -> str | None:
            """'local', 'public' or None (refused). A request is public when its Host is a
            public host or it carries Cloudflare's CF-Connecting-IP (the tunnel always adds
            it); a public request with another Host is refused."""
            host = self.host().lower()
            via_cf = bool(self.headers.get("CF-Connecting-IP"))
            if public_hosts and host_matches(host, public_hosts):
                return "public"
            if host in LOCAL_HOSTS and not via_cf:
                return "local"
            return None

        def send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            if self.client_gone:        # P8.5l: no second (500) answer to a closed connection
                return
            try:
                self._send(code, body, ctype, extra)
            except CLIENT_GONE as e:
                self.gone(e)

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", CSP)
            if self.public:
                self.send_header("Strict-Transport-Security", "max-age=31536000")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def jsend(self, code: int, obj):
            self.send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                      {"Cache-Control": "no-store"})

        def pdf(self, b: M.Book):
            """The whole PDF: local, cached, downloaded (below 50 MB), or proxied with Range."""
            p = local_pdf(b)
            if p is None and SOURCE.use_remote():
                whole = SOURCE.cache.whole(b.book_id)
                if not whole.exists():
                    f = SOURCE.remote_file(b.book_id)
                    if f is not None and f.size > PS.WHOLE_MAX:
                        return self.proxy(f)
                    if f is not None:
                        SOURCE.prepare(b.book_id, b.meta.get("sha256"))
                        SOURCE.wait(b.book_id, 300)
                p = whole if whole.exists() else None
            if p is None:
                return self.jsend(404, {"error": "no source PDF for this book"})
            return self.send(200, p.read_bytes(), "application/pdf", {"Content-Disposition": "inline"})

        def proxy(self, f: PS.RemoteFile):
            folder = SOURCE._folder()
            rng = self.headers.get("Range")
            r = folder.request(folder.download_url(f), headers={"Range": rng} if rng else {}, stream=True)
            if r.status_code not in (200, 206):
                r.close()
                return self.jsend(502, {"error": f"the shared folder answered HTTP {r.status_code}"})
            self.send_response(r.status_code)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", "inline")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Connection", "close")
            self.close_connection = True
            for k in ("Content-Length", "Content-Range"):
                if k in r.headers:
                    self.send_header(k, r.headers[k])
            self.end_headers()
            try:
                if self.command != "HEAD":
                    for chunk in r.iter_content(1 << 16):
                        self.wfile.write(chunk)
            except CLIENT_GONE as e:
                self.gone(e)
            finally:
                r.close()

        def authorised(self, qs: dict) -> tuple[bool, dict]:
            """Token check. Local requests need it only when BIBLICA_WEB_TOKEN is set and the
            server is not in public mode (in public mode this Mac keeps the decision 0041
            model: loopback without a key). Public requests always need it: the login cookie
            or the X-Biblica-Token header; `?token=` is refused there (it would stay in URLs
            and browser history)."""
            if not token or (self.public is False and public_hosts):
                return True, {}
            if self.public and not require_key:          # decision 0051: open site
                return True, {}
            c = http.cookies.SimpleCookie(self.headers.get("Cookie") or "")
            if "biblica_session" in c and session_ok(token, c["biblica_session"].value):
                return True, {}
            hdr = self.headers.get("X-Biblica-Token")
            if hdr:
                if limiter.blocked(self.client_ip()):
                    return False, {}
                if secrets.compare_digest(hdr, token):
                    return True, {}
                limiter.fail(self.client_ip())
                return False, {}
            if not self.public:
                got = c["biblica_token"].value if "biblica_token" in c else None
                if got and secrets.compare_digest(got, token):
                    return True, {}
                if qs.get("token") and secrets.compare_digest(qs["token"], token):
                    return True, {"Set-Cookie": f"biblica_token={token}; HttpOnly; SameSite=Strict; Path=/"}
            return False, {}

        def gate(self) -> bool:
            """Host check (DNS rebinding, unknown tunnel hosts). Sets self.public."""
            kind = self.classify()
            if kind is None:
                self.public = False
                self.send(403, b"forbidden host", "text/plain")
                return False
            self.public = kind == "public"
            return True

        def login_page(self, msg: str = "", code: int = 200):
            body = LOGIN_PAGE.replace("%MSG%", f'<div class="err">{msg}</div>' if msg else "").encode()
            self.send(code, body, "text/html; charset=utf-8", {"Cache-Control": "no-store"})

        def login(self):
            """POST /login: the access key from the form (or JSON) sets the session cookie."""
            ip = self.client_ip()
            origin = self.headers.get("Origin")
            if origin and origin != "null" and (urlparse(origin).hostname or "").lower() != self.host().lower():
                return self.jsend(403, {"error": "cross-origin request refused"})
            wait = limiter.wait(ip)
            if wait:
                log(f"{ip} login refused: locked out for {wait} s")
                mins = max(1, round(wait / 60))
                return self.login_page(f"Too many wrong keys. Try again in {mins} minute{'s' if mins > 1 else ''}.", 429)
            n = min(int(self.headers.get("Content-Length") or 0), 4096)
            raw = self.rfile.read(n).decode("utf-8", "replace")
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
            if ctype == "application/json":
                try:
                    got = str((json.loads(raw or "{}") or {}).get("token") or "")
                except ValueError:
                    got = ""
            else:
                got = (parse_qs(raw).get("token") or [""])[0]
            if not token or not got or not secrets.compare_digest(got, token):
                limiter.fail(ip)
                log(f"{ip} login failed")
                return self.login_page("Wrong access key.", 401)
            limiter.ok(ip)
            log(f"{ip} signed in")
            flags = "HttpOnly; SameSite=Strict; Path=/; Max-Age=" + str(SESSION_DAYS * 86400)
            if self.public:
                flags += "; Secure"            # the tunnel serves https; localhost is http
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie", f"biblica_session={session_value(token)}; {flags}")
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def logout(self):
            self.send_response(303)
            self.send_header("Location", "/login")
            self.send_header("Set-Cookie", "biblica_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"
                             + ("; Secure" if self.public else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()

        def redirect(self, where: str):
            self.send_response(303)
            self.send_header("Location", where)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            if self.public:
                self.send_header("Strict-Transport-Security", "max-age=31536000")
            self.end_headers()

        def remote_blocked(self, path: str) -> bool:
            """Settings and the reload stay on the computer that runs Biblica (decision 0051);
            with the roles on (P8.16) a verified admin may use Settings through the tunnel."""
            if not (self.public and path in LOCAL_ONLY_PATHS):
                return False
            p = getattr(self, "principal", None)
            return not (ACCESS.settings().enforce and p is not None and p.role == "admin"
                        and ACCESS.admin_may_use_remotely(path))

        def do_HEAD(self):
            self.do_GET()

        def do_POST(self):
            u = urlparse(self.path)
            if not self.gate():
                return
            if not ACCESS.enforce(self, "POST", u.path, self.refuse):    # P8.16: roles (switch off: always on)
                return
            if u.path == "/login":
                if self.public and not require_key:
                    self.drain()
                    return self.redirect("/")
                return self.login()
            if self.remote_blocked(u.path):
                return self.refuse(403, {"error": "available only on the computer that runs Biblica"})
            # cross-site request guard: a page elsewhere can send a "simple" POST to localhost;
            # JSON content type forces a CORS preflight (never answered) and Origin must be us
            origin = self.headers.get("Origin")
            if self.public and not origin:      # browsers always send Origin on POST
                return self.refuse(403, {"error": "cross-origin request refused (no Origin)"})
            if origin and (urlparse(origin).hostname or "").lower() not in (
                    LOCAL_HOSTS if not self.public else (self.host().lower(),)):
                return self.refuse(403, {"error": "cross-origin request refused"})
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                return self.refuse(415, {"error": "send application/json"})
            if u.path == "/api/_chat_tool":     # P8.3d: the chat's MCP proxy (own key, loopback)
                if not CHAT.tool_allowed(self):     # before the body: it may be TOOL_BODY long
                    return self.refuse(403, {"error": "forbidden"})
                return CHAT.handle_post(self, u.path, self.read_json())
            ok, _ = self.authorised({})
            if not ok:
                return self.refuse(401, {"error": "token required (BIBLICA_WEB_TOKEN)"})
            if u.path not in posts and not CHAT.owns(u.path) and not ADMIN.owns(u.path):
                return self.refuse(404, {"error": "no such endpoint"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self.jsend(400, {"error": "bad Content-Length"})
            if n < 0 or n > (CHAT_BODY if u.path == "/api/chat" else 20_000):
                return self.jsend(413, {"error": "report too large"})
            if self.public and u.path == "/api/report" and not report_limit.take(self.client_ip()):
                return self.jsend(429, {"error": "too many reports from this address: try again in an hour"})
            try:
                body = json.loads(self.rfile.read(n) or b"null")
            except ValueError:
                return self.jsend(400, {"error": "bad JSON"})
            if CHAT.handle_post(self, u.path, body):      # P8.3d: /api/chat streams SSE
                return
            if ADMIN.handle_post(self, u.path, body, CHAT.SERVICE):   # P8.3l: own access check
                return
            try:
                out = posts[u.path](body)
            except Exception as e:  # noqa: BLE001
                log(f"error on {u.path}: {e!r}"); applog.event("server_error", path=u.path, error=f"{type(e).__name__}: {e}"[:300])
                return self.jsend(500, {"error": f"{type(e).__name__}: {e}"})
            code = out.pop("_code", None) if isinstance(out, dict) else None
            return self.jsend(code or (400 if "error" in out else 200), out)

        def drain(self, cap: int = 64_000) -> None:
            """Read the request body before an early answer: on Windows, closing a socket with
            unread data resets the connection, and the client sees WinError 10053 instead of
            the 403 or 415 (P8.5a, first Windows CI)."""
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if 0 < n <= cap:
                with contextlib.suppress(OSError):
                    self.rfile.read(n)
            elif n > cap:
                self.close_connection = True

        def refuse(self, code: int, obj: dict):
            self.drain()
            return self.jsend(code, obj)

        def read_json(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"null") if 0 <= n <= TOOL_BODY else None
            except ValueError:
                return None

        def do_GET(self):
            u = urlparse(self.path)
            qs = {k: v[0] for k, v in parse_qs(u.query).items()}
            # Host check: a page on another site cannot reach this server by DNS rebinding
            if not self.gate():
                return
            if not ACCESS.enforce(self, "GET", u.path, self.jsend):      # P8.16: roles (switch off: always on)
                return
            if u.path in ("/login", "/logout") and self.public and not require_key:
                return self.redirect("/")             # old bookmarks (decision 0051: no key)
            if u.path == "/login":
                return self.login_page()
            if u.path == "/logout":
                return self.logout()
            ok, cookie = self.authorised(qs)
            if CHAT.owns(u.path):               # P8.3d Ask chatbot
                if not ok:
                    return self.jsend(401, {"error": "token required (BIBLICA_WEB_TOKEN)"})
                return CHAT.handle_get(self, u.path, qs) or self.jsend(405, {"error": "use POST"})
            if u.path == "/open":               # a link to a page that survives a sign-in (MCP)
                q = {k: qs[k] for k in ("book", "pdf", "line")
                     if qs.get(k) and (k == "book" or qs[k].isdigit())}
                if qs.get("as") == "pdf":       # the PDF at a page: a fragment is lost at a sign-in
                    at = "#page=" + q["pdf"] if re.fullmatch(r"[0-9]{1,9}", q.get("pdf") or "") else ""
                    return self.redirect("/api/pdf?" + urlencode({"book": q.get("book", "")}) + at)
                if ok and re.fullmatch(r"[0-9]{1,12}", qs.get("chunk") or ""):      # highlight the cited passage
                    hl = passage_words(q.get("book") or "", int(qs["chunk"]))
                    if hl:
                        q["hl"] = hl
                return self.redirect("/#/read?" + urlencode(q))
            if u.path == "/api/me":             # P8.16: who am I (works with the roles off too)
                if not ok:
                    return self.jsend(401, {"error": "token required (BIBLICA_WEB_TOKEN)"})
                return self.jsend(200, ACCESS.me(self))
            if ADMIN.owns(u.path):              # P8.3l /admin: Access JWT or local, else 403
                return ADMIN.handle_get(self, u.path, qs, CHAT.SERVICE)
            if u.path in routes or u.path in ("/api/page.png", "/api/pdf", "/api/media/tile", "/api/media/photo"):
                if not ok:
                    return self.jsend(401, {"error": "token required (BIBLICA_WEB_TOKEN)"})
                if self.remote_blocked(u.path):
                    return self.jsend(403, {"error": "available only on the computer that runs Biblica"})
                try:
                    if u.path == "/api/page.png":
                        png, hdr = app.page_png(qs)
                        return self.send(200, png, "image/png", {
                            "Cache-Control": "no-store" if self.public else "private, max-age=3600", **hdr})
                    if u.path == "/api/pdf":
                        return self.pdf(M.resolve(qs.get("book") or ""))
                    if u.path.startswith("/api/media/"):    # the address carries the pack's version
                        data = (MEDIA.tile if u.path.endswith("tile") else MEDIA.photo)(qs)
                        return self.send(200, data, MEDIA.kind(data), {"Cache-Control": "private, max-age=31536000, immutable"})
                    t = time.perf_counter()
                    out = routes[u.path](qs)
                    if isinstance(out, dict):
                        out.setdefault("api_s", round(time.perf_counter() - t, 3))
                    if u.path == "/api/status" and isinstance(out, dict):
                        out["public"] = bool(self.public)
                        out["signed_in"] = bool(self.public and require_key)
                        try:                                    # P8.3n: for the PC tray / setup
                            out["chat"] = (CHAT.SERVICE.readiness() if CHAT.SERVICE else
                                           {"provider": None, "ready": False, "cli_logged_in": None,
                                            "note": "chat is off", "providers": []})
                        except Exception as e:  # noqa: BLE001  never break /api/status
                            out["chat"] = {"provider": None, "ready": False, "cli_logged_in": None,
                                           "note": f"{type(e).__name__}: {e}"[:200], "providers": []}
                    if isinstance(out, dict) and out.get("status") == "loading":
                        return self.send(503, json.dumps(out, ensure_ascii=False).encode(),
                                         "application/json; charset=utf-8",
                                         {"Cache-Control": "no-store", "Retry-After": "2"})
                    return self.jsend(400 if isinstance(out, dict) and "error" in out else 200, out)
                except (ValueError, FileNotFoundError) as e:
                    return self.jsend(404, {"error": str(e)})
                except Exception as e:  # noqa: BLE001  shown in the page
                    log(f"error on {u.path}: {e!r}"); applog.event("server_error", path=u.path, error=f"{type(e).__name__}: {e}"[:300])
                    return self.jsend(500, {"error": f"{type(e).__name__}: {e}"})
            if u.path.startswith("/api/"):
                return self.jsend(404, {"error": "no such endpoint"})
            # static front end
            rel = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            p = (STATIC / rel).resolve()
            if not p.is_relative_to(STATIC) or not p.is_file():
                p = STATIC / "index.html"            # client-side routes
            if not ok and p.name == "index.html":
                if self.public:
                    self.send_response(303)
                    self.send_header("Location", "/login")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                return self.send(401, b"Biblica: open this page with ?token=... (BIBLICA_WEB_TOKEN)", "text/plain")
            if not ok and self.public:          # nothing but the login page before signing in
                return self.send(401, b"sign in first", "text/plain")
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            body = p.read_bytes()
            if p.name == "index.html":
                # Cloudflare rewrites Cache-Control on .js/.css to max-age=31536000, so browsers
                # would keep an old file for a year: every asset URL carries ?v=<version> (the
                # page itself stays no-cache through the tunnel). P8.3j: one version for the
                # whole front end (newest mtime), also written into the modules' relative
                # imports below, so a changed module changes the URL of every module that
                # imports it, up to main.js.
                v = b"%d" % static_version()
                body = re.sub(rb'(src|href)="((?:[\w.-]+/)*[\w.-]+\.(?:js|css))"',
                              lambda m: b'%s="%s?v=%s"' % (m[1], m[2], v), body)
                # the release this page belongs to: update.js reloads an open page when
                # /api/version reports a newer one (owner, 2026-12-20)
                body = body.replace(b'<meta name="biblica-app" content="">',
                                    b'<meta name="biblica-app" content="%s">' % re.sub(r"[^\w.+-]", "", APP_VERSION).encode(), 1)
            elif p.suffix == ".js":
                v = b"%d" % static_version()
                body = re.sub(rb'((?:\bfrom|\bimport)\s*\(?\s*)(["\'])(\.{1,2}/[\w./-]+\.js)\2',
                              lambda m: m[1] + m[2] + m[3] + b"?v=" + v + m[2], body)
            return self.send(200, body, ctype, {"Cache-Control": "no-cache", **cookie})

    return H


def pdf_source_test(link: str, book: str | None = None, page: int = 10, keep: bool = False) -> int:
    """`--pdf-source-test <link>` (P8.3b): the owner's real check of a shared folder link.

    Opens the link anonymously, lists and matches the folder, then for a small book (below
    50 MB) and the biggest matched book times the first page image read as a whole download
    and over HTTP Range, from an empty temporary cache, with the local book folders off. When
    the local folders exist, it also checks that the page image is identical to the local one
    (same bytes, same page size, so the block bbox overlay is the same). Prints counts and
    timings, never the link itself."""
    import shutil
    import tempfile
    global SOURCE
    if not PS.link_allowed(link):
        print("not a SharePoint/OneDrive folder link (https://<tenant>.sharepoint.com/…)")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="biblica-pdf-test-"))
    local_folders = [d for d in BOOK_DIRS if (ROOT / d).is_dir()]
    try:
        cfg = PS.Config(tmp / "web.json")
        cfg.save({"pdf_source_link": link, "pdf_source_mode": "remote"})
        SOURCE = PS.PdfSource(config=cfg, cache=PS.PdfCache(tmp / "cache"), refs=library_refs,
                              local_disabled=True)
        print(f"link {PS.mask_link(link)}; local book folders on disk: {', '.join(local_folders) or 'none'}")
        t = time.perf_counter()
        try:
            SOURCE.refresh(force=True)
        except Exception as e:  # noqa: BLE001
            print(f"FAILED to open or list the folder: {type(e).__name__}: {e}")
            return 1
        sm = SOURCE.summary()
        print(f"open + list: {time.perf_counter() - t:.1f} s; {sm['files']} files ({sm['pdfs']} PDFs) in "
              f"{sm['folders']} subfolders; matched {sm['matched']} (by name only {sm['by_name']}), library "
              f"books missing {sm['missing']}, unmatched PDFs {sm['unmatched']}, size mismatch {sm['size_mismatch']}")
        for r in sm["unmatched_sample"][:5]:
            print(f"  unmatched: {r}")
        m = SOURCE.matched["matched"]
        if not m:
            print("no PDF in the folder matches a library book: check that the folder holds the book "
                  "folders or the PDFs with their original file names")
            return 1
        lib = M.books()
        if book:
            picks = [M.resolve(book)]
            if picks[0].book_id not in m:
                print(f"{book}: not in the shared folder")
                return 1
        else:
            by_size = sorted(m, key=lambda k: m[k].size)
            small = [k for k in by_size if 3e6 <= m[k].size <= PS.WHOLE_MAX] or by_size
            picks = [lib[small[len(small) // 2]]]
            if by_size[-1] != picks[0].book_id:
                picks.append(lib[by_size[-1]])
        rows = []
        for b in picks:
            f = m[b.book_id]
            n_pages = int(b.meta.get("pages") or page)
            idx = min(page, n_pages) - 1
            label = f"{b.book_id} ({f.size / 1e6:.1f} MB, pdf page {idx + 1})"
            res = {}
            for how in ("range", "whole"):
                shutil.rmtree(SOURCE.cache.root, ignore_errors=True)
                RENDER._cache.clear()
                t = time.perf_counter()
                try:
                    if how == "range":       # in-process, to count the requests
                        try:
                            png, w, h = render_worker.render(SOURCE.range_spec(b.book_id), idx, 1100)
                        except PermissionError:
                            SOURCE.reopen()
                            png, w, h = render_worker.render(SOURCE.range_spec(b.book_id), idx, 1100)
                        got = render_worker.STATS.get("bytes", 0)
                        nreq = render_worker.STATS.get("requests", 0)
                    else:
                        SOURCE.download_whole(b.book_id, b.meta.get("sha256"))
                        png, w, h = RENDER.render(SOURCE.cache.whole(b.book_id), idx, 1100, key="t")
                        got = f.size
                        nreq = 1
                except Exception as e:  # noqa: BLE001
                    print(f"{label} {how}: FAILED {type(e).__name__}: {e}")
                    continue
                dt = time.perf_counter() - t
                res[how] = (png, w, h)
                rows.append((label, how, dt, got))
                print(f"{label} {how:5}: first page in {dt:.2f} s, {nreq} requests, {got / 1e6:.1f} MB read "
                      f"({100 * got / f.size:.0f}% of the file)")
            if len(res) == 2:
                same = res["range"][0] == res["whole"][0]
                print(f"{label}: Range and whole images identical: {'yes' if same else 'NO'}")
            lp = pdf_path(b)
            if lp is not None and res:
                png, w, h = RENDER.render(lp, idx, 1100, key="local")
                ok = all(r[0] == png and (r[1], r[2]) == (w, h) for r in res.values())
                bj = book_json(b) or {}
                pg = (bj.get("pages") or {}).get(idx + 1) or {}
                nb = sum(1 for x in pg.get("blocks") or [] if x.get("bbox"))
                print(f"{label}: identical to the local PDF (image bytes and page size {w:.0f}x{h:.0f} pt, "
                      f"so the {nb} block bboxes land the same): {'yes' if ok else 'NO'}")
        ok = bool(rows)
        print("RESULT:", "OK" if ok else "FAILED")
        return 0 if ok else 1
    finally:
        if not keep:
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print(f"cache kept in {tmp}")


TOKEN_FILE = Path.home() / ".config" / "biblica" / "web-token"


def public_hosts_from(cli: list[str]) -> tuple[str, ...]:
    """Public hosts from --public-host, BIBLICA_WEB_PUBLIC_HOSTS (comma list) and
    `public_hosts` in ~/.config/biblica/web.json."""
    hosts = list(cli)
    hosts += [h.strip() for h in (os.environ.get("BIBLICA_WEB_PUBLIC_HOSTS") or "").split(",") if h.strip()]
    cfg = PS.Config().load().get("public_hosts") or []
    hosts += [str(h) for h in cfg if isinstance(cfg, list)]
    out = []
    for h in hosts:
        h = h.strip().lower()
        if h and h not in out and h not in LOCAL_HOSTS:
            out.append(h)
    return tuple(out)


def read_config_token() -> str | None:
    """The access key from `web_token` in ~/.config/biblica/web.json (written by
    tools/tunnel.sh, mode 0600); ignored when the file is readable by others."""
    p = PS.Config().path
    try:
        if not OSC.private_mode_ok(p):
            print(f"ignoring web_token in {p}: readable by others (chmod 600 {p})", file=sys.stderr)
            return None
    except OSError:
        return None
    v = PS.Config().load().get("web_token")
    return str(v).strip() if v else None


def read_token_file(path: Path | None = None) -> str | None:
    """The access key from ~/.config/biblica/web-token (BIBLICA_WEB_TOKEN_FILE), only when the
    file is readable by its owner alone."""
    p = Path(os.environ.get("BIBLICA_WEB_TOKEN_FILE") or path or TOKEN_FILE).expanduser()
    try:
        if not OSC.private_mode_ok(p):
            print(f"ignoring {p}: readable by others (chmod 600 {p})", file=sys.stderr)
            return None
        return p.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def check_public_token(token: str | None) -> str | None:
    if not token:
        return ("no access key: run tools/tunnel.sh key (writes web_token to ~/.config/biblica/web.json), "
                "or set BIBLICA_WEB_TOKEN")
    if len(token) < MIN_PUBLIC_TOKEN:
        return f"the access key has {len(token)} characters; public mode needs at least {MIN_PUBLIC_TOKEN}"
    return None


class Running:
    """How many requests are being answered now."""
    def __init__(self):
        self.n, self._lock = 0, threading.Lock()

    def count(self, method):
        def run(handler):
            with self._lock:
                self.n += 1
            try:
                return method(handler)
            finally:
                with self._lock:
                    self.n -= 1
        return run


RUNNING = Running()


def chat_active() -> int:
    """AI answers being written; one goes on while the phone that asked is locked (no request open)."""
    svc = getattr(CHAT, "SERVICE", None)
    return svc.active() if svc is not None and hasattr(svc, "active") else 0


def drain_seconds() -> float:
    """BIBLICA_DRAIN_S: how long a stop waits for running requests (default 0: stop at once)."""
    try:
        return min(300.0, max(0.0, float(os.environ.get("BIBLICA_DRAIN_S") or 0)))
    except ValueError:
        return 0.0


class Server(ThreadingHTTPServer):
    """ThreadingHTTPServer that cannot share its port: on Windows SO_REUSEADDR lets a second
    process bind the same port (both would get requests), so it uses SO_EXCLUSIVEADDRUSE."""
    daemon_threads = True
    allow_reuse_address = not OSC.WINDOWS
    # socketserver's default listen backlog is 5: a page load opens about a dozen connections at
    # once, and when the accept loop is slow (a busy machine) macOS resets the overflow
    # (ERR_CONNECTION_RESET on static files, seen by the parallel e2e run of P8.5m)
    request_queue_size = 128

    def drain(self, seconds: float) -> int:
        """P8.48: take no new connection and give running requests up to `seconds` to finish, so that a restart
        does not cut off a search. Idle keep-alive connections do not count. Returns how many were still running."""
        with contextlib.suppress(Exception):
            self.server_close()
        end = time.monotonic() + seconds
        while (left := RUNNING.n + chat_active()) and time.monotonic() < end:
            time.sleep(0.1)
        return left

    def server_bind(self):
        import socket
        if OSC.WINDOWS and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def utf8_reexec(argv) -> int | None:
    """Windows: run again in Python's UTF-8 mode (-X utf8) unless it is on, so every text file,
    pipe and console line is UTF-8 (cp1252 cannot hold Greek). Returns the child's exit code."""
    if not OSC.WINDOWS or sys.flags.utf8_mode or os.environ.get("BIBLICA_NO_UTF8_REEXEC") == "1":
        return None
    import subprocess
    env = dict(os.environ, PYTHONUTF8="1")
    try:
        return subprocess.call([sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
                                *(sys.argv[1:] if argv is None else argv)], env=env)
    except KeyboardInterrupt:
        return 0


def self_check() -> dict:
    """What the server needs at run time on this machine (P8.5a; the CI and the installer's
    self-test call `--self-check`): Python, SQLite with FTS5 and loadable extensions,
    sqlite-vec, torch and its device, transformers, pypdfium2, citeproc, ripgrep, paths."""
    out: dict = {"python": sys.version.split()[0], "platform": sys.platform,
                 "utf8_mode": bool(sys.flags.utf8_mode), "sqlite": sqlite3.sqlite_version}
    c = sqlite3.connect(":memory:")
    try:
        c.execute("create virtual table t using fts5(x)")
        out["fts5"] = True
    except sqlite3.Error as e:
        out["fts5"] = f"missing: {e}"
    try:
        import sqlite_vec
        c.enable_load_extension(True)
        sqlite_vec.load(c)
        out["sqlite_vec"] = c.execute("select vec_version()").fetchone()[0]
    except Exception as e:  # noqa: BLE001
        out["sqlite_vec"] = f"missing: {type(e).__name__}: {e}"
    c.close()
    for mod in ("numpy", "torch", "transformers", "pypdfium2", "PIL", "citeproc", "pybtex", "requests"):
        try:
            m = __import__(mod)
            out[mod] = getattr(m, "__version__", None) or getattr(m, "V_PYPDFIUM2", None) or True
        except Exception as e:  # noqa: BLE001
            out[mod] = f"missing: {type(e).__name__}: {e}"
    try:
        import torch
        dev, fp16 = OSC.pick_device(torch)
        out["device"] = dev
        out["dtype"] = "fp16" if fp16 else "fp32"
        out["torch_threads"] = OSC.torch_threads()
    except Exception as e:  # noqa: BLE001
        out["device"] = f"unknown: {e}"
    out["rg"] = LS.rg_path()
    out["claude"] = OSC.find_exe("claude", "BIBLICA_CHAT_CLAUDE")
    out["paths"] = M.data_paths()
    out["app_version"] = APP_VERSION
    out["data_version"] = M.data_version()
    import sysconfig
    site = Path(sysconfig.get_paths()["purelib"])
    out["env"] = str(Path(sys.prefix))
    out["env_mb"] = round(sum(f.stat().st_size for f in site.rglob("*") if f.is_file()) / 1e6)
    need = [k for k in ("fts5", "sqlite_vec", "numpy", "torch", "transformers", "pypdfium2")
            if isinstance(out.get(k), str) and out[k].startswith("missing")]
    out["ok"] = not need
    out["missing"] = need
    return out


def main(argv=None) -> int:
    code = utf8_reexec(argv)
    if code is not None:
        return code
    OSC.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=os.environ.get("BIBLICA_WEB_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("BIBLICA_WEB_PORT", "8770")))
    ap.add_argument("--no-preload", action="store_true", help="load the models on the first query")
    ap.add_argument("--no-chat", action="store_true", help="turn off the Ask chatbot (P8.3d, claude -p)")
    ap.add_argument("--pdf-source-test", metavar="LINK",
                    help="check a OneDrive/SharePoint folder link (list, match, time the first page) and exit")
    ap.add_argument("--pdf-source-book", metavar="BOOK", help="with --pdf-source-test: the book to time")
    ap.add_argument("--pdf-source-page", type=int, default=10, help="with --pdf-source-test: pdf page (10)")
    ap.add_argument("--keep-cache", action="store_true", help="with --pdf-source-test: keep the temp cache")
    ap.add_argument("--public-host", action="append", default=[], metavar="HOSTNAME",
                    help="public mode (P8.3c): also accept this Host, as sent through a Cloudflare tunnel "
                         "(repeatable; '*.trycloudflare.com' for a quick tunnel). Open, no key (decision 0051)")
    ap.add_argument("--require-key", action="store_true",
                    help="public mode: require the access key (/login), as under decision 0050; also "
                         "'\"require_key\": true' in ~/.config/biblica/web.json or BIBLICA_WEB_REQUIRE_KEY=1")
    ap.add_argument("--self-check", action="store_true",
                    help="print what the server needs on this machine (JSON) and exit (1 if something is missing)")
    a = ap.parse_args(argv)
    if a.self_check:
        res = self_check()
        print(json.dumps(res, indent=1, ensure_ascii=False))
        return 0 if res["ok"] else 1
    if a.pdf_source_test:
        return pdf_source_test(a.pdf_source_test, a.pdf_source_book, a.pdf_source_page, a.keep_cache)
    if not loopback(a.host):
        print(f"refusing to bind {a.host}: v0 serves this Mac only (decision 0041)", file=sys.stderr)
        return 2
    token = os.environ.get("BIBLICA_WEB_TOKEN") or None
    public = public_hosts_from(a.public_host)
    require_key = bool(a.require_key or os.environ.get("BIBLICA_WEB_REQUIRE_KEY") == "1"
                       or PS.Config().load().get("require_key") is True)
    if public and require_key:
        if not token:
            token = read_config_token() or read_token_file()
        problem = check_public_token(token)
        if problem:
            print(f"refusing public mode with --require-key: {problem}", file=sys.stderr)
            return 2
    rg = LS.rg_path()                     # rg.exe on Windows (winget), Homebrew on the Mac
    if rg:
        os.environ.setdefault("RG", rg)
    else:
        log("ripgrep not found: rg and hybrid search fall back to Python re (slow)")
    stop_on_signals()                     # P8.5o: before anything starts a worker
    with contextlib.redirect_stdout(sys.stderr):
        app = App(preload=not a.no_preload)
    if not a.no_chat:
        CHAT.configure(CHAT.ChatService(CHAT.make_tool_runner(M, SEARCH_LOCK, app.ready),
                                        port=a.port, mcp_instructions=M.INSTRUCTIONS))
        CHAT.SERVICE.files.keep_pruned()          # files go after 7 days even if none is made
    run_tool = CHAT.make_tool_runner(M, SEARCH_LOCK.bot, app.ready, wait_s=3, busy_s=20,
                                     caller=MCP.CALLER)

    def library(name: str, arguments: dict) -> dict:
        fn, args, kwargs = TOOLS.to_call(name, arguments)
        return run_tool(fn, args, kwargs)

    def mcp_tool(name: str, arguments: dict) -> dict:       # MCP for OpenMausBot: mcp_http.py
        with M.pinned():
            if name in MA.TOOLS_APP:                        # the page view (mcp_app.py)
                return MA.run(name, arguments, M, app, passage_words, links)
            out = MX.run(name, arguments, M, app, CHAT.SERVICE, library, links, is_bible_text)
            return MCP.add_links(out, links, M.books())
    links = MCP.link_base(public)
    MCP.start(mcp_tool, log=log, extra=MX.specs(CHAT.SERVICE is not None))
    handler = make_handler(app, token, public, require_key)
    handler.do_GET, handler.do_POST = RUNNING.count(handler.do_GET), RUNNING.count(handler.do_POST)
    srv = Server((a.host, a.port), handler)
    print(f"Biblica: http://{a.host}:{a.port}/" + ("  (token on)" if token else "")
          + (f"  public hosts: {', '.join(public)} "
             + ("(sign-in required there)" if require_key else "(open, no key: decision 0051)") if public else ""),
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        if (wait := drain_seconds()) and (left := srv.drain(wait)):
            log(f"stopping with {left} requests still running after {wait:.0f} s")
    finally:
        shutdown()
        with contextlib.suppress(Exception):
            srv.server_close()
    return 0


def shutdown() -> None:
    """Stop every process the server started (P8.5o): the page-image workers and the chat's
    running `claude` turns. Runs at SIGTERM/SIGINT (through `stop_on_signals`) and at exit;
    a second call does nothing."""
    RENDER.close()
    svc = getattr(CHAT, "SERVICE", None)
    if svc is not None and hasattr(svc, "close"):
        with contextlib.suppress(Exception):
            svc.close()


def stop_on_signals() -> None:
    """SIGTERM (launchd, tests, the updater) and SIGHUP end the server like Ctrl-C: the default
    action would kill the process at once and skip `shutdown`, leaving its workers behind."""
    import atexit
    import signal

    stopping = []

    def stop(signum, frame):
        if stopping:                      # a second signal (uv forwards the group's own) must not
            return                        # interrupt `shutdown` halfway
        stopping.append(signum)
        raise KeyboardInterrupt
    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            with contextlib.suppress(ValueError, OSError):    # not the main thread
                signal.signal(sig, stop)
    atexit.register(shutdown)
    watch_parent_pid(os.environ.get("BIBLICA_WEB_PARENT_PID"))


def watch_parent_pid(pid: str | None) -> None:
    """BIBLICA_WEB_PARENT_PID (tests and the CI, P8.5o): stop this server like SIGTERM does when
    that process is gone, so a test run killed before its teardown leaves no server behind."""
    if not (pid or "").isdigit() or OSC.WINDOWS:
        return
    import signal

    def watch() -> None:
        while True:
            time.sleep(2)
            try:
                os.kill(int(pid), 0)
            except ProcessLookupError:
                log(f"parent process {pid} is gone: stopping")
                os.kill(os.getpid(), signal.SIGTERM)
                return
            except OSError:
                pass
    threading.Thread(target=watch, name="watch-parent", daemon=True).start()


if __name__ == "__main__":
    raise SystemExit(main())
