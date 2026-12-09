# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Tests for tools/index_update.py (P5.7e): an incremental update of the FTS5 and verse side
files gives the same vocabulary, the same bm25 answers and the same reference rows as a full
rebuild, when chunks are added, changed and removed.

Run: uv run --with pytest pytest tools/test_index_update.py
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import index_update as U  # noqa: E402
import semsearch as S  # noqa: E402
import verse_index as V  # noqa: E402

TEXTS = {
    "a": ["# Mc 1,16-20\n\nGesù chiama i primi discepoli lungo il mare di Galilea (Mc 1,16).",
          "Il regno di Dio è vicino: convertitevi e credete al vangelo (Mc 1,15)."],
    "b": ["The parable of the sower in Mark 4:3-9 speaks of seed and soil.",
          "Jesus explains the parable to the Twelve (Mark 4:10-20)."],
    "c": ["La parabole du semeur (Mc 4,3-9) et la lampe sous le boisseau (Mc 4,21)."],
}


def make_index(db: Path, files: dict[str, list[str]], lib: Path, start_ids: dict[str, int]) -> None:
    db.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(db)
    c.executescript(S.SCHEMA)
    for name, chunks in files.items():
        path = str(lib / f"{name}.md")
        Path(path).write_text("\n".join(["<!-- p. 1 | pdf 1 -->"] + chunks) + "\n", encoding="utf-8")
        c.execute("insert into files (path, book_id, n_chunks, gospel, lang) values (?, ?, ?, 'mark', 'it')",
                  (path, name, len(chunks)))
        for k, t in enumerate(chunks):
            c.execute("insert into chunks (id, path, line_start, line_end, pdf_start, printed_start, hash, book_id, "
                      "gospel, lang, text) values (?, ?, ?, ?, 1, '1', ?, ?, 'mark', 'it', ?)",
                      (start_ids[name] + k, path, k + 2, k + 2, S.text_hash(t), name, t))
    c.commit()
    c.close()


def full_side(db: Path, head: bool = False) -> None:
    S.build_fts(db, log=lambda m: None, head=head)
    assert V.main(["build", "--src", str(db), "--workers", "1"]) == 0


def vocab(f: Path) -> list:
    c = sqlite3.connect(":memory:")
    c.execute("attach database ? as f", (str(f),))
    c.execute("create virtual table temp.v using fts5vocab(f, fts, row)")
    return c.execute("select term, doc, cnt from temp.v order by term").fetchall()


def bm25(f: Path, q: str) -> list:
    c = sqlite3.connect(f)
    return c.execute("select rowid, round(bm25(fts), 9) from fts where fts match ? order by rank, rowid",
                     (q,)).fetchall()


def refs(f: Path) -> tuple[list, list]:
    c = sqlite3.connect(f)
    return (c.execute("select * from verses order by 1, 2, 3, 4, 5, 6, 7, 8").fetchall(),
            c.execute("select * from passages order by 1, 2, 3, 4").fetchall())


@pytest.fixture(params=[False, True], ids=["body", "head"])
def setup(tmp_path, request):
    head = request.param                       # P6.3d: the FTS file with the head column and table
    lib = tmp_path / "lib"
    lib.mkdir()
    prev = tmp_path / "prev" / "semsearch.sqlite"
    make_index(prev, {"a": TEXTS["a"], "b": TEXTS["b"]}, lib, {"a": 1, "b": 10})
    full_side(prev, head)
    # after: a's second chunk changed, b removed, c added (ids 20-)
    new_a = [TEXTS["a"][0], "Il tempo è compiuto: convertitevi (Mc 1,15), dice Gesù in Galilea."]
    inc = tmp_path / "inc" / "semsearch.sqlite"
    full = tmp_path / "full" / "semsearch.sqlite"
    for db in (inc, full):
        make_index(db, {"a": new_a, "c": TEXTS["c"]}, lib, {"a": 1, "c": 20})
    for side in ("fts5", "refs"):
        shutil.copy(prev.with_name(f"semsearch.{side}.sqlite"), inc.with_name(f"semsearch.{side}.sqlite"))
    full_side(full, head)
    return prev, inc, full


def test_incremental_equals_full_rebuild(setup):
    prev, inc, full = setup
    out = U.update(prev, inc, workers=1, lemmas=False)
    assert out["fts"]["deleted"] == 3 and out["fts"]["added"] == 2       # b's 2 chunks + a's old chunk 2
    f_inc, f_full = S.fts_path(inc), S.fts_path(full)
    assert vocab(f_inc) == vocab(f_full)
    hd = "select id, text from head order by id"
    if S.fts_has_head(sqlite3.connect(f_full)):
        assert sqlite3.connect(f_inc).execute(hd).fetchall() == sqlite3.connect(f_full).execute(hd).fetchall()
    for q in ("parabole", "convertitevi", "parable", "galilea", "sower"):
        assert bm25(f_inc, q) == bm25(f_full, q), q
    assert bm25(f_inc, "sower") == []                                    # b is gone
    r_inc = refs(V.refs_path(inc))
    assert r_inc == refs(V.refs_path(full))
    assert len(r_inc[0]) >= 4 and {r[1] for r in r_inc[0]} == {"a", "c"}   # references found, b's gone
    # the stamps now match the new index, so the readers accept the files
    S.fts_connect(str(inc)).close()
    V.open_index(inc).close()


def test_refuses_side_files_of_another_index(setup):
    prev, inc, full = setup
    with pytest.raises(U.NeedsRebuild):
        U.update(full, inc, workers=1, lemmas=False)                    # FTS built for prev, not full


def test_resume_is_a_no_op(setup):
    prev, inc, full = setup
    U.update(prev, inc, workers=1, lemmas=False)
    again = U.update(prev, inc, workers=1, lemmas=False)
    assert "already current" in again["fts"]["note"] and "already current" in again["refs"]["note"]
    assert vocab(S.fts_path(inc)) == vocab(S.fts_path(full))


def test_diff():
    prev = {1: ("h1", "p"), 2: ("h2", "p"), 3: ("h3", "q")}
    new = {1: ("h1", "p"), 2: ("hX", "p"), 4: ("h4", "r")}
    d = U.diff(prev, new)
    assert d["fts_del"] == [2, 3] and d["fts_add"] == [2, 4] and d["paths"] == ["p", "q", "r"]
    json.dumps(d)
