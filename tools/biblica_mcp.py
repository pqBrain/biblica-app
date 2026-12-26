# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "mcp>=1.9,<2",
#   "numpy>=1.26",
#   "sqlite-vec>=0.1.6",
#   "torch>=2.3",
#   "transformers>=4.44",
# ]
# ///
"""Biblica MCP server (P8.1, decision 0025; agentic tools P8.1b): the markdown library as
tools for Claude Desktop, Claude Code, Codex or any MCP client. Everything stays on this machine.

    uv run tools/biblica_mcp.py            # stdio server (what an MCP client starts; default)
    uv run tools/biblica_mcp.py --http     # streamable HTTP at http://127.0.0.1:8765/mcp
    uv run tools/biblica_mcp.py --check    # print library, index and Bible-text status, exit

--http binds loopback only (decision 0041); BIBLICA_MCP_TOKEN=<secret> makes every request
need `Authorization: Bearer <secret>`; --port or BIBLICA_MCP_PORT moves the port.

Tools
    search(queries | query, ref, mode, gospel, lang, author, year_from, year_to, exclude_ids, k)
        1-3 wordings fused by RRF (P8.1b), each through semsearch.run_search: hybrid (default:
        bge-m3 + FTS5 BM25, weighted RRF), rerank (hybrid + bge-reranker-v2-m3), rg (exact
        words, references in any language, accent-insensitive Greek) or semantic. `ref` keeps
        passages citing or commenting a verse range (verse index); `exclude_ids` drops chunks
        already seen. Compact hits: id (chunk id), book_id, author, short title, year, printed
        and pdf page, a 300-character snippet, refs cited in the chunk, passage, cite.
    read(chunk_id, neighbours | book, printed_page | pdf_page, context_pages, line)
                           a hit's chunk whole with up to 2 neighbour chunks either side, or
                           one page with at most 1 page either side
    positions(claim, queries, ref, k_authors, …)
                           best passage per author for a claim (P6.10 seed), by relevance
    passage_map(ref)       books that cover a verse range (front matter `covers` when present,
                           catalog `covers_range`, the `gospel` field) and books whose text
                           cites it (verse index, else libsearch + bibleref)
    bible_text(ref, versions)
                           verses from the local open Bible texts (build/open/verses.sqlite,
                           imported by tools/corpus/import_open.py); `not_available` when absent
    cite(book, page | pdf_page, style, ref)
                           full note, short note and bibliography entry (tools/cite.py) in
                           Chicago (default) or Biblicum (Pontifical Biblical Institute) style;
                           `ref` also formats a Bible reference in that style
    word_study(word, k, gospel, lang)
                           a Greek or Hebrew word's lemma, gloss, corpus forms with counts and
                           top passages (P7.3, tools/lemmas.py); `search` expands such words to
                           their lemma's forms by default (`lemma=false` turns it off)
    names(name, ref)       a biblical proper name in any form to the UBKT 2025 Vietnamese form,
                           with every person or place of that name (P8.6, tools/names.py)

Importable helpers (stable for tools/webapp/, P8.3a): tool_search, tool_read, tool_positions,
tool_word_study,
tool_passage_map, tool_bible_text, tool_cite, tool_citations, tool_names, norm_queries, rank_index, format_hits,
compact_hit, chunk_refs, read_chunks, books, resolve, short_cite. tool_search keeps its old
positional arguments; the P8.1b ones are keyword-only (queries, exclude_ids, compact).

Rules: the embedding model loads on the first semantic or hybrid call, not at start; no tool
returns a whole book; nothing here writes to the library, the index or the catalog. Paths can be
moved with BIBLICA_LIBRARY, BIBLICA_INDEX, BIBLICA_CATALOG and BIBLICA_VERSES (used by tests).
Verse index (P6.5, `tools/verse_index.py build`): `search(ref=…)` filters to passages citing
or commenting a verse range, and `passage_map` reads it instead of scanning the library (on by
default since P6.3c, decision 0038; BIBLICA_REF_INDEX=0 turns the passage_map lookup off,
BIBLICA_REF_INDEX_FILE moves the file). When the file is missing or stale both warn on stderr
and fall back: passage_map scans the library, search(ref=…) searches the reference as text.
The hybrid lexical side is FTS5 BM25 (semsearch LEX_DEFAULT, falls back to rg when
`<index>.fts5.sqlite` is missing or stale).
RG=/path/to/rg makes rg and hybrid search fast (without ripgrep, Python `re` reads the library:
about 4x slower). BIBLICA_PRELOAD=1 loads the embedder and the reranker in a background thread at start (off by
default; both stay loaded for the life of the server, and query vectors are cached), BIBLICA_THREADS sets CPU threads for the model (default 2).
Front-matter fields that later phases add (`covers`, `genre`) are read when present and
ignored when absent.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
from bisect import bisect_right
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import libsearch as LS  # noqa: E402
from oscompat import chunk_counts, ro_uri, torch_threads  # noqa: E402

SNIPPET = 400
MAX_K = 50
MAX_CONTEXT = 1                 # pages either side: read returns at most 3 pages
PAGE_CHARS = 12_000             # cap per page in read (a page without markers can be long)
MAX_VERSES = 120                # per version in bible_text
GOSPEL_NAME = {"Matt": "Matthew", "Mark": "Mark", "Luke": "Luke", "John": "John"}
DEFAULT_VERSIONS_NT = ["sblgnt", "vulgate_clementine", "kjv"]
DEFAULT_VERSIONS_OT = ["wlc", "lxx_brenton", "vulgate_clementine", "kjv"]
NT_BOOKS = set("Matt Mark Luke John Acts Rom 1Cor 2Cor Gal Eph Phil Col 1Thess 2Thess 1Tim 2Tim "
               "Titus Phlm Heb Jas 1Pet 2Pet 1John 2John 3John Jude Rev".split())

INSTRUCTIONS = """\
Biblica is a private library of Bible commentaries and studies (mostly on the Gospels, in
English, Italian, French and German, also Spanish, Latin, Vietnamese and others) plus open Bible
texts.
Answer research questions from it, the way a careful exegete would.

Search (tool `search`):
- Give 2-3 wordings in `queries` (fused in one call): the question in its own words, the
  terms a commentary would print (technical terms, Greek words, the pericope name), and a
  translation. Questions in Vietnamese or another language not in the corpus: write the
  wordings in the corpus languages (English plus Italian, French or German), not only the
  user's language.
- `ref` ("Mk 4,26-29", "Mt 2:13") keeps passages that cite or comment that range; add it
  whenever the question names verses. `mode` "hybrid" (default) or "rerank" (better order,
  ~2 s slower: use it when the top hits look off).
- If the hits miss, search again with the vocabulary of the passages you did find (their
  terms, names, Greek words), another corpus language, or a filter (gospel, author, lang,
  year), passing the ids already seen in `exclude_ids`. Two or three rounds at most.
