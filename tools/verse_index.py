# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Verse index (P6.5): every Bible reference in the semantic index's chunks, as OSIS verse
spans, in a separate SQLite file next to the index (`<index>.refs.sqlite`).

    uv run tools/verse_index.py build [--src build/index/semsearch.sqlite] [--out …] [--workers 8]
    uv run tools/verse_index.py lookup "Mc 4,26-29" [--limit 20] [--passage]

A lookup and filter, not a ranking leg: fused into the hybrid it gave no measurable gain and
a filter or a weight of 1 or more hurt (P6.5 prototype, qrels.v2 rescore, `report.md`). Users:
`biblica_mcp` `passage_map` (on by default since P6.3c; BIBLICA_REF_INDEX=0 turns it off) and `search(ref=…)`.

Reads the chunk table read-only and never writes the production index. Each chunk's references
come from `bibleref.find_refs` with the file's Gospel as context book, the file's dot style
(`book_styles`), and the passage followed through the file in reading order
(`PassageTracker`: markdown headings and paragraphs that open with a verse range of the book;
a new pdf page ages the passage). Every reference with a book and chapter becomes one row of
`verses(chunk_id, book_id, osis, k1, k2, implicit, kind)`. `k1`, `k2` are integer verse keys
`book_no * 1_000_000 + chapter * 1_000 + verse`; a whole chapter is verses 0..999; `ff` adds 1
verse, `ff`/`ss` written plural add 5 (as `biblica_mcp.ref_span`). Overlap with a query span
`[a, z]` is `k1 <= z and k2 >= a`. `passages(chunk_id, k1, k2)` is the pericope each chunk
comments (73% of chunks). The meta table stamps the source index's chunk count and largest id;
`open_index` refuses a stale file.

Known parse limits (feedback case verse-index-parse-errors): explicit references 0.976
precise, implicit ones 0.904 (volumes covering two Gospels, a bare verse after an OT quote);
French recall 0.60 (roman chapters, OCR).
"""
from __future__ import annotations

import argparse
import collections
import functools
import json
import multiprocessing as mp
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from oscompat import chunk_counts, ro_uri  # noqa: E402
import bibleref as BR  # noqa: E402
from libsearch import MARKER_RE  # noqa: E402

SRC = ROOT / "build" / "index" / "semsearch.sqlite"
VERSION = "refs-2"                 # refs-2: line, pdf, printed page and printed text per reference


def refs_path(src: Path | str) -> Path:
    src = Path(src)
    return src.with_name(src.stem + ".refs.sqlite")
GOSPEL_OSIS = {"matthew": "Matt", "matt": "Matt", "mark": "Mark", "luke": "Luke", "john": "John"}
SCHEMA = """
create table if not exists verses(chunk_id int, book_id text, osis text, k1 int, k2 int,
  implicit int, kind text, line int, pdf int, printed text, ref text);
