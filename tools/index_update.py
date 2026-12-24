# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Incremental update of the search index side files (P5.7e).

After `semsearch.py index` has added or re-chunked some books in an index copy, the two side
files no longer need a full rebuild:

- `<index>.fts5.sqlite` (P6.3, `semsearch.build_fts`): only the chunks whose id or text changed
  are written. The table is contentless, so each removed or changed chunk is deleted with its
  old folded text, read from the index as it was before (`--prev`).
- `<index>.refs.sqlite` (P6.5, `verse_index`): the rows of every file whose chunks changed are
  deleted and rebuilt with `verse_index.file_refs`, the function the full build uses.

Then the meta stamps are rewritten (chunk count, largest id) so `fts_connect` and
`verse_index.open_index` accept the files. The FTS table is not optimized and the refs file is
not vacuumed: optimizing or vacuuming rewrites every page, while appending leaves most
fixed-offset publish pieces unchanged (P8.5c). The lemma file (`<index>.lemmas.sqlite`, about 3 s)
is rebuilt whole from the updated FTS vocabulary.

    uv run tools/index_update.py --prev <index before> --db <index after> [--workers 4] [--no-lemmas]

The side files next to `--db` must be the ones built for `--prev` (copies of the live ones, as
`add_books` clones them). A file built for another index, another FTS or refs version, or a
fold function that no longer gives the same text raises `NeedsRebuild`, and the caller runs the
full build. The output is checked against a full rebuild by `tools/experiments/p57e_identity.py`.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sqlite3
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from oscompat import ro_uri  # noqa: E402

MAX_WORKERS = 4                 # P5.7e: other runs share the Mac at night


class NeedsRebuild(RuntimeError):
    pass


def _meta(con) -> dict:
    return {k: json.loads(v) for k, v in con.execute("select k, v from meta")}


def chunk_rows(db: Path) -> dict[int, tuple]:
    """id -> (hash, path, line_start, line_end, pdf_start, printed_start, book_id, gospel, lang)."""
    c = sqlite3.connect(ro_uri(db), uri=True)
    try:
        return {r[0]: r[1:] for r in c.execute(
            "select id, hash, path, line_start, line_end, pdf_start, printed_start, book_id, gospel, lang "
            "from chunks")}
    finally:
        c.close()


def diff(prev: dict[int, tuple], new: dict[int, tuple]) -> dict:
    """Chunks to delete and add in the FTS table (text changed) and files to redo in the refs
    file (any column a reference row depends on changed)."""
    fts_del = sorted(i for i, r in prev.items() if i not in new or new[i][0] != r[0])
    fts_add = sorted(i for i, r in new.items() if i not in prev or prev[i][0] != r[0])
    changed = [i for i in set(prev) | set(new) if prev.get(i) != new.get(i)]
    paths = sorted({r[1] for i in changed for r in (prev.get(i), new.get(i)) if r})
    return {"fts_del": fts_del, "fts_add": fts_add, "paths": paths, "changed": len(changed)}


def stamp(db: Path) -> dict:
    c = sqlite3.connect(ro_uri(db), uri=True)
    try:
        n, mx = c.execute("select count(*), coalesce(max(id), 0) from chunks").fetchone()
    finally:
        c.close()
    return {"chunks": n, "max_id": mx}