- A simple lookup (one verse, one author's view, one word) needs one search and one read;
  stop there when it answers the question.
- `positions(claim)` gives the best passage per author, to find who agrees or differs.

Read before citing (tool `read`):
- Read every passage you cite whole: `read(chunk_id=<hit id>, neighbours=1)` returns the
  hit's chunk with the chunks before and after it. A snippet is not enough to cite.

Answer:
- Answer in the user's language (Vietnamese question: Vietnamese answer). Quote the source
  briefly in its original language, then translate it into the user's language when they
  differ. Keep author names, titles and Greek or Hebrew words as printed.
- In Vietnamese, write biblical names and book abbreviations in the UBKT 2025 standard
  (Cẩm nang tên riêng, Ủy ban Kinh Thánh): Giêsu, Kitô, Messia, Maria, Giuse, Gioan, Phêrô,
  Anrê, Giacôbê, Philiphê, Tôma, Matthêu, Marcô, Luca, Phaolô, Giuđa, Hêrôđê, Philatô, Caipha,
  Môsê, Abraham, Isaac, Giacob, Đavid, Êlia, Isaia, Giêrusalem, Galilê, Giuđê, Samari,
  Nazaret, Bethlêhem, Capharnaum, Giorđan, Israel, Pharisêu; references as Mc 4,26-29,
  Mt 16,18, 2 Sb 9,14. For any other name, use the `names` tool when you have it.
- Cover every part of the question; say which part the library does not answer.
- Cite every claim with the Chicago short note and the PRINTED page, e.g. Marcus, Mark 1–8,
  179: the hit's `cite` field. `cite` gives the full note and the bibliography entry. Chicago
  (CMOS 18) is the default; when the user asks for the Biblicum (Pontifical Biblical
  Institute) style, call `cite(..., style="biblicum")` and write its forms (MARCUS, Mark 1–8,
  179; Bible references as Mk 1,16-20).
  A printed page that is null or "?" is unknown: cite the pdf page and say so. Never invent
  a page, an author or a quotation.
- If the library does not support an answer, say "not found in the library" (in the user's
  language, e.g. "không tìm thấy trong thư viện"); do not fill the gap from general
  knowledge.
- Quote briefly (a sentence or two): the books are copyrighted.
- `passage_map(ref)` lists the books that treat a verse range; `bible_text(ref)` gives the
  Greek, Hebrew, Latin and English text; `word_study(word)` gives a Greek or Hebrew word's
  lemma, gloss, the forms found in the library and passages using them."""

PROMPT = """{instructions}

Question: {question}

Work plan: (1) split the question into its parts; (2) search with 2-3 wordings in the corpus
languages (add `ref` when verses are named); (3) read the best hits whole with
read(chunk_id, neighbours=1); (4) search again with the passages' own vocabulary for any part
still uncovered, excluding ids already seen; (5) answer in the language of the question, every
claim with author, short title and printed page, original quote plus translation. If nothing
supports an answer, say "not found in the library" (in the language of the question)."""



# ---------------------------------------------------------------- data state (P8.5a reload)
#
# Every data path and every cache built from the data (book list, path map, verse index
# connection, ref_hits) belongs to one DataState. `reload_state()` (the web server's
# /api/_reload) builds a new state, checks it, and swaps it in atomically; a request pinned to
# the old state (`pinned()`) finishes on it, and the old state's handles are closed when the
# last such request ends. Paths: an explicit path of the state (from a reload), else the
# environment (BIBLICA_LIBRARY, BIBLICA_INDEX, ...), else the data root (BIBLICA_DATA, else
# the checkout).

DATA_KEYS = {"library": ("BIBLICA_LIBRARY", "library"),
             "index": ("BIBLICA_INDEX", "build/index/semsearch.sqlite"),
             "catalog": ("BIBLICA_CATALOG", "build/catalog.sqlite"),
             "verses": ("BIBLICA_VERSES", "build/open/verses.sqlite"),
             "refs": ("BIBLICA_REF_INDEX_FILE", None)}


@dataclass(eq=False)
class DataState:
    gen: int = 0
    root: Path | None = None                      # data root of a reload (None: env/checkout)
    paths: dict = field(default_factory=dict)     # explicit paths of a reload
    use_env: bool = True                          # False after a reload that named a data root
    created: float = field(default_factory=time.time)
    info: dict = field(default_factory=dict)      # what the checks of a reload found
    books: dict | None = None
    by_rel: dict | None = None
    refs: tuple | None = None                     # (stamp, verse index connection or None)
    ref_hits: dict = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock)
    pins: int = 0
    retired: bool = False
    reloaded_at: float | None = None              # set when /api/_reload made it live
    closed: bool = False

    def close(self) -> None:
        """Close what this state opened (after it was swapped out and its last request ended)."""
        with self.lock:
            if self.closed:
                return
            self.closed = True
            if self.refs and self.refs[1] is not None:
                with contextlib.suppress(Exception):
                    self.refs[1].close()
            self.refs, self.books, self.by_rel = None, None, None
            self.ref_hits.clear()
        if self.retired:
            _forget_old(self)


_STATE = DataState()
_STATE_LOCK = threading.Lock()
_PIN = threading.local()


def state() -> DataState:
    """The state this thread is pinned to, else the live one."""
    return getattr(_PIN, "s", None) or _STATE


@contextlib.contextmanager
def pinned(s: DataState | None = None):
    """Run the block on one data state (the live one by default): a reload during the block
    does not change the files it reads. A nested pin without a state keeps the outer one; a
    nested pin on another state (a reload checking its new state) switches for the block."""
    prev = getattr(_PIN, "s", None)
    if prev is not None and (s is None or s is prev):
        yield prev
        return
    with _STATE_LOCK:
        s = s or _STATE
        s.pins += 1
    _PIN.s = s
    try:
        yield s
    finally:
        _PIN.s = prev
        with _STATE_LOCK:
            s.pins -= 1
            done = s.retired and s.pins == 0
        if done:
            s.close()


def data_root(s: DataState | None = None) -> Path:
    s = s or state()
    if s.root is not None:
        return s.root
    v = os.environ.get("BIBLICA_DATA")
    return Path(v).expanduser() if v else ROOT


def _data_path(key: str, s: DataState | None = None) -> Path:
    s = s or state()
    env, default = DATA_KEYS[key]
    if key in s.paths:
        return Path(s.paths[key])
    v = os.environ.get(env) if s.use_env else None
    if v:
        return Path(v).expanduser()
    if default is None:                           # refs: next to the index
        import verse_index as VI
        return VI.refs_path(_data_path("index", s))
    return data_root(s) / default


def lib_dir() -> Path:
    return _data_path("library")


def index_db() -> Path:
    return _data_path("index")


def catalog_db() -> Path:
    return _data_path("catalog")


def verses_db() -> Path:
    return _data_path("verses")


def ref_index_db() -> Path:
    """The verse index (P6.5, tools/verse_index.py): `<index>.refs.sqlite` next to the index."""
    return _data_path("refs")


def _lib_root() -> Path | None:
    """The folder holding `library/` (the index stores `library/…` paths), for semsearch."""
    lib = lib_dir()
    return lib.parent if lib.name == "library" else None


def data_paths(s: DataState | None = None) -> dict[str, str]:
    s = s or state()
    with pinned(s):
        return {k: str(_data_path(k)) for k in DATA_KEYS} | {"root": str(data_root())}


class ReloadError(RuntimeError):
    """The new data state failed its checks; the live state is kept."""


def _index_counts(idx: Path) -> tuple[int, int, int]:
    """(chunks, largest chunk id, files) of an index, read-only, without sqlite-vec."""
    c = sqlite3.connect(ro_uri(idx), uri=True)
    try:
        n, mx = chunk_counts(c)
        nf = c.execute("select count(*) from files").fetchone()[0]
        return n, mx, nf
    finally:
        c.close()


def data_version(s: DataState | None = None) -> str | None:
    """The data version: `data_version` of `<data root>/manifest.json` (P8.5c), else a stamp of
    the index (modification time and chunk count), else None."""
    s = s or state()
    if "data_version" in s.info:
        return s.info["data_version"]
    with pinned(s):
        man = data_root() / "manifest.json"
        try:
            v = json.loads(man.read_text(encoding="utf-8")).get("data_version")
            if v:
                return str(v)
        except (OSError, ValueError, AttributeError):
            pass
        idx = index_db()
        try:
            n, _, _ = _index_counts(idx)
            t = time.strftime("%Y%m%dT%H%M%S", time.gmtime(idx.stat().st_mtime))
            return f"index-{t}Z-{n}"
        except (OSError, sqlite3.Error):
            return None


def next_state(index=None, catalog=None, library=None, verses=None, refs=None, data=None,
               reset: bool = False) -> DataState:
    """A new data state (not yet live): the live one's paths with the given ones changed.
    `data` names a data root (and drops explicit and environment paths); `reset` goes back to
    the environment and the checkout. Giving `index` alone makes the verse index follow it."""
    cur = _STATE
    if reset:
        st = DataState()
    elif data:
        st = DataState(root=Path(data).expanduser(), use_env=False)
    else:
        st = DataState(root=cur.root, paths=dict(cur.paths), use_env=cur.use_env)
        if index and not refs:
            st.paths.pop("refs", None)
    for k, v in (("index", index), ("catalog", catalog), ("library", library),
                 ("verses", verses), ("refs", refs)):
        if v:
            st.paths[k] = Path(v).expanduser()
    return st


def check_state(st: DataState) -> dict:
    """Open and check the files of a new data state (raises ReloadError). Missing optional
    files (FTS5, verse index, lemmas, catalog, Bible texts) are warnings; present but stale
    or unreadable ones are errors, since they mean a half-finished swap."""
    import semsearch as S
    import verse_index as VI
    import lemmas as LM
    warns: list[str] = []
    t0 = time.perf_counter()
    with pinned(st):
        idx, lib = index_db(), lib_dir()
        if not idx.is_file():
            raise ReloadError(f"no index at {idx}")
        try:
            n, mx, nf = _index_counts(idx)
        except sqlite3.Error as e:
            raise ReloadError(f"index {idx} unreadable: {e}") from None
        # P8.31 (decision 0144): the vectors are the `.vecq` side file (fp16 + bits); an index
        # from before keeps its float32 `vec` table, checked when present
        f32 = False
        try:
            c = sqlite3.connect(ro_uri(idx), uri=True)
            try:
                f32 = S.has_f32(c)
                if f32:
                    import sqlite_vec
                    c.enable_load_extension(True)
                    sqlite_vec.load(c)
                    c.enable_load_extension(False)
                    c.execute("select rowid from vec limit 1").fetchall()
            finally:
                c.close()
        except ImportError:
            warns.append("sqlite-vec not installed: float32 vectors not checked")
        except (sqlite3.Error, AttributeError) as e:
            raise ReloadError(f"index {idx}: vector table unreadable: {e}") from None
        vq = S.vecq_path(idx)
        if vq.exists():
            try:
                q = sqlite3.connect(ro_uri(vq), uri=True)
                try:
                    vm = {k: json.loads(v) for k, v in q.execute("select k, v from meta")}
                    q.execute("select id from f16 limit 1").fetchall()
                    q.execute("select id from bits limit 1").fetchall()
                finally:
                    q.close()
            except (sqlite3.Error, ValueError) as e:
                raise ReloadError(f"{vq.name} unreadable: {e}") from None
            if vm.get("version") != S.VECQ_VERSION or (vm.get("chunks"), vm.get("max_id")) != (n, mx):
                msg = f"{vq.name} is stale ({vm.get('chunks')} chunks, index {n})"
                if not f32:
                    raise ReloadError(msg)
                warns.append(f"{msg}: exact KNN")
        elif f32:
            warns.append(f"no {vq.name}: exact KNN")
        else:
            raise ReloadError(f"index {idx}: no vectors (no float32 `vec` table and no {vq.name})")
        fts = S.fts_path(idx)
        if fts.exists():
            try:
                S.fts_connect(str(idx)).close()
            except (S.FtsMissing, sqlite3.Error) as e:
                raise ReloadError(str(e)) from None
        else:
            warns.append(f"no FTS5 table {fts.name}: lexical search uses rg")
        refs = ref_index_db()
        if refs.exists():
            try:
                st.refs = ((str(idx), idx.stat().st_mtime, str(refs), refs.stat().st_mtime),
                           VI.open_index(idx, refs))
            except (VI.StaleIndex, sqlite3.Error) as e:
                raise ReloadError(str(e)) from None
        else:
            warns.append(f"no verse index {refs.name}: hits carry no refs")
        lmp = LM.corpus_path(idx)
        if lmp.exists():
            if LM.open_for(idx) is None:
                raise ReloadError(f"lemma table {lmp} is stale or unreadable")
        else:
            warns.append(f"no lemma table {lmp.name}: lemma search off")
        if not lib.is_dir():
            raise ReloadError(f"no library folder at {lib}")
        bs = books()
        if not bs:
            raise ReloadError(f"no book in the library at {lib}")
        rels = _by_rel()
        c = sqlite3.connect(ro_uri(idx), uri=True)
        try:
            unknown = sum(1 for (p,) in c.execute("select path from files") if p not in rels)
        finally:
            c.close()
        if unknown:
            warns.append(f"{unknown} indexed files are not in the library")
        cat = catalog_db()
        if cat.exists():
            try:
                c = sqlite3.connect(ro_uri(cat), uri=True)
                c.execute("select count(*) from sqlite_master").fetchone()
                c.close()
            except sqlite3.Error as e:
                raise ReloadError(f"catalog {cat} unreadable: {e}") from None
        else:
            warns.append("no catalog: citations from the front matter only")
        if not verses_db().exists():
            warns.append("no Bible texts (verses.sqlite)")
        cg = citations_db()
        if cg.exists():
            try:
                c = sqlite3.connect(ro_uri(cg), uri=True)
                c.execute("select count(*) from cites").fetchone()
                c.close()
            except sqlite3.Error as e:
                raise ReloadError(f"citation graph {cg} unreadable: {e}") from None
        else:
            warns.append("no citation graph (citations.sqlite): citations tool off")
        st.info = {"chunks": n, "max_id": mx, "files": nf, "books": len(bs), "warnings": warns,
                   "paths": data_paths(st), "check_s": round(time.perf_counter() - t0, 2)}
        st.info["data_version"] = data_version(st)
    return st.info


def swap_state(st: DataState) -> DataState:
    """Make `st` the live state; the old one is closed when its last pinned request ends."""
    global _STATE
    with _STATE_LOCK:
        old = _STATE
        st.gen = old.gen + 1
        st.created = st.reloaded_at = time.time()
        _STATE = st
        old.retired = True
        done = old.pins == 0
    if done:
        old.close()
    return old


def _forget_old(old: DataState) -> None:
    """Drop process-wide caches of an index the live state no longer uses (lemma connection,
    semsearch's per-index samples and spans)."""
    import lemmas as LM
    import semsearch as S
    try:
        old_idx = str(_data_path("index", old))
        live_idx = str(_data_path("index", _STATE))
        keep = (_STATE.info.get("chunks"), _STATE.info.get("max_id")) if old_idx == live_idx else None
        if old_idx != live_idx:
            LM.forget(old_idx)
        S.forget_index(old_idx, keep)
    except Exception:  # noqa: BLE001  cleanup only
        pass


def ref_index_on() -> bool:
    """passage_map reads the verse index instead of scanning the library: on by default since
    P6.3c (decision 0038); BIBLICA_REF_INDEX=0 turns it off."""
    return os.environ.get("BIBLICA_REF_INDEX", "1").strip() != "0"


_WARNED: set[str] = set()


def warn(msg: str) -> None:
    """One stderr line per distinct message (stdout is the MCP channel)."""
    if msg not in _WARNED:
        _WARNED.add(msg)
        print(f"biblica_mcp: {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- books (front matter)

@dataclass
class Book:
    book_id: str
    path: Path                     # absolute, inside the library
    rel: str                       # `library/…` as the index stores it
    meta: dict = field(default_factory=dict)

    @property
    def authors(self) -> list[str]:
        return list(self.meta.get("author") or []) or list(self.meta.get("editor") or [])

    def brief(self) -> dict:
        m = self.meta
        out = {"book_id": self.book_id, "author": "; ".join(self.authors) or None,
               "title": m.get("title"), "year": m.get("year"), "lang": m.get("lang"),
               "source": m.get("source"), "path": self.rel}
        for k in ("subtitle", "volume", "genre", "covers"):
            if m.get(k):
                out[k] = m[k]
        return out


def rel_path(p: Path, lib: Path | None = None) -> str:
    """`library/<sub>/<file>.md` (forward slashes on every OS), the form the index stores."""
    return "library/" + p.relative_to(lib or lib_dir()).as_posix()


def reset() -> None:
    """Start a fresh data state from the environment and forget every cache (tests; a library
    re-render while the server runs). A pinned request keeps its own state."""
    global _STATE
    with _STATE_LOCK:
        old, _STATE = _STATE, DataState(gen=_STATE.gen + 1)
        old.retired = True
        done = old.pins == 0
    if done:
        old.close()
    _editions_at.cache_clear()
    file_pages.cache_clear()


def load_books(lib: Path) -> dict[str, Book]:
    out: dict[str, Book] = {}
    if lib.exists():
        for p in LS.lib_files(lib):
            m = LS.front(p)
            r = rel_path(p, lib)
            bid = str(m.get("book_id") or "") or r
            if bid in out:            # empty files share the sha of b"" (Libronix .txt)
                bid = r
            out[bid] = Book(bid, p, r, m)
    return out


def books() -> dict[str, Book]:
    """book_id -> Book for every library file; read once per data state (front matter only)."""
    s = state()
    with s.lock:
        if s.books is None:
            with pinned(s):
                s.books = load_books(lib_dir())
        return s.books


class ByRel(dict):
    """path -> Book; a path that matches no key exactly is also tried without letter case
    (LS.path_key)."""

    def __init__(self, exact: dict[str, Book]):
        super().__init__(exact)
        self.folded = {LS.path_key(k): v for k, v in exact.items()}

    def __missing__(self, k: str) -> Book:
        return self.folded[LS.path_key(k)]

    def get(self, k, default=None):
        return self[k] if k in self else default

    def __contains__(self, k) -> bool:
        return super().__contains__(k) or (isinstance(k, str) and LS.path_key(k) in self.folded)


def _by_rel() -> dict[str, Book]:
    """`library/…` and absolute path -> Book (an index built outside the checkout stores
    absolute paths)."""
    s = state()
    with s.lock:
        if s.by_rel is None:
            bs = books().values()
            out = {b.rel: b for b in bs}
            out.update({str(b.path): b for b in bs})
            out.update({b.path.as_posix(): b for b in bs})
            s.by_rel = ByRel(out)
        return s.by_rel


def resolve(book: str) -> Book:
    """A book by book_id, edition_id, or path (`library/…`, relative to the library, or
    absolute). Only files in the library resolve: no other path on disk can be read."""
    s = (book or "").strip().strip("`\"'")
    bs = books()
    if s in bs:
        return bs[s]
    for b in bs.values():
        if b.meta.get("edition_id") == s:
            return b
    if s:
        s2 = s.split(":")[0] if re.search(r"\.md:\d+$", s) else s       # `file.md:123` from rg
        cand = s2 if s2.startswith("library/") else "library/" + s2.lstrip("/")
        if cand in _by_rel():
            return _by_rel()[cand]
        try:
            p = Path(s2).resolve()
            lib = lib_dir().resolve()
            if p.is_relative_to(lib):
                r = "library/" + p.relative_to(lib).as_posix()
                if r in _by_rel():
                    return _by_rel()[r]
        except (OSError, ValueError):
            pass
    raise ValueError(f"unknown book {book!r}: give a book_id from a search hit, or a library path")


# ---------------------------------------------------------------- pages of one file

@dataclass
class Page:
    line: int                      # 1-based line of the marker
    printed: str | None
    pdf: int
    flags: list[str]


@lru_cache(maxsize=16)
def file_pages(path: Path, mtime: float) -> tuple[list[str], list[Page]]:
    lines = path.read_text(encoding="utf-8").split("\n")
    pages = []
    for i, line in enumerate(lines, 1):
        if line.startswith("<!-- p."):
            m = LS.MARKER_RE.match(line)
            if m:
                pages.append(Page(i, m.group(1) or None, int(m.group(2)),
                                  [x.strip() for x in m.group(3).split("|") if x.strip()]))
    return lines, pages


def load(path: Path) -> tuple[list[str], list[Page]]:
    return file_pages(path, path.stat().st_mtime)


def page_of_line(pages: list[Page], line: int) -> Page | None:
    i = bisect_right([p.line for p in pages], line) - 1
    return pages[i] if i >= 0 else None


# ---------------------------------------------------------------- citation

def _editions() -> dict:
    """Editions from the catalog, reloaded when the catalog file changes (P4.16b: an enrichment
    run shows up in citations without restarting the web service)."""
    db = catalog_db()
    if not db.exists():
        return {}
    st = db.stat()
    return _editions_at(str(db), st.st_mtime_ns, st.st_size)


@lru_cache(maxsize=2)
def _editions_at(db: str, mtime_ns: int, size: int) -> dict:
    import cite as C
    return {e.edition_id: e for e in C.load_editions(Path(db))}


def short_cite(b: Book, printed: str | None, pdf: int | None, style: str | None = None) -> str:
    """The short note of the catalog edition in `style` (Chicago by default, P8.7), plain text
    without the closing period: `Marcus, Mark 1–8, 179`. A printed page that is unknown gives
    the pdf page, said so. A book that is not in the catalog falls back to Author, Title (Year),
    p. N from the front matter."""
    ed = _editions().get(str(b.meta.get("edition_id") or ""))
    if ed is not None:
        import cite as C
        s = C.cite(ed, printed, "plain", style).short_note
        s = s[:-1] if s.endswith(".") else s
        if not printed and pdf:
            s += f", pdf p. {pdf} (printed page unknown)"
        return s
    m = b.meta
    au = "; ".join(b.authors) or "[anon.]"
    title = m.get("title") or b.path.stem
    vol = f", vol. {m['volume']}" if m.get("volume") else ""
    pg = f", p. {printed}" if printed else (f", pdf p. {pdf} (printed page unknown)" if pdf else "")
    return f"{au}, {title}{vol} ({m.get('year') or 'n.d.'}){pg}"


def citation(b: Book, printed: str | None, style: str | None = None) -> dict | None:
    """Full note, short note and bibliography entry (markdown italics) in `style`."""
    ed = _editions().get(str(b.meta.get("edition_id") or ""))
    if ed is None:
        return None
    import cite as C
    st = C.norm_style(style)
    c = C.cite(ed, printed, "md", st)
    return {"style": st, "style_name": C.STYLE_NAMES[st], "full_note": c.full_note,
            "short_note": c.short_note, "bibliography": c.bibliography, "missing": c.missing}


# ---------------------------------------------------------------- search

_emb_lock = threading.Lock()
_emb = None
EMBEDDER_FACTORY = None          # tests put a fake embedder here


def embedder():
    """The bge-m3 embedder, built on the first semantic or hybrid call."""
    global _emb
    with _emb_lock:
        if _emb is None:
            if EMBEDDER_FACTORY is not None:
                _emb = EMBEDDER_FACTORY()
            else:
                import semsearch as S
                with contextlib.redirect_stdout(sys.stderr):      # stdout is the MCP channel
                    e = S.LazyEmbedder("auto", None, torch_threads())
                    e.encode(["warm up"])
                _emb = e
        return _emb


def preload() -> None:
    """Load the embedder and the reranker (P6.0h), so the first hybrid or rerank call does not
    pay for loading. Both stay in this process (module globals); query vectors are cached on the
    embedder (semsearch.query_vector)."""
    embedder()
    if EMBEDDER_FACTORY is None:
        import semsearch as S
        with contextlib.redirect_stdout(sys.stderr):
            S.default_reranker().score("warm up", ["warm up"])


def year_range(year_from: int | None, year_to: int | None) -> str | None:
    if not year_from and not year_to:
        return None
    return f"{year_from or ''}-{year_to or ''}"


def compact(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def window(text: str, start: int, end: int, n: int = SNIPPET) -> str:
    """At most n characters of text around [start, end)."""
    if len(text) <= n:
        return text
    mid = (start + end) // 2
    a = max(0, min(mid - n // 2, len(text) - n))
    out = text[a:a + n]
    if a > 0:
        out = "…" + out[2:]
    if a + n < len(text):
        out = out[:-2] + " …"
    return out[:n]


def located_hit(b: Book, line_start: int, line_end: int, patterns, chunk_text: str,
                pdf: int | None, printed: str | None) -> tuple[str, int, int | None, str | None]:
    """(snippet, line, pdf, printed) for a hit: the first line in the chunk that matches a
    query pattern (rg and hybrid), else the chunk start."""
    if patterns:
        try:
            lines, pages = load(b.path)
        except OSError:
            lines, pages = [], []
        for ln in range(line_start, min(line_end, len(lines)) + 1):
            t = lines[ln - 1]
            for rx in patterns:
                m = rx.search(t)
                if m:
                    pg = page_of_line(pages, ln)
                    # the line plus its neighbours, so the snippet has some context
                    ctx = [x for x in lines[max(0, ln - 3):ln + 2] if not x.startswith("<!--")]
                    joined = compact(" ".join(ctx))
                    k = compact(t[:m.start()])
                    j = joined.find(k[-40:]) if k else 0
                    j = max(0, j) + (len(k[-40:]) if k else 0)
                    snip = window(joined, j, j + (m.end() - m.start()))
                    return snip, ln, (pg.pdf if pg else pdf), (pg.printed if pg else printed)
    return window(compact(chunk_text), 0, 0), line_start, pdf, printed


def _hit(b: Book | None, path: str, line: int, pdf, printed, snippet: str, score: float | None,
         extra: dict | None = None) -> dict:
    out = {"author": "; ".join(b.authors) if b else None,
           "title": b.meta.get("title") if b else None,
           "year": b.meta.get("year") if b else None,
           "printed_page": printed, "pdf_page": pdf,
           "source": b.meta.get("source") if b else None,
           "book_id": b.book_id if b else None, "path": path, "line": line,
           "snippet": snippet[:SNIPPET],
           "cite": short_cite(b, printed, pdf) if b else None}
    if score is not None:
        out["score"] = round(float(score), 4)
    if extra:
        out.update(extra)
    return out


REF_POOL = 300                  # search(ref=…): hybrid depth searched before the verse filter
COMPACT_SNIPPET = 300           # P8.1b: snippet length of a compact hit
MAX_QUERIES = 3                 # P8.1b: wordings fused per search call
MAX_EXCLUDE = 500
MAX_NEIGHBOURS = 2              # read(chunk_id, neighbours): chunks either side
MAX_REFS = 8                    # references listed per compact hit


def norm_queries(query: str | None = None, queries: list[str] | None = None) -> list[str]:
    """The wordings of one search call: `query` first (back-compat), then `queries`, blanks and
    repeats dropped, at most MAX_QUERIES."""
    out: list[str] = []
    for q in [query, *(queries or [])]:
        q = (q or "").strip()
        if q and q.lower() not in {x.lower() for x in out}:
            out.append(q)
    return out[:MAX_QUERIES]


def norm_ids(ids) -> set[int]:
    """Chunk ids from `exclude_ids` (ints, or strings such as "206020" or "c206020")."""
    out: set[int] = set()
    for x in list(ids or [])[:MAX_EXCLUDE]:
        m = re.search(r"\d+", str(x))
        if m:
            out.add(int(m.group()))
    return out


def rank_index(con, queries: list[str], mode: str, flt_args: dict, n: int,
               allowed: dict[int, float] | None = None,
               exclude: set[int] | None = None,
               lemma: bool | None = None) -> list[tuple[int, float | None]]:
    """Chunk ids ranked for one search call (P8.1b). Each wording runs through
    `semsearch.run_search` (so fusion and rerank changes there apply here); several wordings are
    fused by RRF (k = 60, equal weights). `exclude` drops chunks already seen. `allowed` (chunk
    id -> verse-index score, from `ref_chunks`) keeps only those chunks: the ranked list is
    searched REF_POOL deep and filtered, then filled with the other allowed chunks by their
    verse-index score (no wording lists them by that score alone)."""
    import semsearch as S
    exclude = exclude or set()
    flt = S.Filters(**flt_args)
    depth = (REF_POOL if allowed is not None else n) + len(exclude)
    lists = []
    for q in queries:
        emb = None if mode in ("rg", "bm25") else embedder()
        with contextlib.redirect_stdout(sys.stderr):
            lists.append(S.run_search(con, emb, q, depth, flt, mode, lemma=lemma))
    if not lists:
        ranked: list = []
    elif len(lists) == 1:
        ranked = list(lists[0])
    else:
        ranked = S.rrf(lists, depth)
    ranked = [(c, sc) for c, sc in ranked if c not in exclude]
    if allowed is not None:
        ok = flt.paths(con)
        ok = None if ok is None else set(ok)
        keep = [(c, sc) for c, sc in ranked if c in allowed]
        seen = {c for c, _ in keep}
        for c, sc in sorted(allowed.items(), key=lambda x: (-x[1], x[0])):
            if len(keep) >= n:
                break
            if c in seen or c in exclude:
                continue
            if ok is not None:
                row = con.execute("select path from chunks where id = ?", (c,)).fetchone()
                if not row or row[0] not in ok:
                    continue
            keep.append((c, None))
        ranked = keep
    return ranked[:n]


def query_regexes(queries: list[str], mode: str) -> list:
    """Patterns used to place a snippet on the matching line (rg and hybrid)."""
    import semsearch as S
    if mode == "semantic":
        return []
    return [S.py_pattern(p) for q in queries for _, p in S.query_patterns(q)]


# ---------------------------------------------------------------- references in a chunk

_osis_book: dict[int, str] | None = None


def key_osis(k: int) -> tuple[str, int, int]:
    """(OSIS book, chapter, verse) of a verse-index key (verse_index.key)."""
    global _osis_book
    if _osis_book is None:
        import verse_index as VI
        _osis_book = {v: b for b, v in VI.BOOK_NO.items()}
    return _osis_book.get(k // 1_000_000, "?"), (k // 1000) % 1000, k % 1000


def span_label(k1: int, k2: int) -> str:
    """`Mark 12:1-12`, `Mark 4:35-5:2`, `Matt 5` (whole chapter) from two verse keys."""
    b, c1, v1 = key_osis(k1)
    b2, c2, v2 = key_osis(k2)
    if v1 == 0 and v2 >= 999:
        return f"{b} {c1}" + (f"-{c2}" if c2 != c1 else "")
    if (c1, v1) == (c2, v2):
        return f"{b} {c1}:{v1}"
    if c1 == c2:
        return f"{b} {c1}:{v1}-{v2}"
    return f"{b} {c1}:{v1}-{c2}:{v2}" if b2 == b else f"{b} {c1}:{v1}-{b2} {c2}:{v2}"


_refs_lock = threading.Lock()                   # one shared connection: queries take turns


def _refs_con():
    """A shared read-only connection to the verse index of this data state, reopened when
    either file changes; None when it is missing or stale (refs are then left out of hits)."""
    import verse_index as VI
    st = state()
    try:
        stamp = (str(index_db()), index_db().stat().st_mtime, str(ref_index_db()),
                 ref_index_db().stat().st_mtime)
    except OSError:
        return None
    with _refs_lock:
        if st.refs is None or st.refs[0] != stamp:
            old = st.refs[1] if st.refs else None
            try:
                st.refs = (stamp, VI.open_index(index_db(), ref_index_db()))
            except (VI.StaleIndex, sqlite3.Error) as e:
                warn(f"{e}; hits carry no `refs`")
                st.refs = (stamp, None)
            if old is not None:
                with contextlib.suppress(Exception):
                    old.close()
        return st.refs[1]


def chunk_refs(cids: list[int]) -> dict[int, dict]:
    """chunk id -> {"refs": explicit references cited in the chunk (implicit ones last), "passage":
    the pericope it comments when the verse index knows it}, from the verse index."""
    c = _refs_con()
    if c is None or not cids:
        return {}
    out: dict[int, dict] = {}
    ph = ",".join("?" * len(cids))
    with _refs_lock:
        rows = c.execute(f"select chunk_id, k1, k2, implicit from verses where chunk_id in ({ph}) "
                         "order by chunk_id, implicit, line", cids).fetchall()
        pas = c.execute(f"select chunk_id, k1, k2 from passages where chunk_id in ({ph}) "
                        "order by k2 - k1", cids).fetchall()
    for cid, k1, k2, _ in rows:
        lst = out.setdefault(cid, {}).setdefault("refs", [])
        lab = span_label(k1, k2)
        if lab not in lst and len(lst) < MAX_REFS:
            lst.append(lab)
    for cid, k1, k2 in pas:
        out.setdefault(cid, {}).setdefault("passage", span_label(k1, k2))
    return out


def short_title(title: str | None, n: int = 60) -> str | None:
    """A title cut at its subtitle (`:` or `. `) and at n characters."""
    if not title:
        return title
    t = re.split(r"\s*[:;]\s+|\.\s+(?=[A-Z])|\s+[-–—]\s+", str(title), maxsplit=1)[0].strip()
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"


def compact_hit(h: dict, refs: dict | None = None) -> dict:
    """The compact form of a hit (P8.1b): what the answering model needs to choose what to read."""
    out = {"id": h.get("chunk_id"), "book_id": h.get("book_id"), "author": h.get("author"),
           "title": short_title(h.get("title")), "year": h.get("year"),
           "printed_page": h.get("printed_page"), "pdf_page": h.get("pdf_page"),
           "snippet": window(h.get("snippet") or "", 0, 0, COMPACT_SNIPPET)
           if len(h.get("snippet") or "") > COMPACT_SNIPPET else h.get("snippet"),
           "cite": h.get("cite")}
    if h.get("pdf_page") is None and h.get("line"):
        out["line"] = h["line"]
    if h.get("lemma_match"):
        out["lemma_match"] = h["lemma_match"]
    if refs:
        out.update(refs)
    if h.get("score") is not None:
        out["score"] = h["score"]
    return out


def lemma_info(con, queries: list[str], flt_args: dict, lemma: bool | None) -> dict:
    """P7.3: the Greek/Hebrew words of the wordings that are searched by lemma, as
    semsearch.lemma_expansions ({word: {lemmas, gloss, forms, keys}}); {} when off."""
    import semsearch as S
    flt = S.Filters(**flt_args)
    out: dict = {}
    for q in queries:
        try:
            out.update(S.lemma_expansions(str(index_db()), S.lexical_plan(con, q, flt), lemma))
        except Exception as e:                       # lemma notes never fail a search
            warn(f"lemma notes off: {e}")
            return {}
    return out


MAX_LEMMA_MATCH = 5             # forms listed per hit as "matched as lemma of"


def format_hits(con, ranked: list[tuple[int, float | None]], patterns: list,
                lemma_exp: dict | None = None) -> list[dict]:
    """Full hits (author, title, year, pages, source, book_id, path, line, snippet, cite,
    chunk_id) for ranked chunk ids; with `lemma_exp` (lemma_info), `lemma_match`: the words
    the chunk matched through a lemma, not as the query's own form (P7.3)."""
    import semsearch as S
    out = []
    for cid, score in ranked:
        row = con.execute("select path, line_start, line_end, pdf_start, printed_start, pages, "
                          "text from chunks where id = ?", (cid,)).fetchone()
        if not row:
            continue
        path, ls_, le, pdf, printed, pages, text = row
        b = _by_rel().get(path)
        if b is None:
            snip = window(compact(text), 0, 0)
            out.append(_hit(None, path, ls_, pdf, printed, snip, score, {"chunk_id": cid}))
            continue
        snip, ln, pdf2, pr2 = located_hit(b, ls_, le, patterns, text, pdf, printed)
        extra: dict = {"chunk_id": cid}
        if lemma_exp:
            lmx = S.lemma_matches(text, lemma_exp)[:MAX_LEMMA_MATCH]
            if lmx:
                extra["lemma_match"] = [{"form": m["form"], "lemma": m["lemma"]} for m in lmx]
        pg = json.loads(pages or "[]")
        if len(pg) > 1:
            extra["chunk_pages"] = [{"pdf": a, "printed": c} for a, c in pg]
        out.append(_hit(b, path, ln, pdf2, pr2, snip, score, extra))
    return out


def search_index(query: str, mode: str, flt_args: dict, k: int,
                 allowed: dict[int, float] | None = None, queries: list[str] | None = None,
                 exclude: set[int] | None = None, lemma: bool | None = None,
                 lemma_out: dict | None = None) -> list[dict]:
    """Full hits from the index for one or more wordings (see `rank_index`). `lemma_out`,
    when given, receives the words searched by lemma (P7.3)."""
    import semsearch as S
    qs = norm_queries(query, queries)
    con = S.connect(index_db())
    try:
        ranked = rank_index(con, qs, mode, flt_args, k, allowed, exclude, lemma=lemma)
        exp = lemma_info(con, qs, flt_args, lemma) if mode in ("hybrid", "rerank", "bm25") else {}
        if lemma_out is not None:
            lemma_out.update(exp)
        return format_hits(con, ranked, query_regexes(qs, mode), exp)
    finally:
        con.close()


def search_files(query: str, flt_args: dict, k: int) -> list[dict]:
    """rg without the index: libsearch over the library files (fallback, and fixtures)."""
    import semsearch as S
    pats = S.query_patterns(query)
    if not pats:
        return []
    yr = flt_args.get("year")
    files = LS.select(flt_args.get("gospel"), flt_args.get("lang"), flt_args.get("author"), yr,
                      lib=lib_dir())
    not_au = [LS.fold(a) for a in S.Filters._list(flt_args.get("not_author"))]
    not_bk = set(S.Filters._list(flt_args.get("not_book")))
    if not_au or not_bk:                                  # P8.3q: books left out
        def kept(f):
            m = LS.front(f)
            if not_bk and (m.get("book_id") in not_bk):
                return False
            aus = [LS.fold(a) for a in (m.get("author") or []) + (m.get("editor") or [])]
            return not any(re.search(r"\b" + re.escape(x), a) for x in not_au for a in aus)
        files = [f for f in files if kept(f)]
    combined = "|".join(f"(?:{p.removeprefix('(?i)')})" for _, p in pats)
    if any(p.startswith("(?i)") for _, p in pats):
        combined = "(?i)" + combined
    if not LS.rg_path():
        combined = S.py_pattern(combined).pattern
    compiled = [S.py_pattern(p) for _, p in pats]
    scored: list[tuple[int, Path, int, str]] = []
    for path, ln, text in LS.grep(combined, files):
        n = sum(1 for rx in compiled if rx.search(text))
        scored.append((n, path, ln, text))
        if len(scored) >= 50 * k:
            break
    scored.sort(key=lambda x: -x[0])
    by_path = {b.path: b for b in books().values()}
    out = []
    for n, path, ln, text in scored[:k]:
        b = by_path.get(path) or by_path.get(Path(path))
        if b is None:
            continue
        _, pages = load(b.path)
        pg = page_of_line(pages, ln)
        m = next((rx.search(text) for rx in compiled if rx.search(text)), None)
        t = compact(text)
        snip = window(t, *(m.span() if m else (0, 0)))
        out.append(_hit(b, b.rel, ln, pg.pdf if pg else None, pg.printed if pg else None,
                        snip, float(n)))
    return out


# ---------------------------------------------------------------- references

def parse_range(ref: str) -> tuple[str, tuple[int, int], tuple[int, int], str]:
    """(osis book, (c1, v1), (c2, v2), osis) for `Mc 1,16-20`, `Mark.4.35-Mark.5.2`, `Mt 5`.
    A whole chapter is verses 0..999."""
    from bibleref import query_refs
    s = (ref or "").strip()
    m = re.fullmatch(r"([1-4]?[A-Z][A-Za-z]+)\.(\d+)(?:\.(\d+))?(?:-(?:[1-4]?[A-Z][A-Za-z]+\.)?(\d+)(?:\.(\d+))?)?", s)
    if m:
        b, c1, v1, c2, v2 = m.groups()
        c1 = int(c1)
        v1 = int(v1) if v1 else None
        if c2 and v2 is None and v1 is not None:      # Mark.1.16-20 form
            c2, v2 = c1, int(c2)
        elif c2:
            c2, v2 = int(c2), int(v2) if v2 else None
        else:
            c2, v2 = c1, v1
        return _norm(b, c1, v1, c2, v2)
    refs = query_refs(s)            # P8.3a: `mc 4,13` typed in lower case reads like `Mc 4,13`
    if not refs:
        try:
            b, c, v = LS.parse_ref(s)
        except SystemExit as e:
            raise ValueError(str(e)) from None
        return _norm(b, c, v, c, v)
    r = refs[0]
    c2 = r.end_chapter or r.chapter
    v2 = r.end_verse if r.end_verse is not None else (r.verse if c2 == r.chapter else None)
    return _norm(r.book, r.chapter, r.verse, c2, v2)


def _norm(b, c1, v1, c2, v2):
    a = (c1, v1 if v1 is not None else 0)
    z = (c2, v2 if v2 is not None else 999)
    osis = f"{b}.{c1}" + (f".{v1}" if v1 is not None else "")
    if (c2, v2) != (c1, v1):
        osis += f"-{b}.{c2}" + (f".{v2}" if v2 is not None else "")
    return b, a, z, osis


def ref_span(r) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """Verse span of a bibleref.Ref (whole chapters as 0..999)."""
    if r.chapter is None:
        return None
    ec = r.end_chapter or r.chapter
    if r.verse is None:
        return (r.chapter, 0), (ec, 999)
    if r.end_verse is not None:
        return (r.chapter, r.verse), (ec, r.end_verse)
    if r.ff:
        many = re.search(r"(ff|ss|sqq|sgg)\.?\s*$", r.text)
        return (r.chapter, r.verse), (ec, r.verse + (5 if many else 1))
    return (r.chapter, r.verse), (ec, r.verse if ec == r.chapter else 999)


def overlaps(a1, a2, b1, b2) -> bool:
    return a1 <= b2 and b1 <= a2


def too_wide(sp, a, z) -> bool:
    """A reference much wider than the asked range (`Mk 1`, `Mark 1,1-8,26` for Mk 1,16-20)
    says where a book's section starts, not that it comments the verse."""
    (c1, v1), (c2, v2) = sp
    if c2 - c1 > z[0] - a[0]:
        return True
    if c1 == c2 and z[0] == a[0]:
        return (v2 - v1) > max(z[1] - a[1], 0) + 30
    return False


def covers_spans(b: Book, osis_book: str) -> list[tuple[str, tuple, tuple]]:
    """(basis, start, end) spans of `osis_book` this book says it covers."""
    m = b.meta
    out = []
    cov = m.get("covers")
    if cov:                                            # P6.0e front matter; any shape tolerated
        items = cov if isinstance(cov, list) else [cov]
        for it in items:
            s = it.get("osis") or it.get("ref") or "" if isinstance(it, dict) else str(it)
            if not s:
                continue
            if s in (osis_book, GOSPEL_NAME.get(osis_book)):
                out.append(("front matter covers", (0, 0), (999, 999)))
                continue
            try:
                bk, a, z, _ = parse_range(s)
            except ValueError:
                continue
            if bk == osis_book:
                out.append(("front matter covers", a, z))
        if not out:                                    # covers given, other books only
            return []
        if any(s != (0, 0) or e != (999, 999) for _, s, e in out):
            return out                                 # verse-level coverage: authoritative
    ed = _editions().get(str(m.get("edition_id") or ""))
    gname = GOSPEL_NAME.get(osis_book)
    in_gospel = bool(out) or bool(gname and any(gname.lower() in str(g).lower()
                                                for g in m.get("gospel") or []))
    if ed is not None and ed.covers_range and in_gospel:
        try:
            _, a, z, _ = parse_range(f"{osis_book} {ed.covers_range.replace('–', '-')}")
            return [(f"catalog covers_range {ed.covers_range}", a, z)]
        except ValueError:
            pass
    if out:
        return out
    if in_gospel and m.get("source_kind") != "bible_text":
        return [("gospel field (whole book assumed)", (0, 0), (999, 999))]
    return out


REF_HITS_CACHE = 64


def ref_hits(osis_book: str, a: tuple, z: tuple, gospel_only: bool) -> dict[str, list[tuple]]:
    """book_id -> [(line, matched text)] for explicit references inside the span; cached per
    data state (the last REF_HITS_CACHE spans)."""
    st = state()
    key = (osis_book, tuple(a), tuple(z), gospel_only)
    with st.lock:
        if key in st.ref_hits:
            return st.ref_hits[key]
    out = _ref_hits(osis_book, a, z, gospel_only)
    with st.lock:
        st.ref_hits[key] = out
        while len(st.ref_hits) > REF_HITS_CACHE:
            st.ref_hits.pop(next(iter(st.ref_hits)))
    return out


def _ref_hits(osis_book: str, a: tuple, z: tuple, gospel_only: bool) -> dict[str, list[tuple]]:
    from bibleref import find_refs
    files = [b for b in books().values() if b.meta.get("source_kind") != "bible_text"]
    gname = GOSPEL_NAME.get(osis_book)
    if gospel_only and gname:
        files = [b for b in files if any(gname.lower() in str(g).lower()
                                         for g in b.meta.get("gospel") or [])]
    if not files:
        return {}
    chapters = range(a[0], min(z[0], a[0] + 30) + 1)
    alt = "(?:" + "|".join(str(c) if c > len(LS.ROMANS) else
                           f"(?:{c}|{LS.ROMANS[c - 1]}|{LS.ROMANS[c - 1].upper()})"
                           for c in chapters) + ")"
    pat = rf"\b{LS.book_alt(osis_book)}\.?\s*{alt}\s*[,:.]\s*\d+"
    if not LS.rg_path():
        pat = pat.replace(r"\p{M}*", "[̀-ͯ]*")
    by_path = {b.path: b for b in files}
    out: dict[str, list[tuple]] = {}
    for path, ln, text in LS.grep(pat, [b.path for b in files]):
        b = by_path.get(path) or by_path.get(Path(path))
        if b is None:
            continue
        _, pages = load(b.path)
        if pages and ln < pages[0].line:          # front matter (title, subtitle): not a citation
            continue
        for r in find_refs(text, lang=b.meta.get("lang")):
            if r.book != osis_book or r.implicit or r.kind not in ("explicit", "list"):
                continue
            sp = ref_span(r)
            if sp and overlaps(a, z, *sp) and not too_wide(sp, a, z):
                out.setdefault(b.book_id, []).append((ln, r.text))
                break
    return out


def ref_chunks(osis_book: str, a: tuple, z: tuple) -> dict[int, float]:
    """chunk id -> score for chunks that cite the span or comment a pericope overlapping it,
    from the verse index (raises verse_index.StaleIndex when it is missing or stale). A
    reference or pericope scores its overlap divided by the wider of it and the asked span."""
    import verse_index as VI
    c = VI.open_index(index_db(), ref_index_db())
    try:
        k1, k2 = VI.span_keys(osis_book, a, z)
        qw = max(1, k2 - k1 + 1)
        score: dict[int, float] = {}
        for cid, r1, r2 in VI.citing_spans(c, k1, k2):
            score[cid] = score.get(cid, 0.0) + (min(r2, k2) - max(r1, k1) + 1) / max(r2 - r1 + 1, qw)
        w = (k2 - k1) + 30
        for cid, r1, r2 in c.execute("select chunk_id, k1, k2 from passages where k1 between ? and ? and k2 >= ? "
                                     "and (k2 - k1) <= ?", (k1 - w, k2, k1, w)):
            score[cid] = score.get(cid, 0.0) + (min(r2, k2) - max(r1, k1) + 1) / max(r2 - r1 + 1, qw)
        return score
    finally:
        c.close()


def ref_hits_index(osis_book: str, a: tuple, z: tuple, gospel_only: bool) -> dict[str, list[tuple]]:
    """`ref_hits` from the verse index (BIBLICA_REF_INDEX=1): book_id -> [(line, text, pdf,
    printed)] for explicit references in the span, one per line, with the line and page stored
    at build time, so no library file is read (P6.5)."""
    import verse_index as VI
    c = VI.open_index(index_db(), ref_index_db())
    try:
        rows = VI.citing(c, *VI.span_keys(osis_book, a, z), explicit_only=True)
    finally:
        c.close()
    gname = GOSPEL_NAME.get(osis_book)
    out: dict[str, list[tuple]] = {}
    seen: set[tuple] = set()
    for _, bid, _, k1, k2, ln, pdf, printed, txt in rows:
        b = books().get(bid)
        if b is None or b.meta.get("source_kind") == "bible_text" or (bid, ln) in seen:
            continue
        if gospel_only and gname and not any(gname.lower() in str(g).lower()
                                             for g in b.meta.get("gospel") or []):
            continue
        sp = ((k1 // 1000) % 1000, k1 % 1000), ((k2 // 1000) % 1000, k2 % 1000)
        if too_wide(sp, a, z):
            continue
        seen.add((bid, ln))
        out.setdefault(bid, []).append((ln, txt, pdf, printed))
    for v in out.values():
        v.sort()
    return out


# ---------------------------------------------------------------- tools (plain functions)

MODES = ("rg", "semantic", "hybrid", "rerank")


def tool_search(query: str | None = None, mode: str = "hybrid", gospel: str | None = None,
                lang: str | None = None, author: str | None = None, year_from: int | None = None,
                year_to: int | None = None, k: int = 10, ref: str | None = None, *,
                queries: list[str] | None = None, exclude_ids: list | None = None,
                compact: bool = False, lemma: bool | None = None,
                not_author: list[str] | str | None = None,
                not_book: list[str] | str | None = None) -> dict:
    """Search the library. `query` (one wording, back-compat) and `queries` (1-3 wordings,
    fused by RRF) are merged; `exclude_ids` drops chunk ids already seen; `ref` keeps passages
    that cite or comment a verse range; `compact` returns the short hit form of P8.1b (id,
    author, short title, year, pages, 300-character snippet, refs, cite). `lemma` (P7.3,
    default on): a Greek or Hebrew word also finds the other forms of its lemma; hits that
    matched that way carry `lemma_match` and the result a `lemma` map; False turns it off.
    `not_author` (family names) and `not_book` (book ids) leave books out (P8.3q)."""
    t0 = time.perf_counter()
    mode = (mode or "hybrid").lower()
    if mode not in MODES:
        return {"error": f"mode must be rg, semantic, hybrid or rerank, not {mode!r}"}
    if isinstance(queries, str):
        queries = [queries]
    raw = [q for q in [query, *(queries or [])] if (q or "").strip()]
    qs = norm_queries(query, queries)
    if not qs and not ref:
        return {"error": "empty query"}
    k = max(1, min(int(k or 10), MAX_K))
    exclude = norm_ids(exclude_ids)
    flt = {"gospel": gospel or None, "lang": lang or None, "author": author or None,
           "year": year_range(year_from, year_to)}
    if not_author:
        flt["not_author"] = not_author
    if not_book:
        flt["not_book"] = not_book
    notes = []
    if len(raw) > len(qs) and len({q.strip().lower() for q in raw}) > MAX_QUERIES:
        notes.append(f"only the first {MAX_QUERIES} wordings were searched")
    allowed = None
    osis = None
    if ref:                                        # P6.5: only chunks that cite or comment the range
        try:
            bk, a, z, osis = parse_range(ref)
        except ValueError as e:
            return {"error": str(e)}
        import verse_index as VI
        try:
            if not index_db().exists():
                raise VI.StaleIndex(f"semantic index not found at {index_db()}")
            allowed = ref_chunks(bk, a, z)
        except (VI.StaleIndex, sqlite3.Error) as e:   # P6.3c: never fail, search the reference as text
            warn(f"{e}; ref filter off, the reference is searched as text")
            qs = [f"{q} {ref}" for q in qs] or [ref]
            notes.append(f"verse index not available: {ref} searched as text, not as a filter")
            if not index_db().exists():
                mode = "rg"                        # library files, no index needed
            elif mode == "semantic":
                mode = "hybrid"                    # a reference needs a lexical side
    lemma_used: dict = {}
    if index_db().exists():
        hits = search_index("", mode, flt, k, allowed, queries=qs, exclude=exclude,
                            lemma=lemma, lemma_out=lemma_used)
        if allowed is not None:
            notes.append(f"ref filter {osis}: {len(allowed)} chunks cite or comment it")
    elif mode == "rg":
        hits, seen = [], set()
        for q in qs:
            for h in search_files(q, flt, k):
                if (h["path"], h["line"]) not in seen and len(hits) < k:
                    seen.add((h["path"], h["line"]))
                    hits.append(h)
        notes.append("no semantic index: rg over the library files")
    else:
        return {"error": f"semantic index not found at {index_db()}; use mode='rg'",
                "status": "not_available"}
    if compact:
        refs = chunk_refs([h["chunk_id"] for h in hits if h.get("chunk_id") is not None])
        hits = [compact_hit(h, refs.get(h.get("chunk_id"))) for h in hits]
    out = {"query": qs[0] if len(qs) == 1 else None, "mode": mode, "k": k, "n": len(hits),
           "hits": hits, "elapsed_s": round(time.perf_counter() - t0, 2)}
    if len(qs) > 1 or queries:
        out["queries"] = qs
    if out["query"] is None:
        del out["query"]
    if ref:
        out["ref"] = ref
    if exclude:
        out["excluded"] = len(exclude)
    if lemma_used:
        out["lemma"] = {w: {"lemmas": e["lemmas"], "forms": len(e["forms"])}
                        for w, e in lemma_used.items()}
    if not hits:
        notes.insert(0, "no hits: search again with other wordings (the books' own vocabulary, "
                        "another corpus language) or say 'not found in the library'")
    if notes:
        out["note"] = "; ".join(notes)
    return out


# ---------------------------------------------------------------- word study (P7.3)

MAX_FORMS = 60                  # corpus forms listed by word_study


def tool_word_study(word: str, k: int = 10, gospel: str | None = None, lang: str | None = None,
                    mode: str = "bm25", forms: int = 40) -> dict:
    """A Greek or Hebrew word's lemma (decision 0027 point 3, P7.3): lemma(s) with gloss
    (Dodson for NT Greek, Strong for Hebrew) and Strong's number, the forms of that lemma found
    in the corpus with chunk and occurrence counts, and the top passages (bm25 on the word and
    its lemma by default; mode "hybrid" adds meaning). Any form or the dictionary form works."""
    import lemmas as LM
    import semsearch as S
    t0 = time.perf_counter()
    word = (word or "").strip()
    if not word:
        return {"error": "empty word"}
    if not LM.script(word) and not re.fullmatch(r"[HG]\d+", word):
        return {"error": f"{word!r} is not a Greek or Hebrew word"}
    mode = (mode or "bm25").lower()
    if mode not in ("bm25", "hybrid", "rerank", "rg"):
        return {"error": "mode must be bm25, hybrid, rerank or rg"}
    k = max(1, min(int(k or 10), MAX_K))
    if not index_db().exists():
        return {"error": f"semantic index not found at {index_db()}", "status": "not_available"}
    lm = LM.open_for(index_db())
    out: dict = {"word": word, "folded": LM.fold(word)}
    notes = []
    if lm is None:
        out["lemmas"], out["forms"] = [], []
        notes.append("no lemma table: run `semsearch.py fts-index`; passages match the form only")
    else:
        x = lm.expand(word)
        n = (lm.meta.get("fts") or {}).get("chunks") or 1
        out["lemmas"] = [{"lemma": l["display"], "gloss": l["gloss"], "strong": l["strong"],
                          "lang": l["lang"], "chunks": l["doc"], "count": l["cnt"],
                          "forms_in_corpus": l["nforms"],
                          "expanded_in_search": (l["doc"] or 0) <= S.lemma_df_cap(n)}
                         for l in x["lemmas"]]
        tbl = lm.forms_table([l["lemma"] for l in x["lemmas"]])
        seen, rows = set(), []
        for r in tbl:                                # a form of two lemmas is listed once
            if r["folded"] not in seen:
                seen.add(r["folded"])
                rows.append({"form": r["form"], "chunks": r["chunks"], "count": r["count"]})
        out["forms"] = rows[:max(1, min(int(forms or 40), MAX_FORMS))]
        out["forms_total"] = len(rows)
        if not x["lemmas"]:
            notes.append("no lemma known for this form: passages match it accent-insensitively")
        elif not all(l["expanded_in_search"] for l in out["lemmas"]):
            notes.append(f"a lemma found in more than {S.LEMMA_DF_MAX:.0%} of the chunks is not "
                         "expanded in search: passages match the form only")
    flt = {"gospel": gospel or None, "lang": lang or None, "author": None, "year": None}
    used: dict = {}
    hits = search_index(word, mode, flt, k, lemma=True, lemma_out=used)
    refs = chunk_refs([h["chunk_id"] for h in hits if h.get("chunk_id") is not None])
    out["passages"] = [compact_hit(h, refs.get(h.get("chunk_id"))) for h in hits]
    out["mode"] = mode
    out["elapsed_s"] = round(time.perf_counter() - t0, 2)
    if notes:
        out["note"] = "; ".join(notes)
    return out


# ---------------------------------------------------------------- positions (P6.10)
#
# Use case 9: given a claim, find authors who hold it, reject it or read the text differently.
# No stance is classified here (that is the stance layer P7.2): the claim is searched together
# with rule-made wordings of its negation and of an alternative reading, the fused ranking keeps
# one passage per author, and the pick is spread across eras. The hosted LLM or the reader
# judges each passage.

DISSENT_TEMPLATES = {
    "en": ["Against the view that {c}: this interpretation is unlikely and has been rejected",
           "{c}? Other interpreters read it differently; an alternative interpretation"],
    "it": ["Contro l'opinione che {c}: interpretazione improbabile, respinta da altri",
           "{c}? Altri interpreti leggono diversamente; un'interpretazione alternativa"],
    "fr": ["Contre l'opinion selon laquelle {c} : interprétation improbable, rejetée",
           "{c} ? D'autres interprètes lisent autrement ; une interprétation différente"],
    "de": ["Gegen die Auffassung, dass {c}: diese Deutung ist unwahrscheinlich und abgelehnt",
           "{c}? Andere Ausleger deuten es anders; eine alternative Deutung"],
    "es": ["Contra la opinión de que {c}: interpretación improbable, rechazada",
           "{c}? Otros intérpretes lo leen de otro modo; una interpretación alternativa"],
}
# Contrast markers a reader scans for; reported per passage as a hint, never used as a verdict.
CONTRAST_CUES = {
    "en": r"\b(?:however|but|against|contra|pace|rejects?|denies|disagree\w*|unlikely|"
          r"unconvincing|improbable|implausible|on the contrary|rather than|otherwise|"
          r"mistaken|wrongly|questionable|doubtful|cannot be)\b",
    "it": r"\b(?:tuttavia|però|contro|contrariamente|respinge|nega|improbabile|"
          r"non convince|discutibile|al contrario|invece|erroneamente)\b",
    "fr": r"(?:\bcependant\b|\bpourtant\b|\bcontre\b|\brejette\b|\bnie\b|\bimprobable\b|"
          r"\bpeu convaincant|\bau contraire\b|\bà tort\b|\bdiscutable\b)",
    "de": r"\b(?:jedoch|aber|gegen|dagegen|lehnt\w* ab|bestreitet|unwahrscheinlich|"
          r"nicht überzeugend|im gegenteil|fraglich|zu unrecht)\b",
    "es": r"\b(?:sin embargo|pero|contra|rechaza|niega|improbable|poco convincente|"
          r"al contrario|discutible)\b",
}
ERAS = [(0, 1499, "patristic-medieval"), (1500, 1899, "before 1900"), (1900, 1949, "1900-1949"),
        (1950, 1979, "1950-1979"), (1980, 1999, "1980-1999"), (2000, 9999, "2000-")]
ERA_DECAY = 0.95                 # each pick from an era scales that era's next candidate (0.85 cost stance reach, P6.10)
POSITIONS_POOL = 150             # depth per wording before one passage per author is kept


def claim_wordings(claim: str | None, queries: list[str] | None = None,
                   alternatives: bool = True) -> list[tuple[str, str]]:
    """(label, wording) pairs searched for a claim: the claim, the caller's own wordings, and,
    with `alternatives`, two template wordings of its negation and of a different reading in the
    claim's language (English when it is not one of the corpus languages). No LLM is used."""
    import semsearch as S
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(label, q):
        q = (q or "").strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            out.append((label, q))
    c = (claim or "").strip().rstrip(".?!")
    add("claim", c)
    for q in (queries or [])[:MAX_QUERIES]:
        add("query", q)
    if alternatives and c:
        lang = S.query_lang(c)
        tpl = DISSENT_TEMPLATES.get(lang or "en", DISSENT_TEMPLATES["en"])
        add("against", tpl[0].format(c=c))
        add("alternative", tpl[1].format(c=c))
    return out


def year_of(y) -> int | None:
    m = re.search(r"\d{3,4}", str(y or ""))
    return int(m.group()) if m else None


def era_of(y) -> str:
    n = year_of(y)
    if n is None:
        return "undated"
    return next(lab for a, z, lab in ERAS if a <= n <= z)


def contrast_cues(text: str, lang: str | None, n: int = 3) -> list[str]:
    """Up to n distinct contrast markers in a passage (in its language, plus English)."""
    pats = [CONTRAST_CUES[x] for x in dict.fromkeys([lang or "en", "en"]) if x in CONTRAST_CUES]
    out: list[str] = []
    for p in pats:
        for m in re.finditer(p, text, re.I):
            w = m.group().lower()
            if w not in out:
                out.append(w)
            if len(out) >= n:
                return out
    return out


def pick_authors(cands: list[dict], k: int, diversify: bool = True) -> list[dict]:
    """One candidate per author (the best-ranked), then a greedy pick that spreads them across
    eras: each candidate's fused score is scaled by ERA_DECAY for every passage already picked
    from its era. Candidates carry `author_key`, `era` and `fused`."""
    best: dict[str, dict] = {}
    for c in cands:
        best.setdefault(c["author_key"], c)
    pool = list(best.values())
    if not diversify:
        return pool[:k]
    picked: list[dict] = []
    per_era: dict[str, int] = {}
    while pool and len(picked) < k:
        j = max(range(len(pool)), key=lambda i: (pool[i]["fused"] * ERA_DECAY ** per_era.get(pool[i]["era"], 0), -i))
        c = pool.pop(j)
        per_era[c["era"]] = per_era.get(c["era"], 0) + 1
        picked.append(c)
    return picked


RANGE_TIERS = {1: "comments", 2: "cites", 3: "cites in passing", 4: "outside the range"}


def approx_width(k1: int, k2: int) -> int:
    """Verses between two verse keys, counting 40 per chapter crossed (keys jump 1000 per
    chapter, which made cross-chapter pericopes look 1,000 verses wide)."""
    (_, c1, v1), (_, c2, v2) = key_osis(k1), key_osis(k2)
    if v1 == 0 and v2 >= 999:
        return (c2 - c1 + 1) * 40
    return (c2 - c1) * 40 + (v2 - v1)


def ref_tiers(osis_book: str, a: tuple, z: tuple) -> dict[int, dict]:
    """chunk id -> {"tier", "range_refs", "passage"} for chunks on a verse range (P6.10b):
    tier 1 the chunk's pericope (heading or running-header passage) overlaps the range; tier 2 it
    cites the range and no pericope is known; tier 3 it cites the range but comments another
    pericope (a citation in passing, e.g. a list of the silence commands). Raises
    verse_index.StaleIndex when the verse index is missing or stale."""
    import verse_index as VI
    c = VI.open_index(index_db(), ref_index_db())
    try:
        k1, k2 = VI.span_keys(osis_book, a, z)
        qw = approx_width(k1, k2)
        cites: dict[int, list[str]] = {}
        for cid, r1, r2 in VI.citing_spans(c, k1, k2):
            lab = span_label(r1, r2)
            lst = cites.setdefault(cid, [])
            if lab not in lst:
                lst.append(lab)
        own: dict[int, list[tuple[int, int]]] = {}
        ids = list(cites)
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            for cid, p1, p2 in c.execute(f"select chunk_id, k1, k2 from passages where chunk_id in "
                                         f"({','.join('?' * len(part))})", part):
                own.setdefault(cid, []).append((p1, p2))
        on_range = {cid: (p1, p2) for cid, p1, p2 in c.execute(
            "select chunk_id, k1, k2 from passages where k1 <= ? and k2 >= ?", (k2, k1))
            if approx_width(p1, p2) <= qw + 40}
    finally:
        c.close()
    out: dict[int, dict] = {}
    for cid, (p1, p2) in on_range.items():
        out[cid] = {"tier": 1, "range_refs": cites.get(cid, []), "passage": span_label(p1, p2)}
    for cid, labs in cites.items():
        if cid in out:
            continue
        ps = own.get(cid)
        out[cid] = {"tier": 3 if ps else 2, "range_refs": labs,
                    **({"passage": span_label(*min(ps, key=lambda x: x[1] - x[0]))} if ps else {})}
    return out


def _author_key_of(con, cid: int) -> str:
    row = con.execute("select path from chunks where id = ?", (cid,)).fetchone()
    b = _by_rel().get(row[0]) if row else None
    return "; ".join(b.authors).lower() if b and b.authors else f"path:{row[0] if row else cid}"


def tool_positions(claim: str | None = None, ref: str | None = None, k_authors: int = 8,
                   mode: str = "hybrid", gospel: str | None = None, lang: str | None = None,
                   year_from: int | None = None, year_to: int | None = None, *,
                   queries: list[str] | None = None, exclude_ids: list | None = None,
                   pool: int = POSITIONS_POOL, alternatives: bool = True,
                   diversify: bool = True, author: str | None = None, genre: str | None = None,
                   not_author: list[str] | str | None = None,
                   not_book: list[str] | str | None = None) -> dict:
    """Best passage per author for a claim (P6.10, use case 9).

    The claim, the caller's `queries` and two rule-made wordings (against the claim, an
    alternative reading; `alternatives=False` drops them) are each ranked `pool` deep and fused
    by RRF; `ref` keeps passages that cite or comment the verse range. One passage per author is
    kept, spread across eras (`diversify`). Each position says which wordings found it
    (`found_by`), its era, and the contrast markers in its text (`cues`): hints for the reader,
    not a stance. `author`, `genre`, `not_author` and `not_book` are the filters of the Library
    page. Signature kept stable for tools/webapp/ (P8.3a)."""
    import semsearch as S
    t0 = time.perf_counter()
    mode = (mode or "hybrid").lower()
    if mode not in MODES:
        return {"error": f"mode must be rg, semantic, hybrid or rerank, not {mode!r}"}
    words = claim_wordings(claim, queries, alternatives)
    if not words and not ref:
        return {"error": "empty claim"}
    if not index_db().exists():
        return {"error": f"semantic index not found at {index_db()}", "status": "not_available"}
    k_authors = max(1, min(int(k_authors or 8), 20))
    pool = max(k_authors, min(int(pool or POSITIONS_POOL), 300))
    flt = {"gospel": gospel or None, "lang": lang or None, "author": author or None, "genre": genre or None,
           "year": year_range(year_from, year_to), "not_author": not_author or None, "not_book": not_book or None}
    exclude = norm_ids(exclude_ids)
    note = None
    allowed = None
    tiers: dict[int, dict] = {}
    if ref:
        try:
            bk, a, z, osis = parse_range(ref)
        except ValueError as e:
            return {"error": str(e)}
        import verse_index as VI
        try:
            tiers = ref_tiers(bk, a, z)
            allowed = ref_chunks(bk, a, z)
            for cid, t in tiers.items():          # pericopes wider than ref_chunks keeps
                allowed.setdefault(cid, 1.0 if t["tier"] == 1 else 0.1)
            note = f"ref {osis}: {len(allowed)} chunks cite or comment it"
        except (VI.StaleIndex, sqlite3.Error) as e:
            warn(f"{e}; positions: ref searched as text")
            words = [(lab, f"{q} {ref}") for lab, q in words]
            note = f"verse index not available: {ref} searched as text"
            if mode == "semantic":
                mode = "hybrid"
    con = S.connect(index_db())
    try:
        lists, labels = [], []
        for lab, q in words:
            lists.append(rank_index(con, [q], mode, flt, pool, allowed, exclude))
            labels.append(lab)
        if not words:                    # ref only: the passages on the range, by verse-index score
            lists.append(rank_index(con, [], mode, flt, pool, allowed if allowed is not None else {},
                                    exclude))
            labels.append("ref")
        found_by: dict[int, list[str]] = {}
        for lab, lst in zip(labels, lists):
            for cid, _ in lst:
                found_by.setdefault(cid, [])
                if lab not in found_by[cid]:
                    found_by[cid].append(lab)
        fused = S.rrf(lists, pool * len(lists))
        outside: list = []
        if allowed is not None and words:     # P6.10b: a fill from outside the range, used only
            n_in = len({_author_key_of(con, cid) for cid, _ in fused})      # when it is short
            if n_in < k_authors:
                seen_in = {cid for cid, _ in fused}
                outside = [x for x in S.rrf([rank_index(con, [q], mode, flt, pool, None, exclude)
                                             for _, q in words], pool * len(words))
                           if x[0] not in seen_in]
        hits = format_hits(con, fused + outside, query_regexes([q for _, q in words], mode))
        texts = dict(con.execute(f"select id, text from chunks where id in "
                                 f"({','.join('?' * len(hits))})", [h['chunk_id'] for h in hits])
                     ) if hits else {}
    finally:
        con.close()
    score = dict(fused)
    score.update({c: sc for c, sc in outside})
    cands = []
    for h in hits:
        b = _by_rel().get(h["path"])
        key = (h.get("author") or "").strip().lower() or f"book:{h.get('book_id')}"
        t = tiers.get(h["chunk_id"], {"tier": 2 if allowed is not None and h["chunk_id"] in allowed else 4})
        cands.append({**h, "author_key": key, "era": era_of(h.get("year")),
                      "fused": score.get(h["chunk_id"], 0.0),
                      "lang": (b.meta.get("lang") if b else None), "_tier": t})
    if ref and allowed is not None:
        # P6.10b: authors who comment the range first, then those who cite it, then citations in
        # passing, and passages outside the range only to fill k_authors
        picked = []
        for tier in (1, 2, 3, 4):
            taken = {c["author_key"] for c in picked}
            group = [c for c in cands if c["_tier"]["tier"] == tier and c["author_key"] not in taken]
            picked += pick_authors(group, k_authors - len(picked), diversify)
            if len(picked) >= k_authors:
                break
    else:
        picked = pick_authors(cands, k_authors, diversify)
    refs = chunk_refs([c["chunk_id"] for c in picked])
    positions = []
    for i, c in enumerate(picked, 1):
        p = {"rank": i, **compact_hit(c, refs.get(c["chunk_id"])), "era": c["era"],
             "lang": c["lang"], "found_by": found_by.get(c["chunk_id"], []),
             "cues": contrast_cues(texts.get(c["chunk_id"], ""), c["lang"])}
        if ref and allowed is not None:
            t = c["_tier"]
            p["in_range"] = t["tier"] < 4
            p["range_match"] = RANGE_TIERS[t["tier"]]
            p["range_refs"] = t.get("range_refs", [])
            if t.get("passage"):
                p["passage"] = t["passage"]
        positions.append(p)
    eras = sorted({p["era"] for p in positions})
    if ref and allowed is not None:
        n_out = sum(1 for p in positions if not p["in_range"])
        if n_out:
            note = (note or "") + (f"; {n_out} of {len(positions)} authors from outside the range "
                                   "(too few authors cite or comment it)")
    out = {"claim": claim, "mode": mode, "wordings": [{"label": lab, "text": q} for lab, q in words],
           "n_authors": len(positions), "n_candidates": len({c["author_key"] for c in cands}),
           "eras": eras, "positions": positions,
           "note": ("one passage per author, spread across eras; rank is relevance to the claim or "
                    "its alternatives, not agreement. found_by says which wordings found it; cues "
                    "are contrast words in the text, a hint only. Read each passage before saying "
                    "who agrees, who disagrees and who reads it differently"
                    + (f"; {note}" if note else "")),
           "elapsed_s": round(time.perf_counter() - t0, 2)}
    if ref:
        out["ref"] = ref
    return out


def tool_passage_map(ref: str, limit: int = 60, cited_in: bool = True) -> dict:
    t0 = time.perf_counter()
    try:
        bk, a, z, osis = parse_range(ref)
    except ValueError as e:
        return {"error": str(e)}
    limit = max(1, min(int(limit or 60), 200))
    rows: dict[str, dict] = {}
    for b in books().values():
        for basis, s, e in covers_spans(b, bk):
            if overlaps(a, z, s, e):
                rows.setdefault(b.book_id, {**b.brief(), "covers_basis": basis, "ref_hits": 0})
                break
    source = "library scan"
    hits = {}
    if cited_in and ref_index_on():
        import verse_index as VI
        try:
            hits, source = ref_hits_index(bk, a, z, True), "verse index"
        except (VI.StaleIndex, sqlite3.Error) as e:   # P6.3c: never fail, scan the library
            warn(f"{e}; passage_map scans the library instead")
            hits = None
    if cited_in and source == "library scan":
        hits = ref_hits(bk, a, z, True)
    for bid, hs in hits.items():
        b = books()[bid]
        pages = load(b.path)[1] if hs and len(hs[0]) == 2 else []   # the verse index stores pages
        r = rows.setdefault(bid, {**b.brief(), "covers_basis": None, "ref_hits": 0})
        r["ref_hits"] = len(hs)
        seen, first = set(), []
        for h in hs:
            ln, txt = h[0], h[1]
            if len(h) == 4:
                pdf, printed = h[2], h[3]
            else:
                pg = page_of_line(pages, ln)
                pdf, printed = (pg.pdf, pg.printed) if pg else (None, None)
            key = pdf if pdf is not None else ln
            if key in seen:
                continue
            seen.add(key)
            first.append({"printed_page": printed, "pdf_page": pdf, "line": ln, "ref": txt})
            if len(first) >= 5:
                break
        r["pages"] = first
    ordered = sorted(rows.values(), key=lambda r: (-r["ref_hits"], r["covers_basis"] is None,
                                                   str(r.get("author") or "~"), str(r.get("year"))))
    bibles = sorted({b.meta.get("title") for b in books().values()
                     if b.meta.get("source_kind") == "bible_text" and b.path.stem == bk})
    return {"ref": ref, "osis": osis, "n_books": len(ordered), "books": ordered[:limit],
            "truncated": len(ordered) > limit, "bible_texts": bibles,
            **({"ref_source": source} if cited_in else {}),
            "note": ("covers_basis says why a book is listed without a reference count: "
                     "'gospel field' means it is a commentary on that Gospel, not that it "
                     "comments this verse. ref_hits counts lines that cite the range."),
            "elapsed_s": round(time.perf_counter() - t0, 2)}


def page_span(first: str | None, last: str | None) -> str | None:
    """`106` or `106-107` from a chunk's first and last printed page."""
    if first and last and first != last:
        return f"{first}-{last}"
    return first or last


def capped(text: str, offset: int = 0, cap: int | None = None) -> dict:
    """`text` from character `offset`, at most `cap` characters, cut between words. A cut is never
    silent: the answer then has `truncated`, the full length `chars` and `cut_at`, the `offset`
    the next part starts at, so the parts joined are the whole text."""
    offset = min(max(0, int(offset or 0)), len(text))
    end = len(text) if cap is None else min(len(text), offset + cap)
    if end < len(text):
        ws = max(text.rfind(" ", offset, end), text.rfind("\n", offset, end))
        if ws > offset:                     # else one long run without a space: cut inside it
            end = ws + 1
    out = {"markdown": text[offset:end]}
    if offset:
        out["offset"] = offset
    if end < len(text):
        out.update(truncated=True, chars=len(text), cut_at=end)
    return out


def cut_note(part: dict, text: str = "", first_line: int | None = None) -> str | None:
    """What a cut text leaves out, in words (a flag alone is easily overlooked), and, when
    `text` starts at line `first_line` of the file, the `line` that reads the next part."""
    if not part.get("truncated"):
        return None
    note = f"text cut at character {part['cut_at']} of {part['chars']}"
    if first_line is not None:
        nl = text.find("\n", part["cut_at"] - 1)      # the first line that starts in the next part
        if nl >= 0 and nl + 1 < len(text):
            note += f": read this book with line={first_line + text.count(chr(10), 0, nl + 1)} for the rest"
    return note


def line_window(lines: list[str], ln: int, cap: int | None) -> tuple[int, int]:
    """The lines [a, z) shown around line `ln` (1-based) of a source without page markers: 19
    before and 40 after, fewer (whole lines, the asked one always) when they exceed `cap`.
    `ln` may lie up to 19 lines past the end: the Reader's next window (`next_line`) asks so."""
    lo, hi = max(0, ln - 20), min(len(lines), ln + 40)
    if cap is None:
        return lo, hi
    a = ln - 1 if ln <= len(lines) else lo
    z = a + 1
    size = sum(len(x) + 1 for x in lines[a:z])
    down = up = True
    while down or up:
        down = down and z < hi and size + len(lines[z]) + 1 <= cap
        if down:
            size, z = size + len(lines[z]) + 1, z + 1
        up = up and a > lo and size + len(lines[a - 1]) + 1 <= cap
        if up:
            size, a = size + len(lines[a - 1]) + 1, a - 1
    return a, z


def read_chunks(chunk_id, neighbours: int = 0, offset: int = 0) -> dict:
    """A search hit's chunk whole (P8.1b), with `neighbours` chunks before and after it in the
    same book (at most MAX_NEIGHBOURS), each with its pages and markdown. A text over PAGE_CHARS
    is cut and says so; `offset` reads the hit's chunk on from there."""
    import semsearch as S
    if not index_db().exists():
        return {"error": f"semantic index not found at {index_db()}; read by book and page"}
    ids = norm_ids([chunk_id])
    if not ids:
        return {"error": f"bad chunk_id {chunk_id!r}"}
    cid = ids.pop()
    n = max(0, int(neighbours or 0))
    note = None
    if n > MAX_NEIGHBOURS:
        n, note = MAX_NEIGHBOURS, f"neighbours capped at {MAX_NEIGHBOURS}"
    con = S.connect(index_db())
    try:
        row = con.execute("select path, line_start from chunks where id = ?", (cid,)).fetchone()
        if not row:
            return {"error": f"chunk {cid} not in the index (re-indexed? search again)"}
        path, ls_ = row
        cols = "id, line_start, line_end, pdf_start, pdf_end, printed_start, printed_end, text"
        before = con.execute(f"select {cols} from chunks where path = ? and line_start < ? "
                             "order by line_start desc limit ?", (path, ls_, n)).fetchall()
        this = con.execute(f"select {cols} from chunks where id = ?", (cid,)).fetchall()
        after = con.execute(f"select {cols} from chunks where path = ? and line_start > ? "
                            "order by line_start limit ?", (path, ls_, n)).fetchall()
    finally:
        con.close()
    rows = list(reversed(before)) + this + after
    b = _by_rel().get(path)
    chunks = []
    for r in rows:
        i, l1, l2, p1, p2, pr1, pr2, text = r
        chunks.append({"id": i, "position": "hit" if i == cid else ("before" if l1 < ls_ else "after"),
                       "printed_pages": page_span(pr1, pr2),
                       "pdf_pages": f"{p1}-{p2}" if p1 and p2 and p1 != p2 else p1,
                       "lines": [l1, l2], **capped(text, offset if i == cid else 0, PAGE_CHARS)})
    hit = next(c for c in chunks if c["id"] == cid)
    t = this[0]
    out = {"book": b.brief() if b else {"path": path}, "chunks": chunks,
           "cite": short_cite(b, page_span(t[5], t[6]), t[3]) if b else None}
    if notes := [n for n in (note, cut_note(hit)) if n]:
        out["note"] = "; ".join(notes)
    if hit["printed_pages"] is None:
        out["warning"] = "printed page unknown: cite the pdf page and say so"
    return out


def tool_read(book: str | None = None, printed_page: str | None = None, pdf_page: int | None = None,
              context_pages: int = 0, line: int | None = None, *, chunk_id=None,
              neighbours: int = 0, offset: int = 0, whole: bool = False) -> dict:
    """One page of a book (with `context_pages` or `neighbours` pages either side, at most 1),
    or with `chunk_id` the hit's chunk whole with `neighbours` chunks either side. Each text is
    capped at PAGE_CHARS for a chat; a cut one says so and `offset` reads on. `whole` (the
    Reader) never cuts."""
    if chunk_id not in (None, ""):
        return read_chunks(chunk_id, neighbours, offset)
    cap = None if whole else PAGE_CHARS
    if not book:
        return {"error": "give book (with printed_page, pdf_page or line) or chunk_id"}
    context_pages = max(int(context_pages or 0), int(neighbours or 0))
    try:
        b = resolve(book)
    except ValueError as e:
        return {"error": str(e)}
    ctx = max(0, int(context_pages or 0))
    note = None
    if ctx > MAX_CONTEXT:
        ctx, note = MAX_CONTEXT, f"context_pages capped at {MAX_CONTEXT} (at most 3 pages per call)"
    lines, pages = load(b.path)
    if not pages:                                   # DOCX: no page markers
        if line is None:
            return {"error": "this book has no page markers (DOCX); give `line` from a search hit",
                    "book": b.brief()}
        ln = max(1, int(line))
        if offset or ln - 20 >= len(lines):         # else the window still holds the last lines
            ln = min(ln, len(lines))
        # reading on inside a line that alone exceeds the cap: that line only
        a, z = (ln - 1, ln) if offset else line_window(lines, ln, cap)
        part = capped("\n".join(lines[a:z]), offset, cap)
        out = {"book": b.brief(), "lines": [a + 1, z], **part,
               "cite": short_cite(b, None, None) + " (no page numbers in this source)"}
        if note := cut_note(part):
            out["note"] = note
        elif z < min(len(lines), ln + 40) or a > max(0, ln - 20):
            out["note"] = (f"lines {a + 1}-{z} of {len(lines)} (long paragraphs): read line={z + 1} "
                           "for what follows") if z < len(lines) else f"lines {a + 1}-{z}"
        return out
    idx = None
    others = []
    if printed_page not in (None, ""):
        want = str(printed_page).strip().lower()
        found = [i for i, p in enumerate(pages) if (p.printed or "").lower() == want]
        if not found:
            return {"error": f"printed page {printed_page!r} not found in this book",
                    "book": b.brief(), "hint": "use pdf_page, or search for the passage"}
        idx, others = found[0], [pages[i].pdf for i in found[1:]]
    elif pdf_page not in (None, ""):
        found = [i for i, p in enumerate(pages) if p.pdf == int(pdf_page)]
        if not found:
            return {"error": f"pdf page {pdf_page} not in this book (1-{pages[-1].pdf})",
                    "book": b.brief()}
        idx = found[0]
    elif line is not None:
        pg = page_of_line(pages, int(line))
        idx = pages.index(pg) if pg else 0
    else:
        return {"error": "give printed_page, pdf_page or line"}
    out_pages = []
    for i in range(max(0, idx - ctx), min(len(pages), idx + ctx + 1)):
        p = pages[i]
        end = pages[i + 1].line - 1 if i + 1 < len(pages) else len(lines)
        first = next((k for k in range(p.line, end) if lines[k]), end)
        body = "\n".join(lines[first:end]).strip("\n")
        at = offset if i == idx else 0
        if i == idx and line is not None and not offset and pdf_page in (None, "") and printed_page in (None, ""):
            pos = sum(len(x) + 1 for x in lines[first:max(first, int(line) - 1)])
            while (nxt := capped(body, at, cap).get("cut_at")) and nxt <= pos:
                at = nxt                               # the part of a long page that holds the line
        part = capped(body, at, cap)
        out_pages.append({"printed_page": p.printed, "pdf_page": p.pdf, "flags": p.flags, **part})
        if i == idx:
            cut = cut_note(part, body, first + 1)
    target = pages[idx]
    out = {"book": b.brief(), "pages": out_pages,
           "cite": short_cite(b, target.printed, target.pdf)}
    if others:
        out["other_pdf_pages_with_this_printed_page"] = others
    if notes := [n for n in (note, cut) if n]:
        out["note"] = "; ".join(notes)
    return out


def tool_bible_text(ref: str, versions: list[str] | None = None, align: bool = False) -> dict:
    """`align` (the Verse page): the request is in the originals' numbers and every text is matched
    to them. Without it (MCP, chat) each text answers in its own numbers, as the caller cites them."""
    import bible_align as BA
    db = verses_db()
    if not db.exists():
        return {"status": "not_available", "ref": ref,
                "note": "no local Bible text in this checkout (build/open/verses.sqlite)"}
    try:
        bk, a, z, osis = parse_range(ref)
    except ValueError as e:
        return {"error": str(e)}
    con = sqlite3.connect(ro_uri(db), uri=True)
    try:
        texts = {r[0]: r for r in con.execute(
            "select text_id, short, title, lang, licence, attribution from texts")}
        if versions:
            want = [v for v in versions if v in texts]
            if not want:
                return {"error": f"unknown versions {versions}; available: {sorted(texts)}"}
        else:
            want = [v for v in (DEFAULT_VERSIONS_NT if bk in NT_BOOKS else DEFAULT_VERSIONS_OT)
                    if v in texts]
        out = []
        for v in want:
            # side by side, the Vulgate, the Septuagint and the KJV number some verses otherwise
            # (Psalm 51 is their 50): they are matched to the originals' numbers
            rows = BA.passage(db, v, bk, a, z) if align else None
            if rows is None:
                rows = [(o, t, None) for o, t in con.execute(
                    "select osis, text from verses where text_id = ? and book = ? and "
                    "(chapter, verse) >= (?, ?) and (chapter, verse) <= (?, ?) "
                    "order by chapter, verse, part limit ?",
                    (v, bk, a[0], a[1], z[0], z[1], MAX_VERSES + 1))]
            if not rows:
                continue
            _, short, title, lang, lic, attr = texts[v]
            out.append({"version": v, "name": short, "title": title, "lang": lang,
                        "licence": lic, "attribution": attr,
                        "verses": [{"osis": o, "text": t, **({"own": own} if own else {})}
                                   for o, t, own in rows[:MAX_VERSES]],
                        **({"truncated": True} if len(rows) > MAX_VERSES else {})})
        if not out:
            return {"status": "not_found", "ref": ref, "osis": osis,
                    "available_versions": sorted(texts)}
        return {"ref": ref, "osis": osis, "texts": out, "available_versions": sorted(texts)}
    finally:
        con.close()


def tool_cite(book: str, page: str | None = None, pdf_page: int | None = None,
              style: str | None = None, ref: str | None = None) -> dict:
    import cite as C
    try:
        b = resolve(book)
        st = C.norm_style(style)
    except ValueError as e:
        return {"error": str(e)}
    printed = str(page).strip() if page not in (None, "") else None
    pdf = int(pdf_page) if pdf_page not in (None, "") else None
    if printed is None and pdf is not None:
        _, pages = load(b.path)
        p = next((p for p in pages if p.pdf == pdf), None)
        printed = p.printed if p else None
    out = {"book": b.brief(), "printed_page": printed, "pdf_page": pdf, "style": st,
           "short": short_cite(b, printed, pdf, st)}
    s = citation(b, printed, st)
    if s:
        out["citation"] = s
    else:
        out["note"] = "edition not in the catalog: short form from the front matter only"
    if printed is None:
        out["warning"] = "printed page unknown: cite the pdf page and say so"
    if ref:
        out["ref"] = C.format_ref(ref, st)
    return out


# ---------------------------------------------------------------- citation graph (P7.1)

_cit_lock = threading.Lock()
_cit: dict = {}                                 # path -> (mtime_ns, connection)


def citations_db() -> Path:
    """The citation graph (P7.1, tools/citations.py): `citations.sqlite` next to the index, so
    a data reload brings its own; BIBLICA_CITATIONS moves it."""
    v = os.environ.get("BIBLICA_CITATIONS") if state().use_env else None
    return Path(v).expanduser() if v else index_db().parent / "citations.sqlite"


def _cit_con():
    import citations as CI
    p = citations_db()
    try:
        m = p.stat().st_mtime_ns
    except OSError:
        return None
    with _cit_lock:
        cur = _cit.get(str(p))
        if cur and cur[0] == m:
            return cur[1]
        try:
            con = CI.open_graph(p)
            con.execute("select count(*) from meta").fetchone()
        except (OSError, sqlite3.Error) as e:
            warn(f"citation graph {p} unreadable: {e}")
            return None
        _cit[str(p)] = (m, con)              # the old connection is left to the GC
        return con


def tool_citations(author: str | None = None, book: str | None = None, ref: str | None = None,
                   work_id: str | None = None, direction: str = "cited_by", limit: int = 20) -> dict:
    """The citation graph: who cites an author, a cited work or a library book; what a book
    cites; the most-cited works and scholars in passages on a verse range."""
    import citations as CI
    con = _cit_con()
    if con is None:
        return {"not_available": "the citation graph is not built (tools/citations.py all)"}
    limit = max(1, min(int(limit or 20), 50))
    with _cit_lock:
        if ref:
            try:
                b, (c1, v1), (c2, v2), osis = parse_range(ref)
            except ValueError as e:
                return {"error": str(e)}
            import verse_index as VI
            out = CI.pericope_cites(con, VI.key(b, c1, v1), VI.key(b, c2, v2), limit)
            out["ref"] = osis
        elif book and direction == "cites":
            bid = book
            if not re.fullmatch(r"[0-9a-f]{12}|w_\w+", book):
                try:
                    bid = resolve(book).book_id
                except ValueError as e:
                    return {"error": str(e)}
            out = CI.book_cites(con, bid, limit)
        elif book:
            bid = book
            if not re.fullmatch(r"[0-9a-f]{12}|w_\w+", book):
                try:
                    bid = resolve(book).book_id
                except ValueError as e:
                    return {"error": str(e)}
            out = CI.who_cites(con, book=bid, limit=limit)
        elif work_id:
            out = CI.who_cites(con, work_id=work_id, limit=limit)
        elif author:
            out = CI.who_cites(con, author=author, limit=limit)
        else:
            return {"error": "give author, book (with direction cited_by or cites), work_id or ref"}
    out["note"] = ("found by rules in footnotes and bibliographies: about 0.9 precision and 0.75 "
                   "recall per cited scholar (P7.1); read the page before relying on a citation")
    return out


def tool_names(name: str, ref: str | None = None, limit: int = 10) -> dict:
    """A biblical proper name (Vietnamese old or new form, Latin, English, French, Greek or
    Hebrew; hyphens and accents optional) to its UBKT 2025 Vietnamese form (P8.6)."""
    import names as NM
    NM.DATA_ROOT = data_root()
    if not NM.available():
        return {"not_available": "the UBKT names table is not installed (data/names/ubkt-2025.tsv)"}
    ms = NM.lookup(name)
    out = {"name": name, "ubkt": NM.to_ubkt(name, ref) if ms else None,
           "candidates": [m.entry.brief() for m in ms[:max(1, min(int(limit or 10), 30))]]}
    if len({c["ubkt"] for c in out["candidates"]}) > 1:
        out["note"] = "several persons or places: pick by the reference (ref) of the passage"
    if not ms:
        out["note"] = "not in the UBKT handbook: keep the form the source prints"
    import viz_genealogy as G
    same = G.namesakes(name)
    if same:
        out["people"] = [{"name": p["vi"] or p["en"], "en": p["en"], "first_ref": p["first"], "verses": p["n"],
                          **{k: p[k]["vi"] or p[k]["en"] for k in ("father", "mother") if k in p}}
                         for p in same[:30]]
        out["people_note"] = ("different people of the Bible bear this name (family and first verse from "
                              "Theographic): say which one you mean; ask when the question does not tell")
    return out


# ---------------------------------------------------------------- MCP wiring

def build_server(host: str = "127.0.0.1", port: int = 8765):
    from mcp.server.fastmcp import FastMCP
    mcp = FastMCP("biblica", instructions=INSTRUCTIONS, host=host, port=port,
                  streamable_http_path="/mcp")

    @mcp.tool()
    def search(queries: list[str] | None = None, query: str | None = None, ref: str | None = None,
               mode: str = "hybrid", gospel: str | None = None, lang: str | None = None,
               author: str | None = None, year_from: int | None = None,
               year_to: int | None = None, exclude_ids: list[int] | None = None,
               k: int = 10, lemma: bool | None = None) -> dict:
        """Search the commentary library; returns compact hits.

        queries: 1-3 wordings of the same need, fused into one ranking. Write them in the
        corpus languages (English, Italian, French, German), with the terms a commentary
        would print; for a Vietnamese question, translate. `query` (one wording) still works.
        ref: a verse range ("Mt 2,13", "Mk 4:26-29"): keeps only passages that cite it or
        comment a pericope containing it; with no wording, lists them by closeness.
        mode: "hybrid" (default; words and meaning), "rerank" (hybrid re-ordered by a
        cross-encoder, ~2 s slower), "rg" (exact words, Greek such as "λογος", references),
        "semantic" (meaning only).
        Filters: gospel ("Mark", "Matthew", "Luke", "John"), lang ("en", "it", "fr", "de", "es"), author
        (family name), year_from / year_to. exclude_ids: hit ids already seen. k: max 50.
        Each hit: id (chunk id, for read and exclude_ids), book_id, author, short title, year,
        printed_page, pdf_page, a 300-character snippet, refs (verses the passage cites),
        passage (pericope it comments, when known) and cite. Read a hit whole before citing.
        lemma (default on): a Greek or Hebrew word also finds the other forms of its lemma
        (ἀφίημι finds ἀφέωνται); such hits carry lemma_match. lemma=false: that form only."""
        return tool_search(query, mode, gospel, lang, author, year_from, year_to, k, ref,
                           queries=queries, exclude_ids=exclude_ids, compact=True, lemma=lemma)

    @mcp.tool()
    def read(chunk_id: int | None = None, neighbours: int = 0, book: str | None = None,
             printed_page: str | None = None, pdf_page: int | None = None,
             context_pages: int = 0, line: int | None = None) -> dict:
        """Read a passage whole before citing it.

        chunk_id (a hit's id) with neighbours=1: the hit's chunk plus the chunk before and
        after it (max 2 each side), with printed and pdf pages.
        Or book (book_id or library path) with printed_page (as printed, e.g. "179", "xii") or
        pdf_page: one page, plus neighbours / context_pages pages either side (max 1, so at
        most 3 pages). DOCX sources without page numbers: give `line` from a hit."""
        return tool_read(book, printed_page, pdf_page, context_pages, line,
                         chunk_id=chunk_id, neighbours=neighbours)

    @mcp.tool()
    def positions(claim: str | None = None, queries: list[str] | None = None,
                  ref: str | None = None, k_authors: int = 8, mode: str = "hybrid",
                  gospel: str | None = None, lang: str | None = None,
                  year_from: int | None = None, year_to: int | None = None,
                  exclude_ids: list[int] | None = None) -> dict:
        """Who agrees, who disagrees, who reads it differently (use case 9). For a claim
        ("the rock in Mt 16:18 is Peter himself"), searches the claim plus rule-made wordings
        against it and of an alternative reading, and returns up to k_authors (max 20) compact
        hits, one per author, spread across eras, best first. `queries` adds your own wordings
        (e.g. the opposing view in the books' language); `ref` keeps passages on that verse
        range. Each position has era, lang, found_by (which wordings found it) and cues
        (contrast words in the text). It ranks by relevance, not stance: read each passage
        (read(chunk_id, neighbours=1)) and say who holds, qualifies or rejects the claim."""
        return tool_positions(claim, ref, k_authors, mode, gospel, lang, year_from, year_to,
                              queries=queries, exclude_ids=exclude_ids)

    @mcp.tool()
    def word_study(word: str, k: int = 10, gospel: str | None = None,
                   lang: str | None = None) -> dict:
        """A Greek or Hebrew word (any form or the dictionary form): its lemma with gloss and
        Strong's number, the forms of that lemma found in the library with counts, and the top
        passages (compact hits, as search) that use any of those forms."""
        return tool_word_study(word, k, gospel, lang)

    @mcp.tool()
    def passage_map(ref: str, limit: int = 60) -> dict:
        """Which books cover a verse or verse range (for example "Mk 1,16-20", "Mt 5:3-12",
        "Mark.4.35-Mark.5.2"): books whose text cites the range (ref_hits, first pages) and
        books whose declared coverage includes it (covers_basis)."""
        return tool_passage_map(ref, limit)

    @mcp.tool()
    def bible_text(ref: str, versions: list[str] | None = None) -> dict:
        """Bible text of a verse range from the local open texts: SBL Greek NT (sblgnt),
        Hebrew WLC (wlc), Septuagint (lxx_brenton), Clementine Vulgate (vulgate_clementine),
        KJV (kjv), ASV (asv), Douay-Rheims (douay_rheims), World English Bible Catholic (web_c),
        Nestle 1904 (na1904), Robinson-Pierpont Byzantine 2018 (rp2018), Vietnamese KPA (kpa). Returns not_available when no local
        text exists. Default: Greek/Hebrew, Latin and KJV."""
        return tool_bible_text(ref, versions)

    @mcp.tool()
    def cite(book: str, page: str | None = None, pdf_page: int | None = None,
             style: str = "chicago", ref: str | None = None) -> dict:
        """Citation of a book at a printed page (full note, short note, bibliography entry).
        style: "chicago" (default, Chicago Manual of Style 18, notes-bibliography) or
        "biblicum" (rules of the Pontifical Biblical Institute, Rome); use biblicum only when
        the user asks for it. Give the printed page; with only pdf_page the printed page is
        looked up from the page markers. ref ("Mk 1,16-20"): also returns that Bible reference
        written in the style (Chicago "Mark 1:16–20", Biblicum "Mk 1,16-20")."""
        return tool_cite(book, page, pdf_page, style, ref)

    @mcp.tool()
    def citations(author: str | None = None, book: str | None = None, ref: str | None = None,
                  work_id: str | None = None, direction: str = "cited_by", limit: int = 20) -> dict:
        """The citation graph of the library (scholars and works cited in footnotes and
        bibliographies). author (a family name, "E. Family" or "Family, Given"): the library
        books that cite that scholar, with pages and the works cited. book (book_id or path) with
        direction "cited_by" (default): the books citing that book's work; direction "cites":
        what that book cites most. work_id (from an earlier result): who cites that work.
        ref ("Mk 4,35-41"): the works and scholars cited most in passages on that range.
        Found by rules, so check a citation on its page (read) before relying on it."""
        return tool_citations(author, book, ref, work_id, direction, limit)

    @mcp.tool()
    def names(name: str, ref: str | None = None, limit: int = 10) -> dict:
        """The UBKT 2025 Vietnamese form of a biblical proper name (person, place, people,
        book), from the handbook of the Vietnamese Bishops' Bible Commission. name: any form
        (old Vietnamese "Gia-cô-bê", Latin, English "James", French, Greek, Hebrew; hyphens and
        accents optional). ref ("Mt 10,3") picks between persons of one name. Returns ubkt and
        the candidates with their first reference and description; `people` lists the different
        people who bear the name (father, mother, first verse), to tell them apart."""
        return tool_names(name, ref, limit)

    @mcp.prompt()
    def cite_or_not_found(question: str) -> str:
        """Answer a research question from the library only, citing every claim."""
        return PROMPT.format(instructions=INSTRUCTIONS, question=question)

    return mcp


LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class BearerAuth:
    """ASGI middleware: every HTTP request needs `Authorization: Bearer <token>` (decision 0041:
    off by default on localhost, ready for invited users later). Lifespan events pass through."""

    def __init__(self, app, token: str):
        self.app, self.token = app, token

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            import hmac
            got = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
            if not hmac.compare_digest(got.encode(), f"Bearer {self.token}".encode()):
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"),
                                        (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": b'{"error": "unauthorized"}'})
                return
        await self.app(scope, receive, send)


def http_app(host: str = "127.0.0.1", port: int = 8765, token: str | None = None):
    """The streamable-HTTP ASGI app at `/mcp`, wrapped in BearerAuth when a token is set."""
    app = build_server(host, port).streamable_http_app()
    return BearerAuth(app, token) if token else app


TOKEN_ENV = "BIBLICA_MCP_TOKEN"


def check() -> dict:
    bs = books()
    return {"library": str(lib_dir()), "books": len(bs),
            "index": str(index_db()) if index_db().exists() else None,
            "catalog": str(catalog_db()) if catalog_db().exists() else None,
            "bible_texts": str(verses_db()) if verses_db().exists() else None,
            "rg": bool(LS.rg_path())}


def serve_stdio(srv, on_bound) -> None:
    """FastMCP.run("stdio") with a hook after the transport has bound the real stdout. The preload
    thread redirects sys.stdout (process-wide) to stderr while the models load; started before the
    bind, it made the transport answer on stderr and every client timed out."""
    import anyio
    from mcp.server.stdio import stdio_server

    async def run() -> None:
        async with stdio_server() as (read, write):
            on_bound()
            s = srv._mcp_server
            await s.run(read, write, s.create_initialization_options())

    anyio.run(run)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Biblica MCP server (stdio by default)")
    ap.add_argument("--check", action="store_true", help="print status and exit")
    ap.add_argument("--http", action="store_true",
                    help="serve streamable HTTP at http://HOST:PORT/mcp instead of stdio")
    ap.add_argument("--host", default="127.0.0.1", help="loopback only (decision 0041)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("BIBLICA_MCP_PORT", "8765")))
    a = ap.parse_args(argv)
    if a.check:
        print(json.dumps(check(), indent=1))
        return 0
    if a.http and a.host not in LOOPBACK:
        print(f"biblica_mcp: refusing to bind {a.host}: v0 serves this Mac only (decision 0041)",
              file=sys.stderr)
        return 2
    # Import the MCP stack before the preload thread starts: a thread importing torch holds the
    # import lock, and the client's initialize would wait for the model load (30-60 s).
    srv = build_server(a.host, a.port)
    if a.http:
        import uvicorn  # noqa: F401
    def start_preload() -> None:
        if os.environ.get("BIBLICA_PRELOAD") == "1":  # opt-in: load the models in the background
            threading.Thread(target=preload, daemon=True).start()
    if not a.http:
        serve_stdio(srv, start_preload)
        return 0
    start_preload()
    token = os.environ.get(TOKEN_ENV) or None
    import uvicorn
    print(f"biblica_mcp: streamable HTTP on http://{a.host}:{a.port}/mcp "
          f"({'bearer token required' if token else 'no token'})", file=sys.stderr, flush=True)
    app = srv.streamable_http_app()
    uvicorn.run(BearerAuth(app, token) if token else app, host=a.host, port=a.port,
                log_level="warning")
    return 0



def _install_semsearch_hook() -> None:
    """semsearch reads library files under the data root of the current data state."""
    import semsearch as S
    S.LIB_ROOT_HOOK = _lib_root


_install_semsearch_hook()


if __name__ == "__main__":
    sys.exit(main())