create table if not exists passages(chunk_id int, book_id text, k1 int, k2 int, source text);
create table if not exists meta(k text primary key, v text);
"""
# P8.52: the span indexes hold every column a span lookup needs, so SQLite reads neighbouring index
# pages only. With (k1, k2) alone each matching reference cost one more read somewhere in the table:
# 23 to 46 s for the first lookup of a passage on the server's disk.
OLD_INDEXES = ("verses_k", "passages_k")
INDEXES = {"verses_span": "verses(k1, k2, implicit, chunk_id)", "verses_chunk": "verses(chunk_id)",
           "passages_span": "passages(k1, k2, chunk_id)"}


def make_indexes(d) -> bool:
    """Create the missing indexes and drop the ones they replace; True when old ones were dropped."""
    have = {n for (n,) in d.execute("select name from sqlite_master where type = 'index'")}
    old = [n for n in OLD_INDEXES if n in have]
    for n in old:                                  # first, so that their pages are used again
        d.execute(f"drop index {n}")
    for n, cols in INDEXES.items():
        d.execute(f"create index if not exists {n} on {cols}")
    return bool(old)


def width_meta(d, chunks: int, max_id: int) -> dict:
    """The `widest` meta value. It names the chunk table it was measured on: an updater that does
    not know this key leaves it behind with another chunk count or largest id, and it is ignored."""
    w = {t: d.execute(f"select coalesce(max(k2 - k1), 0) from {t}").fetchone()[0] for t in ("verses", "passages")}
    return w | {"chunks": chunks, "max_id": max_id}


def book_numbers() -> dict[str, int]:
    order: dict[str, int] = {}
    for line in (ROOT / "data" / "bible_versification.csv").read_text(encoding="utf-8").splitlines()[1:]:
        b = line.split(",", 1)[0]
        order.setdefault(b, len(order) + 1)
    return order


BOOK_NO = book_numbers()


def span(r) -> tuple[tuple[int, int], tuple[int, int]] | None:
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


def key(book: str, c: int, v: int) -> int:
    return BOOK_NO.get(book, 0) * 1_000_000 + c * 1_000 + min(v, 999)


def context_book(gospel: str | None) -> str | None:
    try:
        gs = json.loads(gospel or "[]")
    except json.JSONDecodeError:
        gs = [gospel]
    for g in gs if isinstance(gs, list) else [gs]:
        b = GOSPEL_OSIS.get(str(g).lower())
        if b:
            return b
        if str(g) in BOOK_NO:
            return str(g)
    return None


def file_refs(args) -> list[tuple]:
    """Rows for one file's chunks (chunk_id, book_id, osis, k1, k2, implicit, kind, line, pdf,
    printed, ref): `line` is the library-file line holding the reference as printed (`ref`), or
    the chunk's first line when no single line does; pdf and printed are that line's page
    (from the `<!-- p. X | pdf Y -->` markers). A third argument True is kept for the
    prototype's checks and changes nothing."""
    import bisect
    src, path = args[0], args[1]
    con = sqlite3.connect(ro_uri(src), uri=True)
    rows = con.execute("select id, book_id, lang, gospel, pdf_start, text, line_start, line_end, printed_start "
                       "from chunks where path = ? order by line_start", (path,)).fetchall()
    con.close()
    if not rows:
        return []
    f = Path(path) if Path(path).is_absolute() else ROOT / path
    if not Path(path).is_absolute() and os.environ.get("BIBLICA_DATA"):     # P8.21: a data root
        d = Path(os.environ["BIBLICA_DATA"]).expanduser() / path              # outside the checkout
        if d.exists():
            f = d
    try:
        flines = f.read_text(encoding="utf-8").split("\n")
    except OSError:
        flines = []
    marks = [(i, m.group(2), m.group(1) or None) for i, ln in enumerate(flines, 1)
             if ln.startswith("<!-- p.") and (m := MARKER_RE.match(ln))]
    mlines = [m[0] for m in marks]

    def locate(text: str, a: int, z: int, pdf0, pr0) -> tuple[int, int | None, str | None]:
        ln = next((i for i in range(a, min(z, len(flines)) + 1) if text in flines[i - 1]), a)
        j = bisect.bisect_right(mlines, ln) - 1
        return (ln, int(marks[j][1]), marks[j][2]) if j >= 0 else (ln, pdf0, pr0)
    lang, book = rows[0][2], context_book(rows[0][3])
    styles = BR.book_styles([r[5] for r in rows[:200]], lang, book)
    tr = BR.PassageTracker(lang, book, styles)
    out, last_pdf, failed = [], None, []
    for cid, bid, _, _, pdf, text, ls, le, pr in rows:
        if pdf != last_pdf:
            tr.new_page([])
            last_pdf = pdf
        for para in re.split(r"\n\s*\n", text):
            s = para.lstrip()
            if s.startswith("#"):
                tr.heading(s.lstrip("#").strip())
            else:
                tr.lemma(s)
        ps = tr.current()
        if ps is not None and ps.book in BOOK_NO:
            ec = ps.end_chapter or ps.chapter
            v1 = ps.verse if ps.verse is not None else 0
            v2 = ps.end_verse if ps.end_verse is not None else (ps.verse if ps.verse is not None and ec == ps.chapter else 999)
            out.append((cid, bid, None, key(ps.book, ps.chapter, v1), key(ps.book, ec, v2), -1, "passage:" + ps.source,
                        None, None, None, None))
        try:
            refs = BR.find_refs(text, lang, book, passage=ps, styles=styles)
        except Exception as e:                    # the chunk's references are lost: say so below
            failed.append((cid, f"{type(e).__name__}: {e}"))
            continue
        for r in refs:
            if not (r.book and r.chapter) or r.book not in BOOK_NO:
                continue
            sp = span(r)
            if sp is None:
                continue
            (c1, v1), (c2, v2) = sp
            out.append((cid, bid, r.osis, key(r.book, c1, v1), key(r.book, c2, v2), int(r.implicit), r.kind)
                       + locate(r.text, ls, le, pdf, pr) + (r.text,))
    if failed:
        print(f"verse_index: {path}: no references read from {len(failed)} of {len(rows)} chunks "
              f"(first: chunk {failed[0][0]}, {failed[0][1]})", file=sys.stderr, flush=True)
    return out