def update_fts(prev_db: Path, db: Path, d: dict, fts_file: Path | None = None) -> dict:
    import semsearch as S
    f = S.fts_path(db) if fts_file is None else Path(fts_file)
    if not f.exists():
        raise NeedsRebuild(f"no FTS file {f}")
    con = sqlite3.connect(f)
    try:
        m = _meta(con)
        want = stamp(prev_db)
        cur = stamp(db)
        if m.get("version") in S.FTS_VERSIONS and {k: m.get(k) for k in cur} == cur and cur != want:
            return {"fts": str(f), "note": "already current (a resumed run)"}
        if m.get("version") not in S.FTS_VERSIONS or {k: m.get(k) for k in want} != want:
            raise NeedsRebuild(f"FTS file {f} was not built for the previous index "
                               f"(meta {m.get('version')} {m.get('chunks')}/{m.get('max_id')}, wanted "
                               f"{S.FTS_VERSION} {want['chunks']}/{want['max_id']})")
        t0 = time.perf_counter()
        old = sqlite3.connect(ro_uri(prev_db), uri=True)
        new = sqlite3.connect(ro_uri(db), uri=True)
        head = m.get("version") == S.FTS_HEAD_VERSION    # P6.3d: a head column and table too
        new_heads = S.chunk_heads(new, ids=list(d["fts_add"])) if head else {}
        con.execute("begin")
        if head:
            dels = ("insert into fts(fts, rowid, body, head) values ('delete', ?, ?, ?)",
                    "insert into fts(rowid, body, head) values (?, ?, ?)")
        else:
            dels = ("insert into fts(fts, rowid, body) values ('delete', ?, ?)",
                    "insert into fts(rowid, body) values (?, ?)")
        for n, (ids, src, sql) in enumerate(((d["fts_del"], old, dels[0]), (d["fts_add"], new, dels[1]))):
            for k in range(0, len(ids), 900):
                part = ids[k:k + 900]
                ph = ",".join("?" * len(part))
                rows = src.execute(f"select id, text from chunks where id in ({ph})", part).fetchall()
                if len(rows) != len(part):
                    raise NeedsRebuild("chunk ids vanished while updating the FTS table")
                if not head:
                    con.executemany(sql, [(i, S.fts_fold(t)) for i, t in sorted(rows)])
                    continue
                if n == 0:                               # a contentless delete needs the old head
                    hd = dict(con.execute(f"select id, text from head where id in ({ph})", part))
                    con.execute(f"delete from head where id in ({ph})", part)
                else:
                    hd = {i: new_heads.get(i, "") for i in part}
                    con.executemany("insert or replace into head values (?, ?)", sorted(hd.items()))
                con.executemany(sql, [(i, S.fts_fold(t), S.fts_fold(hd.get(i, ""))) for i, t in sorted(rows)])
        old.close()
        new.close()
        st = stamp(db)
        meta = m | st | {"src": str(db), "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                         "updated": {"deleted": len(d["fts_del"]), "added": len(d["fts_add"])}}
        con.executemany("insert or replace into meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    return {"fts": str(f), "deleted": len(d["fts_del"]), "added": len(d["fts_add"]),
            "seconds": round(time.perf_counter() - t0, 2)}


def update_refs(prev_db: Path, db: Path, d: dict, workers: int = MAX_WORKERS, refs_file: Path | None = None) -> dict:
    import verse_index as V
    f = V.refs_path(db) if refs_file is None else Path(refs_file)
    if not f.exists():
        raise NeedsRebuild(f"no verse index {f}")
    con = sqlite3.connect(f)
    try:
        m = _meta(con)
        want = stamp(prev_db)
        cur = stamp(db)
        if m.get("version") == V.VERSION and {k: m.get(k) for k in cur} == cur and cur != want:
            return {"refs": str(f), "note": "already current (a resumed run)"}
        if m.get("version") != V.VERSION or {k: m.get(k) for k in want} != want:
            raise NeedsRebuild(f"verse index {f} was not built for the previous index")
        t0 = time.perf_counter()
        old = chunk_rows(prev_db)
        newr = chunk_rows(db)
        paths = set(d["paths"])
        drop = sorted({i for i, r in old.items() if r[1] in paths} | {i for i, r in newr.items() if r[1] in paths})
        con.execute("begin")
        for k in range(0, len(drop), 900):
            part = drop[k:k + 900]
            q = ",".join("?" * len(part))
            con.execute(f"delete from verses where chunk_id in ({q})", part)
            con.execute(f"delete from passages where chunk_id in ({q})", part)
        live = sorted(p for p in paths if any(r[1] == p for r in newr.values()))
        n = 0
        args = [(str(db), p) for p in live]
        if args:
            w = max(1, min(workers, MAX_WORKERS, len(args)))
            with mp.get_context("spawn").Pool(w) as pool:
                for rows in pool.imap(V.file_refs, args, chunksize=1):
                    con.executemany("insert into verses values (?,?,?,?,?,?,?,?,?,?,?)",
                                    [r for r in rows if r[5] != -1])
                    con.executemany("insert into passages values (?,?,?,?,?)",
                                    [(r[0], r[1], r[3], r[4], r[6][8:]) for r in rows if r[5] == -1])
                    n += sum(1 for r in rows if r[5] != -1)
        s = sqlite3.connect(ro_uri(db), uri=True)
        files = s.execute("select count(*) from files").fetchone()[0]
        s.close()
        st = stamp(db)
        meta = m | st | {
            "src": str(db), "files": files,
            "postings": con.execute("select count(*) from verses").fetchone()[0],
            "chunks_with_ref": con.execute("select count(distinct chunk_id) from verses").fetchone()[0],
            "implicit": con.execute("select sum(implicit) from verses").fetchone()[0],
            "kinds": dict(con.execute("select kind, count(*) from verses group by kind").fetchall()),
            "chunks_with_passage": con.execute("select count(*) from passages").fetchone()[0],
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "updated": {"files": len(live), "dropped_chunks": len(drop), "postings_added": n}}
        moved = V.make_indexes(con)
        meta["widest"] = V.width_meta(con, st["chunks"], st["max_id"])
        con.executemany("insert or replace into meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
        con.commit()
        if moved:                                  # once: put the new indexes' pages in order
            try:
                con.execute("vacuum")
            except sqlite3.Error as e:             # e.g. no room; the file is right, only slower
                print(f"index_update: {f.name} not compacted ({e})", file=sys.stderr)
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    return {"refs": str(f), "files": len(live), "dropped_chunks": len(drop), "postings_added": n,
            "seconds": round(time.perf_counter() - t0, 2)}


def update_vecq(prev_db: Path, db: Path, vecq_file: Path | None = None) -> dict:
    """P8.21: the fast-KNN copies (`<index>.vecq.sqlite`, P6.4c) follow the vectors: rows of
    chunk ids gone from the index are deleted, rows of new ids are added from the index's `vec`
    table (a kept chunk keeps its id and its vector). Raises NeedsRebuild when the file was not
    built for `prev_db`; the caller then runs `semsearch.build_vecq`. P8.31: `semsearch.index_files`
    writes the new rows into the file itself (stamped current); an index without `vec` has no
    other source, so a file still stamped for `prev_db` then raises NeedsRebuild."""
    import numpy as np
    import semsearch as S
    f = S.vecq_path(db) if vecq_file is None else Path(vecq_file)
    if not f.exists():
        raise NeedsRebuild(f"no vecq file {f}")
    con = sqlite3.connect(f)
    try:
        m = _meta(con)
        want, cur = stamp(prev_db), stamp(db)
        if m.get("version") != S.VECQ_VERSION or {k: m.get(k) for k in want} != want:
            if m.get("version") == S.VECQ_VERSION and {k: m.get(k) for k in cur} == cur:
                return {"vecq": str(f), "note": "already current (written with the chunks, or a resumed run)"}
            raise NeedsRebuild(f"vecq file {f} was not built for the previous index")
        t0 = time.perf_counter()
        old = {i for (i,) in sqlite3.connect(ro_uri(prev_db), uri=True).execute("select id from chunks")}
        src = sqlite3.connect(ro_uri(db), uri=True)
        try:
            import sqlite_vec
            src.enable_load_extension(True)
            sqlite_vec.load(src)
            src.enable_load_extension(False)
        except (ImportError, AttributeError, sqlite3.Error):
            pass
        if not S.has_f32(src):
            src.close()
            if cur == want:
                return {"vecq": str(f), "note": "already current (no chunk change)"}
            raise NeedsRebuild(f"index {db} has no float32 `vec` table and {f.name} lacks its new vectors")
        new = {i for (i,) in src.execute("select id from chunks")}
        gone, added = sorted(old - new), sorted(new - old)
        con.execute("begin")
        for k in range(0, len(gone), 900):
            part = gone[k:k + 900]
            ph = ",".join("?" * len(part))
            con.execute(f"delete from bits where id in ({ph})", part)
            con.execute(f"delete from f16 where id in ({ph})", part)
        for k in range(0, len(added), 900):
            part = added[k:k + 900]
            ph = ",".join("?" * len(part))
            rows = src.execute(f"select rowid, embedding from vec where rowid in ({ph})", part).fetchall()
            if len(rows) != len(part):
                raise NeedsRebuild("chunks without a vector in the index")
            mat = np.frombuffer(b"".join(e for _, e in rows), dtype=np.float32).reshape(len(rows), S.DIM)
            bits = np.packbits(mat > 0, axis=1, bitorder="little")
            f16 = mat.astype(np.float16)
            con.executemany("insert or replace into bits values (?, ?)",
                            [(r, bits[j].tobytes()) for j, (r, _) in enumerate(rows)])
            con.executemany("insert or replace into f16 values (?, ?)",
                            [(r, f16[j].tobytes()) for j, (r, _) in enumerate(rows)])
        src.close()
        n = con.execute("select count(*) from bits").fetchone()[0]
        meta = m | cur | {"vectors": n, "src": str(db), "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                          "updated": {"deleted": len(gone), "added": len(added)}}
        con.executemany("insert or replace into meta values (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    return {"vecq": str(f), "deleted": len(gone), "added": len(added), "seconds": round(time.perf_counter() - t0, 2)}


def update(prev_db: Path | str, db: Path | str, workers: int = MAX_WORKERS, lemmas: bool = True) -> dict:
    prev_db, db = Path(prev_db), Path(db)
    if prev_db.resolve() == db.resolve():
        raise SystemExit("--prev and --db are the same file")
    t0 = time.perf_counter()
    d = diff(chunk_rows(prev_db), chunk_rows(db))
    out = {"changed_chunks": d["changed"], "files": len(d["paths"])}
    out["fts"] = update_fts(prev_db, db, d)
    out["refs"] = update_refs(prev_db, db, d, workers)
    if lemmas:
        import semsearch as S
        t1 = time.perf_counter()
        out["lemmas"] = S.build_lemmas(db)
        out["lemmas_s"] = round(time.perf_counter() - t1, 2)
    out["seconds"] = round(time.perf_counter() - t0, 2)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--prev", required=True, help="the index before semsearch.py index ran (read only)")
    ap.add_argument("--db", required=True, help="the updated index; its side files are updated in place")
    ap.add_argument("--workers", type=int, default=MAX_WORKERS)
    ap.add_argument("--no-lemmas", action="store_true")
    a = ap.parse_args(argv)
    try:
        print(json.dumps(update(a.prev, a.db, a.workers, not a.no_lemmas), ensure_ascii=False))
    except NeedsRebuild as e:
        print(json.dumps({"needs_rebuild": str(e)}))
        return 3
    return 0


if __name__ == "__main__":
    os.environ.setdefault("OMP_NUM_THREADS", str(MAX_WORKERS))
    sys.exit(main())