def cmd_build(a) -> int:
    src = Path(a.src)
    out = Path(a.out) if a.out else refs_path(src)
    if out.resolve() == src.resolve():
        raise SystemExit("refusing to write the production index")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(ro_uri(src), uri=True)
    paths = [p for (p,) in con.execute("select path from files order by path")]
    n_chunks, max_id = con.execute("select count(*), coalesce(max(id), 0) from chunks").fetchone()
    con.close()
    d = sqlite3.connect(tmp)
    d.executescript(SCHEMA)
    t0 = time.time()
    n = 0
    with mp.get_context("spawn").Pool(a.workers) as pool:
        for rows in pool.imap_unordered(file_refs, [(str(src), p) for p in paths], chunksize=2):
            d.executemany("insert into verses values (?,?,?,?,?,?,?,?,?,?,?)", [r for r in rows if r[5] != -1])
            d.executemany("insert into passages values (?,?,?,?,?)", [(r[0], r[1], r[3], r[4], r[6][8:]) for r in rows if r[5] == -1])
            n += sum(1 for r in rows if r[5] != -1)
    t1 = time.time()
    make_indexes(d)
    n_ch = d.execute("select count(distinct chunk_id) from verses").fetchone()[0]
    kinds = dict(d.execute("select kind, count(*) from verses group by kind").fetchall())
    meta = {"version": VERSION, "src": str(src), "files": len(paths), "chunks": n_chunks,
            "max_id": max_id, "postings": n, "widest": width_meta(d, n_chunks, max_id),
            "chunks_with_ref": n_ch, "implicit": d.execute("select sum(implicit) from verses").fetchone()[0],
            "kinds": kinds, "chunks_with_passage": d.execute("select count(*) from passages").fetchone()[0], "parse_s": round(t1 - t0, 1), "index_s": round(time.time() - t1, 1),
            "workers": a.workers}
    d.executemany("insert into meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
    d.commit()
    d.execute("vacuum")
    d.close()
    import os
    os.replace(tmp, out)
    meta["mb"] = round(out.stat().st_size / 1e6, 1)
    print(json.dumps(meta))
    return 0


class StaleIndex(RuntimeError):
    pass


def open_index(src: Path | str, path: Path | str | None = None) -> sqlite3.Connection:
    """Read-only connection to the verse index of `src`; StaleIndex when it is missing, of
    another version, or built from a different chunk table (count or largest id)."""
    f = Path(path) if path else refs_path(src)
    if not f.exists():
        raise StaleIndex(f"no verse index {f}; build it with `verse_index.py build --src {src}`")
    c = sqlite3.connect(ro_uri(f), uri=True, check_same_thread=False)
    meta = {k: json.loads(v) for k, v in c.execute("select k, v from meta")}
    s = sqlite3.connect(ro_uri(src), uri=True)
    n, mx = chunk_counts(s)
    s.close()
    if meta.get("version") != VERSION or meta.get("chunks") != n or meta.get("max_id") != mx:
        c.close()
        raise StaleIndex(f"verse index {f} is stale (built on {meta.get('chunks')} chunks, max id "
                         f"{meta.get('max_id')}; index has {n}, {mx}); rebuild it")
    return c


def span_keys(book: str, a: tuple[int, int], z: tuple[int, int]) -> tuple[int, int]:
    """Verse keys of an OSIS book and a (chapter, verse) span, as `biblica_mcp.parse_range` gives."""
    return key(book, *a), key(book, *z)


# The web server keeps one read connection per index and its request threads share it. Two
# threads running the same statement on it get each other's rows (TypeError, InterfaceError),
# so the query functions take turns; each takes milliseconds.
_LOCK = threading.RLock()


def _serial(fn):
    @functools.wraps(fn)
    def run(*args, **kw):
        with _LOCK:
            return fn(*args, **kw)
    return run


@_serial
def citing(con, a: int, z: int, explicit_only: bool = True, max_extra: int | None = 30) -> list[tuple]:
    """(chunk_id, book_id, osis, k1, k2, line, pdf, printed, ref) of references overlapping [a, z]. `explicit_only` drops
    implicit references (book taken from context, 0.904 precise); `max_extra` drops references
    wider than the asked span by more than that many verses (a whole chapter or a section
    heading says where a commentary is, not that it comments the verse)."""
    sql = "select chunk_id, book_id, osis, k1, k2, line, pdf, printed, ref from verses where k1 <= ? and k2 >= ?"
    args: list = [z, a]
    if explicit_only:
        sql += " and implicit = 0"
    if max_extra is not None:
        sql += " and (k2 - k1) <= ?"
        args.append((z - a) + max_extra)
    return con.execute(sql + " order by book_id, chunk_id", args).fetchall()


@_serial
def citing_spans(con, a: int, z: int, max_extra: int = 30) -> list[tuple[int, int, int]]:
    """(chunk_id, k1, k2) of the references `citing` gives with explicit_only=False, from the span
    index alone. A reference at most `w` wide that overlaps [a, z] starts at a - w or later."""
    w = (z - a) + max_extra
    return con.execute("select chunk_id, k1, k2 from verses where k1 between ? and ? and k2 >= ? "
                       "and (k2 - k1) <= ?", (a - w, z, a, w)).fetchall()


def ref_span(r) -> tuple[int, int] | None:
    """(first, last) verse key of a parsed reference (its book may come from the context)."""
    if not (r.book and r.chapter):
        return None
    (c1, v1), (c2, v2) = span(r)
    return key(r.book, c1, v1), key(r.book, c2, v2)


def query_span(ref: str) -> tuple[int, int] | None:
    refs = [r for r in BR.find_refs(ref) if r.book and r.chapter]
    return ref_span(refs[0]) if refs else None


_WIDTH: dict[int, tuple] = {}


@_serial
def widest(con, table: str = "verses") -> int:
    """The widest reference (k2 - k1) in `table`, once per connection. A reference overlapping
    [a, z] has k1 >= a - widest, so the k1 index scan can start there (P8.5x: `k1 <= z` alone
    walked every posting before z, 0.1-0.3 s for a Matthew verse)."""
    got = _WIDTH.get(id(con))
    if got is None or got[0] is not con:
        got = (con, {})
        _WIDTH[id(con)] = got
    if not got[1]:                                 # stored at build time (P8.52)
        m = {k: json.loads(v) for k, v in con.execute(
            "select k, v from meta where k in ('widest', 'chunks', 'max_id')")}
        w = m.get("widest") or {}
        if w and (w.get("chunks"), w.get("max_id")) == (m.get("chunks"), m.get("max_id")):
            got[1].update({t: w[t] for t in ("verses", "passages")})
    if table not in got[1]:
        got[1][table] = con.execute(f"select coalesce(max(k2 - k1), 0) from {table}").fetchone()[0]
    return got[1][table]


@_serial
def overlapping(con, table: str, a: int, z: int, cols: str = "chunk_id, k1, k2", where: str = "",
                limit: int | None = None) -> list[tuple]:
    """Rows of `table` whose [k1, k2] overlaps [a, z], through the k1 index."""
    sql = f"select {cols} from {table} where k1 between ? and ? and k2 >= ?{where}"
    args: list = [a - widest(con, table), z, a]
    if limit is not None:
        sql += " limit ?"
        args.append(limit)
    return con.execute(sql, args).fetchall()


def lookup(con, a: int, z: int, limit: int = 100, max_width: int | None = None) -> list[tuple[int, float]]:
    """Chunks whose references overlap [a, z], best first: a narrow reference that overlaps
    scores more than a wide one (a whole chapter or a long section), summed per chunk."""
    rows = overlapping(con, "verses", a, z)
    score: dict[int, float] = collections.defaultdict(float)
    qw = max(1, z - a + 1)
    for cid, k1, k2 in rows:
        w = k2 - k1 + 1
        if max_width is not None and w > max_width:
            continue
        ov = min(k2, z) - max(k1, a) + 1
        score[cid] += ov / max(w, qw)
    return sorted(score.items(), key=lambda x: (-x[1], x[0]))[:limit]


def passage_lookup(con, a: int, z: int, limit: int = 100) -> list[tuple[int, float]]:
    """Chunks whose commented passage (pericope heading, carried) overlaps [a, z]: the narrower
    the passage around the asked verses, the better; explicit references to the span add."""
    rows = overlapping(con, "passages", a, z)
    qw = max(1, z - a + 1)
    score: dict[int, float] = {}
    for cid, k1, k2 in rows:
        w = k2 - k1 + 1
        score[cid] = (min(k2, z) - max(k1, a) + 1) / max(w, qw)
    if score:
        for cid, k1, k2 in overlapping(con, "verses", a, z, where=" and implicit = 0 and k2 - k1 < 60"):
            if cid in score:
                score[cid] += 0.1
    return sorted(score.items(), key=lambda x: (-x[1], x[0]))[:limit]


def cmd_lookup(a) -> int:
    sp = query_span(a.ref)
    if not sp:
        raise SystemExit(f"no reference in {a.ref!r}")
    con = open_index(a.src, a.db)
    t0 = time.perf_counter()
    hits = (passage_lookup if a.passage else lookup)(con, *sp, limit=a.limit)
    print(f"{len(hits)} chunks in {time.perf_counter() - t0:.4f} s")
    src = sqlite3.connect(ro_uri(a.src), uri=True)
    for cid, s in hits:
        path, pdf, pr, text = src.execute("select path, pdf_start, printed_start, text from chunks where id = ?",
                                          (cid,)).fetchone()
        snip = re.sub(r"\s+", " ", text)[:100]
        print(f"{s:.2f} | {Path(path).name[:60]} | p. {pr} (pdf {pdf}) | {snip}")
    return 0


def cmd_reindex(a) -> int:
    """Give an existing verse index the current span indexes: works on a copy, which then takes
    the file's place, so readers always see a whole file."""
    import os
    import shutil
    f = Path(a.db) if a.db else refs_path(a.src)
    tmp = f.with_name(f.name + ".reindex")
    open_index(a.src, f).close()                   # fresh, and built for this index
    t0, state = time.time(), (f.stat().st_mtime_ns, f.stat().st_size)
    try:
        shutil.copy2(f, tmp)
        d = sqlite3.connect(tmp)
        m = {k: json.loads(v) for k, v in d.execute("select k, v from meta")}
        if not make_indexes(d) and "widest" in m:
            d.close()
            print("already current")
            return 0
        w = width_meta(d, m["chunks"], m["max_id"])
        d.execute("insert or replace into meta values ('widest', ?)", (json.dumps(w),))
        d.commit()
        d.execute("vacuum")
        d.close()
        if (f.stat().st_mtime_ns, f.stat().st_size) != state:
            raise SystemExit(f"{f} changed meanwhile; nothing was replaced")
        os.replace(tmp, f)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"{f.name}: {f.stat().st_size / 1e6:.1f} MB in {time.time() - t0:.0f} s")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--src", default=str(SRC))
    b.add_argument("--out", help="default: <src stem>.refs.sqlite next to the index")
    b.add_argument("--workers", type=int, default=8)
    ri = sub.add_parser("reindex", help="give an existing file the current span indexes (P8.52)")
    ri.add_argument("--src", default=str(SRC))
    ri.add_argument("--db", help="default: the index's .refs.sqlite")
    lk = sub.add_parser("lookup")
    lk.add_argument("ref")
    lk.add_argument("--db", help="default: the index's .refs.sqlite")
    lk.add_argument("--src", default=str(SRC))
    lk.add_argument("--limit", type=int, default=20)
    lk.add_argument("--passage", action="store_true", help="rank by the chunks' commented passage")
    a = ap.parse_args(argv)
    return {"build": cmd_build, "lookup": cmd_lookup, "reindex": cmd_reindex}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
