# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "numpy>=1.26", "sqlite-vec>=0.1.6"]
# ///
"""Tests for tools/semsearch.py (no model: a hashing fake embedder).
Run: uv run --with pytest --with numpy --with sqlite-vec pytest tools/test_semsearch.py"""

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import semsearch as S  # noqa: E402


@pytest.fixture(autouse=True)
def _no_router(monkeypatch):
    """The tests below pin the fusion of decision 0031 + P6.3c; the P6.3b router has its own
    tests (`router=True`)."""
    monkeypatch.setattr(S, "ROUTER_DEFAULT", False)


class FakeEmb:
    """Bag-of-words hashing vectors: similar text gets similar vectors; counts calls."""
    tag, dtype, device = "fake@0", "fp32", "cpu"

    def __init__(self):
        self.calls = 0

    def encode(self, texts, batch=8):
        self.calls += len(texts)
        out = np.zeros((len(texts), S.DIM), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in t.lower().split():
                out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % S.DIM] += 1
            n = np.linalg.norm(out[i])
            out[i] /= n or 1
        return out


def para(words: int, tag: str) -> str:
    return " ".join(f"{tag}{i % 50}" for i in range(words)) + "."


def book(tmp: Path, name: str, body: list[str], **fm) -> Path:
    meta = {"book_id": "b" + name, "author": ["Doe, J."], "title": "T " + name, "year": "1990",
            "lang": "en", "gospel": ["Mark"], "pipeline": "pipeline-8", "input_hash": "h1"} | fm
    lines = ["---"] + [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items()] + ["---", ""]
    p = tmp / f"{name}.pdf.md"
    p.write_text("\n".join(lines + body) + "\n", encoding="utf-8")
    return p


BODY = ["<!-- p. 1 | pdf 3 -->", "## Chapter one", "", para(200, "alpha"), "", para(200, "beta"), "",
        "<!-- running_header \"MARK 1\" -->", "", "<!-- p. 2 | pdf 4 -->", para(200, "gamma"), "",
        "<!-- toc -->", "Contents line 12", "", "<!-- p.  | pdf 5 | review -->",
        "## Chapter two", "", para(250, "delta"), "", para(250, "epsilon"), ""]


def test_front_and_paragraphs():
    meta, body = S.read_front(["---", 'lang: "it"', "---", "", "x"])
    assert meta == {"lang": "it"} and body == 3
    paras = S.paragraphs(BODY, 0)
    texts = [p.text for p in paras]
    assert not any("Contents" in t for t in texts)                 # toc left out
    assert not any("MARK 1" in t for t in texts)                   # running header left out
    assert paras[0].heading and paras[0].pdf == 3 and paras[0].printed == "1"
    assert [p.pdf for p in paras if "gamma" in p.text] == [4]
    assert [p.printed for p in paras if "delta" in p.text] == [None]   # empty p. = unknown


def test_chunks_sizes_pages_and_headings(tmp_path):
    meta, chunks = S.chunk_file(book(tmp_path, "a", BODY))
    assert meta["book_id"] == "ba"
    assert all(c.tokens <= S.TMAX for c in chunks)
    # every kept paragraph is in exactly one chunk, in order
    allt = "\n\n".join(c.text for c in chunks)
    for tag, n in (("alpha", 200), ("beta", 200), ("gamma", 200), ("delta", 250), ("epsilon", 250)):
        assert allt.count(para(n, tag)) == 1
    # a heading never ends a chunk; chapter two starts a chunk
    assert not any(c.text.rstrip().split("\n")[-1].startswith("#") for c in chunks)
    assert chunks[0].text.startswith("## Chapter one")
    gam = next(c for c in chunks if "gamma0" in c.text)
    assert (4, "2") in gam.pages
    # line ranges point at the file lines
    lines = (tmp_path / "a.pdf.md").read_text().split("\n")
    for c in chunks:
        assert c.text.split("\n")[0] == lines[c.line_start - 1]
        assert c.text.split("\n")[-1] == lines[c.line_end - 1]


def test_short_pieces_merge_and_long_paragraph_splits():
    body = ["<!-- p. 1 | pdf 1 -->", para(40, "a"), "", para(40, "b"), "", para(40, "c")]
    _, ch = S.chunk_lines(body)
    assert len(ch) == 1                                            # three short paragraphs merge
    long = ["<!-- p. 1 | pdf 1 -->"] + [para(60, f"l{i}x") for i in range(20)]   # one paragraph, 20 lines
    _, ch = S.chunk_lines(long)
    assert len(ch) > 1 and all(c.tokens <= S.TMAX for c in ch)
    assert ch[0].line_start == 2 and ch[-1].line_end == 21


def test_paragraph_across_page_marker_keeps_both_pages():
    body = ["<!-- p. 9 | pdf 11 -->", "first half of a sentence", "<!-- p. 10 | pdf 12 -->",
            "and its end."]
    _, ch = S.chunk_lines(body)
    assert len(ch) == 1 and ch[0].pages == [(11, "9"), (12, "10")]


def vq_ids(db) -> list[int]:
    """P8.31: the chunk ids of the `.vecq` fp16 rows, after checking the file is stamped for
    the index's current chunks (the writers keep it in step)."""
    c = sqlite3.connect(S.vecq_path(db))
    try:
        m = {k: json.loads(v) for k, v in c.execute("select k, v from meta")}
        ids = [i for (i,) in c.execute("select id from f16 order by id")]
        assert [i for (i,) in c.execute("select id from bits order by id")] == ids
    finally:
        c.close()
    i = sqlite3.connect(db)
    try:
        assert {k: m[k] for k in ("chunks", "max_id")} == S._index_stamp(i) and m["vectors"] == len(ids)
        assert ids == [x for (x,) in i.execute("select id from chunks order by id")]
    finally:
        i.close()
    return ids


def test_incremental_index_and_prune(tmp_path):
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", BODY)
    b = book(tmp_path, "b", BODY[:6], book_id="bb", lang="it")
    st = S.index_files(con, [a, b], emb, log=lambda *_: None)
    n = con.execute("select count(*) from chunks").fetchone()[0]
    assert st["embedded"] + st["reused"] == n and emb.calls == st["embedded"]
    # rerun: nothing embedded
    emb.calls = 0
    st = S.index_files(con, [a, b], emb, log=lambda *_: None)
    assert st["skipped"] == 2 and emb.calls == 0
    # change one paragraph and input_hash: only the changed chunk is embedded
    body2 = list(BODY)
    body2[-2] = para(250, "zeta")
    book(tmp_path, "a", body2, input_hash="h2")
    st = S.index_files(con, [a], emb, log=lambda *_: None)
    assert emb.calls == 1 and st["dropped"] == 1
    assert con.execute("select count(*) from chunks").fetchone()[0] == n
    assert not S.has_f32(con) and len(vq_ids(tmp_path / "i.sqlite")) == n      # P8.31: no float32 table
    # same text, new input_hash: re-chunked, nothing embedded
    emb.calls = 0
    book(tmp_path, "a", body2, input_hash="h3")
    S.index_files(con, [a], emb, log=lambda *_: None)
    assert emb.calls == 0
    # removed file: its chunks go
    b.unlink()
    dropped = S.prune(con, {S.rel(a)})
    assert dropped > 0
    assert con.execute("select count(*) from chunks where book_id = 'bb'").fetchone()[0] == 0
    assert len(vq_ids(tmp_path / "i.sqlite")) == con.execute("select count(*) from chunks").fetchone()[0]


def test_page_size_of_a_new_index_and_of_an_old_one(tmp_path):
    """P8.53: a new index has 16 KB pages; an existing file keeps the size it has."""
    new, old = tmp_path / "new.sqlite", tmp_path / "old.sqlite"
    c = sqlite3.connect(old)
    c.execute("pragma page_size=4096")
    c.execute("create table t(x)")
    c.commit()
    c.close()
    for f, size in ((new, 16384), (old, 4096)):
        for _ in range(2):                         # made, then opened again
            con = S.connect(f)
            con.commit()
            assert con.execute("pragma page_size").fetchone()[0] == size
            con.close()
        assert f.stat().st_size % size == 0


def test_drop_named_paths(tmp_path, capsys):
    """add_books: a book deleted from its folder leaves the index by path (`semsearch drop`),
    while its library file may still be on disk; other files are untouched."""
    db = tmp_path / "i.sqlite"
    con = S.connect(db)
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", BODY)
    b = book(tmp_path, "b", BODY[:6], book_id="bb", lang="it")
    S.index_files(con, [a, b], emb, log=lambda *_: None)
    n_a = con.execute("select count(*) from chunks where path = ?", (S.rel(a),)).fetchone()[0]
    con.close()
    assert S.main(["drop", "--db", str(db), S.rel(b), "library/not/there.md"]) == 0
    st = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert st["dropped_files"] == 1 and st["dropped_chunks"] > 0
    con = S.connect(db)
    assert [r[0] for r in con.execute("select path from files")] == [S.rel(a)]
    assert con.execute("select count(*) from chunks").fetchone()[0] == n_a
    assert len(vq_ids(db)) == n_a
    with pytest.raises(SystemExit, match="no index"):
        S.main(["drop", "--db", str(tmp_path / "missing.sqlite"), "x"])


def test_model_mismatch_refused(tmp_path):
    con = S.connect(tmp_path / "i.sqlite")
    S.check_model(con, FakeEmb())
    other = FakeEmb()
    other.dtype = "fp16"
    with pytest.raises(SystemExit):
        S.check_model(con, other)


def test_search_filters_lexical_and_hybrid(tmp_path):
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", ["<!-- p. 5 | pdf 7 -->", "Jesus calls the fishers of men by the sea, Mk 1:16.",
                             "", para(320, "filler")])
    b = book(tmp_path, "b", ["<!-- p. 8 | pdf 9 -->", "Gesù chiama i pescatori, Mc 1,16-20, ἐξουσία.",
                             "", para(320, "riempi")], book_id="bb", lang="it", author=["Rossi, M."])
    S.index_files(con, [a, b], emb, log=lambda *_: None)
    flt = S.Filters()
    sem = S.semantic(con, emb, "fishers of men by the sea", 5, flt)
    assert sem and S.chunk_hits(con, sem[0][0])[0] == "ba"
    assert all(S.chunk_hits(con, c)[0] == "bb" for c, _ in S.semantic(con, emb, "x", 5, S.Filters(lang="it")))
    assert all(S.chunk_hits(con, c)[0] == "bb" for c, _ in S.semantic(con, emb, "x", 5, S.Filters(author="rossi")))
    assert S.semantic(con, emb, "x", 5, S.Filters(lang="fr")) == []
    # eval filters name the author as "Family, G.": matched on the family name
    assert {S.chunk_hits(con, c)[0] for c, _ in S.semantic(con, emb, "x", 5, S.Filters(author="Rossi, Mario"))} == {"bb"}
    # Bible reference in the query hits both languages via libsearch's regex
    lex = S.lexical(con, "Mark 1:16", 5, flt, lib_root=Path("/"))
    assert {S.chunk_hits(con, c)[0] for c, _ in lex} == {"ba", "bb"}
    # Greek, accent-insensitive
    lex = S.lexical(con, "εξουσια", 5, flt, lib_root=Path("/"))
    assert [S.chunk_hits(con, c)[0] for c, _ in lex] == ["bb"]
    hyb = S.rrf([lex, sem], 5)
    assert hyb[0][0] in {c for c, _ in lex} | {c for c, _ in sem}
    line = S.fmt_hit(con, sem[0][0], sem[0][1])
    first = a.read_text().split(chr(10)).index("<!-- p. 5 | pdf 7 -->") + 2
    assert f":{first} | p. 5 (pdf 7) | " in line


def test_query_patterns():
    labels = [l for l, _ in S.query_patterns('What does Marcus say about "new exodus" in Mk 1:2-3?')]
    assert "new exodus" in labels and "Marcus" in labels
    assert "What" not in labels and "about" not in labels
    assert any("1:2" in l for l in labels)


def test_rrf_and_scoring(tmp_path):
    assert S.rrf([[(1, 9), (2, 8)], [(2, 1), (3, 1)]], 3)[0][0] == 2
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", BODY)
    S.index_files(con, [a], emb, log=lambda *_: None)
    ids = [c for (c,) in con.execute("select id from chunks order by line_start")]
    q = {"expected": [{"book_id": "ba", "pdf_page": 5, "relevance": 2},
                      {"book_id": "ba", "pdf_page": 3, "relevance": 1},
                      {"book_id": "zz", "pdf_page": 1, "relevance": 2}]}
    s = S.score_question(q, list(reversed(ids)), con, 10, {"ba"})
    assert s["hit"] == 1 and s["recall"] == 1.0 and s["mrr"] == 1.0   # zz not indexed: ignored
    s = S.score_question(q, ids[:1], con, 10, {"ba"})                   # first chunk: pdf 3 only
    assert s["recall"] == pytest.approx(0.5 / 1.5) and s["mrr"] == 1.0
    assert S.score_question({"expected": [{"book_id": "zz", "pdf_page": 1}]}, ids, con, 10, {"ba"}) is None


def test_genre_filter_reads_front_matter(tmp_path):
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", ["<!-- p. 5 | pdf 7 -->", para(320, "alpha")], genre=["patristic", "homiletic"])
    b = book(tmp_path, "b", ["<!-- p. 8 | pdf 9 -->", para(320, "beta")], book_id="bb", genre=["exegetical"])
    S.index_files(con, [a, b], emb, log=lambda *_: None)
    hits = S.semantic(con, emb, "x", 5, S.Filters(genre="Fathers", lib_root=Path("/")))
    assert hits and {S.chunk_hits(con, c)[0] for c, _ in hits} == {"ba"}
    assert S.semantic(con, emb, "x", 5, S.Filters(genre="background", lib_root=Path("/"))) == []


# ---------------------------------------------------------------- P6.0f: rg terms and fusion

def test_query_lang_and_foreign():
    assert S.query_lang("Các nhà chú giải nói gì về Mc 4,26-29?") == "vi"
    assert S.query_lang("Che cosa significa la parola nel testo?") == "it"
    assert S.query_lang("What does the word mean in the text?") == "en"
    assert S.foreign_query("Các nhà chú giải nói gì về Mc 4,26-29?", S.Filters())
    assert S.foreign_query("Che cosa dice il commento?", S.Filters(lang="en"))
    assert not S.foreign_query("What does the commentary say?", S.Filters(lang="en"))


def test_query_terms_kinds_quotes_and_short_greek():
    t = {x.label: x.kind for x in S.query_terms(
        "Is it Smith's reading (Mk 4:12) where the 'little flock' is the ἵνα clause, as Weeden argued?")}
    assert t["little flock"] == "phrase" and t["ἵνα"] == "greek" and t["Weeden"] == "name"
    assert any(k == "ref" for k in t.values())
    assert not any(l.startswith("s reading") for l in t)        # a possessive does not open a quote
    assert "argued" not in t                                   # question wording is a stopword


def common_index(tmp_path, monkeypatch):
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    files = []
    for i in range(12):                     # "widget" is in every book, "zorblax" in one
        extra = " zorblax quibbleton" if i == 3 else ""
        files.append(book(tmp_path, f"c{i}", ["<!-- p. 1 | pdf 1 -->",
                                              f"The widget turns here{extra}.", "", para(320, f"w{i}x")],
                          book_id=f"c{i}"))
    S.index_files(con, files, emb, log=lambda *_: None)
    monkeypatch.setattr(S, "DF_MIN", 0)
    monkeypatch.setattr(S, "DF_MAX", 0.5)
    S._SAMPLES.clear()
    S._SPANS.clear()
    return con, emb


def test_df_drop_keeps_rare_words_and_rescores_with_common(tmp_path, monkeypatch):
    con, _ = common_index(tmp_path, monkeypatch)
    plan = S.lexical_plan(con, "Where does the widget turn into a zorblax?", S.Filters())
    kinds = {t.label: t.kind for t in plan}
    assert kinds == {"widget": "common", "turn": "common", "zorblax": "word"}
    assert S.lexical_strength(plan) == "weak"
    lex = S.lexical(con, "Where does the widget turn into a zorblax?", 5, S.Filters(), lib_root=Path("/"))
    assert [S.chunk_hits(con, c)[0] for c, _ in lex] == ["c3"]   # only the rare word is searched
    # a query of common words only searches nothing
    assert S.lexical(con, "the widget", 5, S.Filters(), lib_root=Path("/")) == []
    monkeypatch.setattr(S, "MAX_WORDS", 1)
    plan = S.lexical_plan(con, "zorblax quibbleton", S.Filters())
    assert [t.kind for t in plan].count("word") == 1 and [t.kind for t in plan].count("common") == 1


def test_foreign_plan_keeps_refs_greek_and_latin_names(tmp_path, monkeypatch):
    con, _ = common_index(tmp_path, monkeypatch)
    plan = S.lexical_plan(con, "Giới chú giải nói gì về Mc 1,13 và chữ ἐπιούσιος theo Lane và Phê-rô?",
                          S.Filters())
    kinds = sorted(t.kind for t in plan)
    labels = {t.label for t in plan}
    assert kinds == ["greek", "name", "ref"] and "Lane" in labels


def test_fuse_routes_by_strength_and_language():
    lex = [(1, 9.0), (2, 8.0), (3, 7.0)]
    sem = [(10, 0.9), (11, 0.8), (2, 0.7)]
    assert S.fuse(lex, sem, 3, "strong", foreign=True) == sem           # Vietnamese: semantic only
    assert S.fuse([], sem, 3, "none") == sem
    strong = [c for c, _ in S.fuse(lex, sem, 4, "strong")]
    weak = [c for c, _ in S.fuse(lex, sem, 4, "weak")]
    assert strong[0] == 2                                               # in both lists
    assert weak.index(10) < weak.index(1)                               # weak rg ranks below semantic
    named = S.fuse(lex, sem, 4, "weak", named=[(50, 0.5)])
    assert dict(named).get(50, 0) < dict(named).get(10, 1)              # named ranks below semantic
    assert 50 in [c for c, _ in S.fuse(lex, sem, 6, "weak", named=[(50, 0.5)])]


def test_named_paths_author_and_title(tmp_path, monkeypatch):
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", ["<!-- p. 1 | pdf 1 -->", para(320, "a")], author=["Quillfeather, J."],
             title="Mark. A Commentary")
    b = book(tmp_path, "b", ["<!-- p. 1 | pdf 1 -->", para(320, "b")], book_id="bb",
             author=["Doe, J."], title="Vangelo di una notte. Commento")
    S.index_files(con, [a, b], emb, log=lambda *_: None)
    S._NAMES.clear()
    flt = S.Filters(lib_root=Path("/"))
    assert S.named_paths(con, "What does Quillfeather say about the storm?", flt) == [S.rel(a)]
    assert S.named_paths(con, "Nel commentario «Vangelo di una notte», perché?", flt) == [S.rel(b)]
    assert S.named_paths(con, "What does the doe say?", flt) == []        # family names are capitalised
    hits = S.run_search(con, emb, "Quillfeather a1 a2", 3, flt, "hybrid")
    assert hits and S.chunk_hits(con, hits[0][0])[0] == "ba"


class FakeReranker:
    """Scores a chunk by how often the query's first word is in it."""
    def __init__(self):
        self.calls = 0

    def score(self, query, texts):
        self.calls += 1
        w = query.split()[0].lower()
        return [t.lower().count(w) for t in texts]


def test_rerank_blends_fused_and_reranker_ranks(tmp_path):
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    files = [book(tmp_path, f"r{i}", ["<!-- p. 1 | pdf 1 -->", ("kappa " * (i * 3)) + para(320, f"r{i}x")],
                  book_id=f"r{i}") for i in range(4)]
    S.index_files(con, files, emb, log=lambda *_: None)
    ids = [c for (c,) in con.execute("select id from chunks order by path")]   # r0 … r3
    ranked = [(c, 1.0) for c in (ids[0], ids[3], ids[1], ids[2])]
    out = S.rerank(con, FakeReranker(), "kappa", ranked, depth=4)
    assert sorted(c for c, _ in out) == sorted(ids)
    assert out[0][0] == ids[3]          # fused 2nd, reranker 1st beats fused 1st, reranker last
    assert S.rerank(con, FakeReranker(), "kappa", ranked, depth=1) == ranked
    rr = FakeReranker()
    hits = S.run_search(con, emb, "kappa r3x1", 3, S.Filters(lib_root=Path("/")), "rerank", reranker=rr)
    assert rr.calls == 1 and len(hits) == 3


def hybrid_index(tmp_path, f32: bool = False, db_name: str = "i.sqlite"):
    """Five small books. `f32`: an index as before P8.31 (the float32 `vec` table and no
    `.vecq` file until `build_vecq`)."""
    db = tmp_path / db_name
    con = S.connect(db, f32=f32)
    emb = FakeEmb()
    S.check_model(con, emb)
    files = [book(tmp_path, f"h{i}", ["<!-- p. 1 | pdf 1 -->",
                                      f"Mk 1:{16 + i} " + ("zorblax " * i) + para(320, f"h{i}x")],
                  book_id=f"h{i}") for i in range(5)]
    S.index_files(con, files, emb, log=lambda *_: None)
    if f32:
        con.close()
        S.vecq_path(db).unlink()
        con = S.connect(db)
    return con, emb


def test_parallel_hybrid_same_ranking_and_stage_timing(tmp_path):
    """P6.0h: rg in a thread gives the same ranking as the serial order; every stage is timed."""
    con, emb = hybrid_index(tmp_path)
    flt = S.Filters(lib_root=Path("/"))
    for q in ("zorblax h3x1 Mk 1:18", "h2x4 h2x5", "the call of zorblax"):
        tp, ts = {}, {}
        par = S.run_search(con, emb, q, 4, flt, "hybrid", timing=tp, parallel=True)
        ser = S.run_search(con, emb, q, 4, flt, "hybrid", timing=ts, parallel=False)
        assert par == ser and par
        for tm in (tp, ts):
            assert {"plan", "encode", "knn", "fuse", "total"} <= set(tm)
            assert ({"rg", "rg_score"} <= set(tm)) == ("zorblax" in q)
            assert all(v >= 0 for v in tm.values())
        assert ("rg_wait" in tp) == ("zorblax" in q) and "rg_wait" not in ts   # h2x4: no rg term
    tm = {}
    S.run_search(con, emb, "zorblax", 3, flt, "rg", timing=tm)
    assert {"plan", "rg", "rg_score", "total"} <= set(tm) and "encode" not in tm
    tm = {}
    S.run_search(con, emb, "zorblax", 3, flt, "semantic", timing=tm)
    assert {"encode", "knn", "total"} == set(tm)
    tm = {}
    S.run_search(con, emb, "zorblax h4x2", 3, flt, "rerank", reranker=FakeReranker(), timing=tm)
    assert "rerank" in tm and tm["total"] >= tm["rerank"]


def test_query_vector_cache(tmp_path, monkeypatch):
    con, emb = hybrid_index(tmp_path)
    flt = S.Filters(lib_root=Path("/"))
    n0 = emb.calls
    a = S.run_search(con, emb, "zorblax h1x1", 3, flt, "hybrid")
    b = S.run_search(con, emb, "zorblax h1x1", 3, flt, "semantic")
    S.run_search(con, emb, "zorblax h1x1", 3, flt, "rerank", reranker=FakeReranker())
    assert emb.calls == n0 + 1 and a and b             # one encode for three searches
    S.clear_query_cache(emb)
    S.run_search(con, emb, "zorblax h1x1", 3, flt, "semantic")
    assert emb.calls == n0 + 2
    monkeypatch.setattr(S, "QCACHE_MAX", 2)
    for q in ("q1", "q2", "q3"):
        S.query_vector(emb, q)
    assert list(emb._qcache) == ["q2", "q3"]            # least recently used goes first

    class Slotted:                                      # takes no attributes: no cache, still works
        __slots__ = ()
        def encode(self, texts, batch=8):
            return np.ones((len(texts), S.DIM), dtype=np.float32)
    assert S.query_vector(Slotted(), "x").shape == (S.DIM,)


def test_eval_reports_stages(tmp_path, capsys, monkeypatch):
    con, emb = hybrid_index(tmp_path)
    con.close()
    qf = tmp_path / "q.jsonl"
    qf.write_text(json.dumps({"id": "q1", "question": "zorblax Mk 1:19", "question_lang": "en",
                              "kind": "verse", "expected": [{"book_id": "h3", "pdf_page": 1,
                                                             "relevance": 2}]}) + "\n")
    monkeypatch.setattr(S, "LazyEmbedder", lambda *a, **k: FakeEmb())
    out = tmp_path / "e.json"
    assert S.main(["eval", "--db", str(tmp_path / "i.sqlite"), "--questions", str(qf), "--repeat", "2",
                   "--modes", "rg", "semantic", "hybrid", "--out", str(out), "--ranks"]) == 0
    txt = capsys.readouterr().out
    assert "per stage" in txt and "| hybrid |" in txt and "rg_wait" in txt
    res = json.loads(out.read_text())
    assert set(res["summary"]["hybrid"]["stages"]) >= {"encode", "knn", "rg", "total"}
    assert len(res["questions"][0]["hybrid"]["s"]) == 2 and res["questions"][0]["hybrid"]["ranked"]


def test_df_sample_independent_of_row_ids(monkeypatch):
    """P6.1b: the df sample is chosen by text hash, so rows re-inserted with new ids (an
    incremental reindex) keep the same sample (P6.0i: the id-spaced sample moved with max id)."""
    import sqlite3
    monkeypatch.setattr(S, "DF_SAMPLE", 20)
    texts = [f"chunk number {i} " + ("common " if i % 3 else "rare ") * 5 for i in range(200)]

    def db(ids):
        con = sqlite3.connect(":memory:")
        con.execute("create table chunks(id integer primary key, text text, hash text)")
        con.executemany("insert into chunks values (?, ?, ?)",
                        [(i, t, S.text_hash(t)) for i, t in zip(ids, texts)])
        return con

    S._SAMPLES.clear()
    a = S.chunk_sample(db(range(1, 201)))
    S._SAMPLES.clear()
    b = S.chunk_sample(db([i * 7 + 10_000 if i % 2 else i for i in range(1, 201)]))
    assert a["texts"] == b["texts"]
    assert 5 <= len(a["texts"]) <= 60                       # about DF_SAMPLE of 200
    assert S.hash_cut(10) == "g"                             # small index: every chunk
    S._SAMPLES.clear()


# ---------------------------------------------------------------- P6.3 FTS5 lexical leg

def test_fts_fold_greek_hebrew_vietnamese():
    assert S.fts_fold("ἐξουσίας") == "εξουσιασ"           # breathing, accent, final sigma
    assert S.fts_fold("Ἰησοῦς") == "ιησουσ"
    assert S.fts_fold("בְּרֵאשִׁית") == "בראשית"           # Hebrew points
    assert S.fts_fold("Đức Giê-su") == "duc gie-su"
    assert S.fts_fold("Gesù è") == "gesu e"


def fts_index(tmp_path):
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", ["<!-- p. 5 | pdf 7 -->", "Jesus calls the fishers of men by the sea, Mk 1:16.",
                             "", para(320, "filler")])
    b = book(tmp_path, "b", ["<!-- p. 8 | pdf 9 -->", "Gesù chiama i pescatori, Mc 1,16-20, ἐξουσία.",
                             "", para(320, "riempi")], book_id="bb", lang="it", author=["Rossi, M."])
    S.index_files(con, [a, b], emb, log=lambda *_: None)
    con.commit()
    return con, emb, a, b


def test_fts_build_lookup_filters_and_refs(tmp_path):
    con, emb, a, b = fts_index(tmp_path)
    db = tmp_path / "i.sqlite"
    meta = S.build_fts(db, log=lambda *_: None)
    assert Path(meta["out"]) == S.fts_path(db) and meta["chunks"] == con.execute("select count(*) from chunks").fetchone()[0]
    with pytest.raises(SystemExit):
        S.build_fts(db, db)                                      # never into the semantic index
    flt = S.Filters()
    # Greek folded both sides: unaccented query finds the accented text
    got = S.run_search(con, None, "εξουσια", 5, flt, "bm25")
    assert [S.chunk_hits(con, c)[0] for c, _ in got] == ["bb"]
    # Italian accent folded: "Gesu" finds "Gesù"
    assert [S.chunk_hits(con, c)[0] for c, _ in S.run_search(con, None, "Gesu pescatori", 5, flt, "bm25")] == ["bb"]
    # the language filter narrows the files
    assert S.run_search(con, None, "pescatori", 5, S.Filters(lang="en"), "bm25") == []
    # a Bible reference without a verse index goes through rg: both languages
    got = S.run_search(con, None, "Mark 1:16", 5, flt, "bm25")
    assert {S.chunk_hits(con, c)[0] for c, _ in got} == {"ba", "bb"}
    # hybrid with fts5: the right book first, and fts5 is the default (P6.3c)
    assert S.LEX_DEFAULT == "fts5"
    hyb = S.run_search(con, emb, "fishers of men", 5, flt, "hybrid", lex="fts5", parallel=False)
    assert S.chunk_hits(con, hyb[0][0])[0] == "ba"
    tm: dict = {}
    S.run_search(con, emb, "fishers of men", 5, flt, "hybrid", timing=tm, parallel=True)
    assert "bm25" in tm and "rg" not in tm
    tm = {}
    S.run_search(con, emb, "fishers of men", 5, flt, "hybrid", lex="rg", timing=tm, parallel=True)
    assert "rg" in tm and "bm25" not in tm
    with pytest.raises(ValueError):
        S.run_search(con, emb, "x", 5, flt, "hybrid", lex="bm42")


def test_fts_match_skips_refs_and_common():
    T = S.Term
    plan = [T("Mk 1:16", "x", "ref"), T("fishers of men", "x", "phrase"), T("Ἰησοῦς", "x", "greek"),
            T("disciple", "x", "word"), T("which", "x", "common")]
    q, strong = S.fts_match(plan)
    assert q == '"fishers of men" OR "ιησουσ" OR "disciple"' and strong
    assert S.fts_match([T("Mk 1:16", "x", "ref")]) == ("", False)
    assert S.fts_match([T("disciple", "x", "word")])[1] is False


def test_fts_missing_or_stale_is_refused(tmp_path):
    con, emb, a, b = fts_index(tmp_path)
    db = str(tmp_path / "i.sqlite")
    with pytest.raises(S.FtsMissing):
        S.fts_connect(db)
    S.build_fts(db, log=lambda *_: None)
    S.fts_connect(db).close()
    c = book(tmp_path, "c", ["<!-- p. 1 | pdf 1 -->", para(320, "nuovo")], book_id="bc")
    S.index_files(con, [c], emb, log=lambda *_: None)
    con.commit()
    with pytest.raises(S.FtsMissing, match="stale"):
        S.fts_connect(db)


@pytest.mark.parametrize("state", ["missing", "stale"])
@pytest.mark.parametrize("parallel", [False, True])
def test_fts_missing_or_stale_falls_back_to_rg(tmp_path, capsys, monkeypatch, state, parallel):
    """P6.3c: the default fts5 side never fails; without a fresh table it warns and runs rg."""
    monkeypatch.setattr(S, "_FTS_WARNED", set())
    con, emb, a, b = fts_index(tmp_path)
    flt = S.Filters()
    want = S.run_search(con, emb, "fishers of men", 5, flt, "hybrid", lex="rg", parallel=parallel)
    if state == "stale":
        S.build_fts(tmp_path / "i.sqlite", log=lambda *_: None)
        con.execute("delete from chunks where id = (select max(id) from chunks)")
        con.commit()
        want = S.run_search(con, emb, "fishers of men", 5, flt, "hybrid", lex="rg", parallel=parallel)
    tm: dict = {}
    got = S.run_search(con, emb, "fishers of men", 5, flt, "hybrid", timing=tm, parallel=parallel)
    assert got == want and "rg" in tm and "bm25" not in tm
    err = capsys.readouterr().err
    assert "falling back to rg" in err and (state in err or "no FTS table" in err)
    # warned once, not on every query
    S.run_search(con, emb, "fishers of men", 5, flt, "hybrid", parallel=parallel)
    assert "falling back" not in capsys.readouterr().err
    # rerank and bm25 modes fall back too; bm25 answers like rg mode
    assert S.run_search(con, None, "pescatori", 5, flt, "bm25") == S.run_search(con, None, "pescatori", 5, flt, "rg")


# ---------------------------------------------------------------- P6.3b router


def test_route_classes():
    T = S.Term
    assert S.route([T("Mk 1:16", "x", "ref"), T("disciple", "x", "word")], False) == "ref"
    assert S.route([T("Mk 1:16", "x", "ref"), T("λόγος", "x", "greek")], False) == "greek"
    assert S.route([T("fishers of men", "x", "phrase")], False) == "phrase"
    assert S.route([T("disciple", "x", "word"), T("which", "x", "common")], False) == "words"
    assert S.route([T("which", "x", "common")], False) == "none"
    assert S.route([T("Mk 1:16", "x", "ref")], True) == "foreign"
    assert S.ROUTER["words"] == {"weak": 0.0, "named": 0.5}


def test_fuse_routed_matches_fuse_without_knobs():
    lex = [(1, 3.0), (2, 2.0), (3, 1.0)]
    sem = [(3, 0.9), (4, 0.8), (1, 0.7)]
    named = [(4, 0.5), (5, 0.4)]
    for st in ("strong", "weak"):
        assert [c for c, _ in S.fuse_routed(lex, sem, 3, st, False, None, {}, [])] == \
            [c for c, _ in S.fuse(lex, sem, 3, st)]
        assert [c for c, _ in S.fuse_routed(lex, sem, 3, st, False, named, {}, [])] == \
            [c for c, _ in S.fuse(lex, sem, 3, st, named=named)]
    # words-only query with weak = 0: the semantic list alone
    assert S.fuse_routed(lex, sem, 3, "weak", False, None, {"weak": 0.0}, [])[:3] == sem
    # the router's `named` multiplies NAMED_WEIGHT: 0 leaves the list out, 0.5 halves it
    assert S.fuse_routed(lex, sem, 3, "weak", False, named, {"weak": 0.0, "named": 0.0}, [])[:3] == sem
    assert S.fuse_routed([], sem, 3, "none", False, named, {"named": 0.5}, []) == \
        S.rrf([sem, named], 4, weights=[1.0, 0.5 * S.NAMED_WEIGHT])[:3]
    # strong lexical lists keep their weight whatever `weak` says
    assert S.fuse_routed(lex, sem, 3, "strong", False, None, {"weak": 0.0}, []) == S.fuse(lex, sem, 3, "strong")
    # an outer verse-index list lifts a chunk the others rank low
    got = S.fuse_routed([], sem, 3, "none", True, None, {}, [([(1, 1.0), (9, 0.5)], 0.5)])
    assert got[0][0] == 1 and 9 in [c for c, _ in S.fuse_routed([], sem, 4, "none", True, None, {},
                                                                     [([(9, 1.0)], 2.0)])]


def test_router_hybrid_words_query_skips_lexical_side(tmp_path, side_files_closed):
    """A words-only query runs no lexical side under the router: semantic order, no rg stage."""
    con, emb = hybrid_index(tmp_path)
    flt = S.Filters(lib_root=Path("/"))
    tm: dict = {}
    got = S.run_search(con, emb, "the call of zorblax", 4, flt, "hybrid", timing=tm, router=True)
    assert got and "rg" not in tm and "bm25" not in tm
    assert [c for c, _ in got] == [c for c, _ in S.run_search(con, emb, "the call of zorblax", 4, flt, "semantic")]
    # a reference query keeps its lexical side; no verse index here, so the router adds nothing
    a = S.run_search(con, emb, "zorblax Mk 1:18", 4, flt, "hybrid", router=True, lex="rg")
    b = S.run_search(con, emb, "zorblax Mk 1:18", 4, flt, "hybrid", router=False, lex="rg")
    assert a == b
    con.close()


def test_eval_mode_options():
    assert S.eval_mode("hybrid") == ("hybrid", {"router": None})
    assert S.eval_mode("hybrid:norouter") == ("hybrid", {"router": False})
    assert S.eval_mode("rerank:d50:router", False) == ("rerank", {"router": True, "rerank_depth": 50})
    assert S.eval_mode("hybrid:exactknn") == ("hybrid", {"router": None, "knn": "exact"})
    with pytest.raises(SystemExit):
        S.eval_mode("rerank:x")


# ---------------------------------------------------------------- P6.4c fast KNN


@pytest.fixture
def side_files_closed():
    """Close cached side-file connections after the test (Windows locks open files)."""
    yield
    S.close_side_files()


def test_vecq_knn_matches_exact_and_falls_back(tmp_path, monkeypatch, capsys, side_files_closed):
    """An index from before P8.31 (float32 `vec`): the vec0 KNN without a current `.vecq`."""
    con, emb = hybrid_index(tmp_path, f32=True)
    con.commit()
    flt = S.Filters(lib_root=Path("/"))
    db = tmp_path / "i.sqlite"
    monkeypatch.setattr(S, "KNN_DEFAULT", "exact")
    exact = {q: S.semantic(con, emb, q, 4, flt) for q in ("zorblax", "h2x4 h2x5", "h0x1")}
    one = [p for (p,) in con.execute("select path from files order by path limit 2")]
    exact_f = S.semantic(con, emb, "zorblax", 4, flt, paths=one)
    monkeypatch.setattr(S, "KNN_DEFAULT", "bin")
    monkeypatch.setattr(S, "_VECQ", {})
    monkeypatch.setattr(S, "_VECQ_WARNED", set())
    # no side file yet: exact, with one warning
    assert S.semantic(con, emb, "zorblax", 4, flt) == exact["zorblax"]
    assert "exact KNN" in capsys.readouterr().err
    meta = S.build_vecq(db, log=lambda *_: None)
    assert meta["vectors"] == con.execute("select count(*) from chunks").fetchone()[0]
    with pytest.raises(SystemExit):
        S.build_vecq(db, db)
    # every chunk fits in the candidate pool: same order as exact, fp16 scores
    for q, want in exact.items():
        got = S.semantic(con, emb, q, 4, flt)
        pos = [c for c, x in want if x > 0]                 # ties at 0 may come in any order
        assert [c for c, _ in got][:len(pos)] == pos and {c for c, _ in got} >= set(pos)
        assert all(abs(a[1] - b[1]) < 1e-2 for a, b in zip(got, want))
    assert [c for c, x in S.semantic(con, emb, "zorblax", 4, flt, paths=one) if x > 0] == \
        [c for c, x in exact_f if x > 0]
    assert S.semantic(con, emb, "zorblax", 4, flt, paths=[]) == []
    # a pool smaller than the index: the Hamming step runs (the top hit survives)
    monkeypatch.setattr(S, "KNN_CAND", 3)
    monkeypatch.setattr(S, "KNN_DEFAULT", "exact")
    top = S.semantic(con, emb, "h3x1 h3x2 h3x3", 1, flt)[0][0]
    monkeypatch.setattr(S, "KNN_DEFAULT", "bin")
    got = S.semantic(con, emb, "h3x1 h3x2 h3x3", 2, flt)
    assert len(got) == 2 and got[0][0] == top
    # P8.31: a re-index writes both stores and keeps the copies current
    c = book(tmp_path, "z", ["<!-- p. 1 | pdf 1 -->", para(320, "nuovo")], book_id="bz")
    S.index_files(con, [c], emb, log=lambda *_: None)
    con.commit()
    capsys.readouterr()
    monkeypatch.setattr(S, "KNN_DEFAULT", "exact")
    want = S.semantic(con, emb, "nuovo1 nuovo2", 3, flt)
    monkeypatch.setattr(S, "KNN_DEFAULT", "bin")
    assert [c for c, _ in S.semantic(con, emb, "nuovo1 nuovo2", 3, flt)][:1] == [c for c, _ in want][:1]
    assert "stale" not in capsys.readouterr().err
    assert con.execute("select count(*) from vec").fetchone()[0] == len(vq_ids(db))
    # a chunk change no writer recorded makes the copies stale: exact again, one warning
    con.execute("delete from chunks where id = (select max(id) from chunks)")
    con.commit()
    monkeypatch.setattr(S, "KNN_DEFAULT", "exact")
    want = S.semantic(con, emb, "h1x1", 3, flt)
    monkeypatch.setattr(S, "KNN_DEFAULT", "bin")
    assert S.semantic(con, emb, "h1x1", 3, flt) == want
    assert "stale" in capsys.readouterr().err
    con.close()


def test_index_without_f32_table(tmp_path, monkeypatch, capsys, side_files_closed):
    """P8.31 (decision 0144): no float32 `vec` table. Writers keep the `.vecq` fp16 + bit copies
    current; the fallback is the exact fp16 KNN, or NoVectors when the file is gone; strip-vec
    copies a legacy index without `vec` and the stripped copy ranks the same."""
    flt = S.Filters(lib_root=Path("/"))
    qs = ("zorblax", "h2x4 h2x5", "h0x1", "h3x1 h3x2 h3x3")
    legacy, emb = hybrid_index(tmp_path, f32=True, db_name="legacy.sqlite")
    ldb = tmp_path / "legacy.sqlite"
    monkeypatch.setattr(S, "_VECQ", {})
    monkeypatch.setattr(S, "_VECQ_WARNED", set())
    monkeypatch.setattr(S, "KNN_DEFAULT", "exact")
    exact = {q: S.semantic(legacy, emb, q, 4, flt) for q in qs}             # vec0, float32
    S.build_vecq(ldb, log=lambda *_: None)
    # strip-vec refuses a stale .vecq, then copies without vec (side files not copied)
    legacy.execute("update chunks set id = id + 100 where id = (select max(id) from chunks)")
    legacy.commit()
    with pytest.raises(SystemExit, match="stale"):
        S.strip_vec(ldb, tmp_path / "x.sqlite")
    legacy.execute("update chunks set id = id - 100 where id = (select max(id) from chunks)")
    legacy.commit()
    legacy.close()
    db = tmp_path / "s" / "semsearch.sqlite"
    db.parent.mkdir()
    st = S.strip_vec(ldb, db)
    assert st["chunks"] == len(vq_ids(ldb)) and st["dst_mb"] <= st["src_mb"]
    with pytest.raises(SystemExit, match="exists"):
        S.strip_vec(ldb, db)
    con = S.connect(db)
    assert not S.has_f32(con) and not [n for (n,) in con.execute(
        "select name from sqlite_master where name like 'vec%'")]
    # no .vecq next to the stripped copy: a clear error, never a silent empty result
    with pytest.raises(S.NoVectors):
        S.semantic(con, emb, "zorblax", 4, flt)
    with pytest.raises(S.NoVectors):
        S.build_vecq(db, log=lambda *_: None)
    import shutil
    shutil.copy(S.vecq_path(ldb), S.vecq_path(db))
    # the binary copies and the exact fp16 KNN rank as the float32 vec0 KNN did
    for knn in ("bin", "exact"):
        monkeypatch.setattr(S, "KNN_DEFAULT", knn)
        for q, want in exact.items():
            got = S.semantic(con, emb, q, 4, flt)
            pos = [c for c, x in want if x > 0]
            assert [c for c, _ in got][:len(pos)] == pos
            assert all(abs(a[1] - b[1]) < 1e-2 for a, b in zip(got, want))
    one = [p for (p,) in con.execute("select path from files order by path limit 2")]
    assert {c for c, _ in S.semantic(con, emb, "zorblax", 4, flt, paths=one)} <= \
        {i for (i,) in con.execute(f"select id from chunks where path in (?, ?)", one)}
    # build_vecq without vec: the same rows, read from the file itself
    before = vq_ids(db)
    S.build_vecq(db, log=lambda *_: None)
    assert vq_ids(db) == before
    # a new book: its vectors go to the .vecq in the index's transaction, stamped current
    monkeypatch.setattr(S, "KNN_DEFAULT", "bin")
    capsys.readouterr()
    c = book(tmp_path, "z", ["<!-- p. 1 | pdf 1 -->", para(320, "nuovo")], book_id="bz")
    S.index_files(con, [c], emb, log=lambda *_: None)
    assert not S.has_f32(con) and len(vq_ids(db)) == len(before) + 1
    assert S.semantic(con, emb, "nuovo1 nuovo2", 1, flt)[0][0] == max(vq_ids(db))
    # same text elsewhere: the vector is reused from the fp16 copy, not embedded
    emb.calls = 0
    c2 = book(tmp_path, "z2", ["<!-- p. 1 | pdf 1 -->", para(320, "nuovo")], book_id="bz2", title="T z")
    st = S.index_files(con, [c2], emb, log=lambda *_: None)
    assert emb.calls == 0 and st["reused"] == 1
    hs = [h for (h,) in con.execute("select hash from chunks order by id")]
    got = S.vectors_by_hash(db, hs + ["nope"])
    assert sorted(got) == list(range(len(hs)))
    drop = S.drop_paths(con, [S.rel(c), S.rel(c2)])
    assert drop["dropped_chunks"] == 2 and vq_ids(db) == before
    assert "stale" not in capsys.readouterr().err
    # stale without vec: the exact fp16 KNN over the ids the index still holds, one warning
    assert not S._attached(con)                           # drop_paths detached the .vecq file
    con.execute("delete from chunks where id = ?", (before[-1],))
    con.commit()
    monkeypatch.setattr(S, "_VECQ", {})
    got = S.semantic(con, emb, "h4x1", 10, flt)
    assert "stale" in capsys.readouterr().err
    assert {i for i, _ in got} <= set(before[:-1]) and len(got) == len(before) - 1
    con.close()


# ---------------------------------------------------------------- P6.3d book head in BM25 and rerank

def test_heading_trails_close_lower_levels():
    lines = ["# Book", "x", "## Intro", "y", "### Note", "## Mark 1:16-20 The call", "z"]
    got = S.heading_trails(lines, levels=2)
    assert got == [(1, "Book"), (3, "Book — Intro"), (5, "Intro — Note"),
                   (6, "Book — Mark 1:16-20 The call")]


def test_fts_head_column_finds_title_and_heading(tmp_path):
    con, emb, a, b = fts_index(tmp_path)
    c = book(tmp_path, "c", ["<!-- p. 3 | pdf 4 -->", "## The Lakeside Vocation", "",
                             para(320, "corpo")], book_id="bc", title="Zebedee Studies")
    S.index_files(con, [c], emb, log=lambda *_: None)
    con.commit()
    db = tmp_path / "i.sqlite"
    S.build_fts(db, log=lambda *_: None, head=False)
    flt = S.Filters()
    assert S.run_search(con, None, "Zebedee", 5, flt, "bm25") == []      # body-only table
    S.fts_connect(str(db)).close()                                     # still accepted
    assert S.FTS_HEAD_DEFAULT
    meta = S.build_fts(db, log=lambda *_: None)
    assert meta["version"] == S.FTS_HEAD_VERSION
    S.fts_connect(str(db)).close()                                     # accepted, not stale
    got = S.run_search(con, None, "Zebedee", 5, flt, "bm25")
    assert {S.chunk_hits(con, x)[0] for x, _ in got} == {"bc"}
    ids = [x for (x,) in con.execute("select id from chunks where book_id = 'bc' order by id")]
    heads = S.heads_for(con, ids)
    assert heads[ids[0]] == "Doe, J., Zebedee Studies (1990)\nThe Lakeside Vocation"
    assert all(h.startswith("Doe, J., Zebedee Studies (1990)") for h in heads.values())
    # body hits are unchanged: the Greek word is still found
    assert [S.chunk_hits(con, x)[0] for x, _ in S.run_search(con, None, "εξουσια", 5, flt, "bm25")] == ["bb"]


def test_rerank_reads_the_head_only_when_asked(tmp_path):
    con, emb, a, b = fts_index(tmp_path)
    db = tmp_path / "i.sqlite"
    S.build_fts(db, log=lambda *_: None, head=True)
    ids = [x for (x,) in con.execute("select id from chunks order by id")]
    seen = []

    class Spy(FakeReranker):
        def score(self, query, texts):
            seen.append(texts)
            return super().score(query, texts)
    ranked = [(x, 1.0) for x in ids]
    S.rerank(con, Spy(), "rossi", ranked, depth=len(ids))
    assert not any("Rossi, M." in t for t in seen[-1])
    S.rerank(con, Spy(), "rossi", ranked, depth=len(ids), use_head=True)
    assert any(t.startswith("Rossi, M., T b (1990)") for t in seen[-1])
    assert S.heads_for(con, []) == {}


def test_eval_mode_head_options():
    assert S.eval_mode("rerank:rhead") == ("rerank", {"router": None, "rerank_head": True})
    base, o = S.eval_mode("hybrid:hw2:wlex0.5")
    assert base == "hybrid" and o["globals"]["HEAD_WEIGHT"] == 2.0
    assert o["globals"]["ROUTER"]["words"]["weak"] == 0.5 and S.ROUTER["words"]["weak"] == 0.0


def test_reference_side_from_the_verse_index(tmp_path, monkeypatch, side_files_closed):
    """P8.5x: REF_LEX "index" finds the chunks citing a reference from the verse index and their
    words from FTS5, as rg did; without a verse index it falls back to rg."""
    import verse_index as VI
    con, emb, a, b = fts_index(tmp_path)
    db = tmp_path / "i.sqlite"
    S.build_fts(db, log=lambda *_: None)
    flt = S.Filters()
    monkeypatch.setattr(S, "REF_LEX", "index")
    # no verse index yet: rg for the reference, same answer as before
    rg = S.run_search(con, None, "Mark 1:16", 5, flt, "bm25")
    assert {S.chunk_hits(con, c)[0] for c, _ in rg} == {"ba", "bb"}
    S.close_side_files()
    assert VI.main(["build", "--src", str(db), "--workers", "1"]) == 0
    tm: dict = {}
    got = S.run_search(con, None, "Mark 1:16", 5, flt, "bm25", timing=tm)
    assert {S.chunk_hits(con, c)[0] for c, _ in got} == {"ba", "bb"}
    assert "refidx" in tm and "rg" not in tm
    # the words rank the chunk that holds them first; the filters still apply
    got = S.run_search(con, None, "pescatori Mark 1:16", 5, flt, "bm25")
    assert S.chunk_hits(con, got[0][0])[0] == "bb"
    got = S.run_search(con, None, "Mark 1:16", 5, S.Filters(lang="en"), "bm25")
    assert {S.chunk_hits(con, c)[0] for c, _ in got} == {"ba"}
    # the default also takes implicit references; rg stays available
    monkeypatch.setattr(S, "REF_LEX", "index+implicit")
    got = S.run_search(con, None, "Mark 1:16", 5, flt, "bm25")
    assert {S.chunk_hits(con, c)[0] for c, _ in got} == {"ba", "bb"}
    monkeypatch.setattr(S, "REF_LEX", "rg")
    tm = {}
    S.run_search(con, None, "Mark 1:16", 5, flt, "bm25", timing=tm)
    assert "rg" in tm and "refidx" not in tm
    con.close()


def test_query_terms_carry_the_span_of_a_reference_without_its_book():
    """P8.5x: "Mark ... at 16:8" parses 16:8 with the book from the context; the term carries
    that span (the label "16:8" alone has no book, and the verse legs used to drop it)."""
    import verse_index as VI
    t = [x for x in S.query_terms("Did Mark intend his Gospel to end at 16:8?") if x.kind == "ref"]
    assert t and VI.query_span(t[-1].label) is None
    assert t[-1].span == (VI.key("Mark", 16, 8), VI.key("Mark", 16, 8))


def test_eval_mode_reference_side_options():
    assert S.REF_LEX == "index+implicit"                         # the default since P8.5x
    assert S.eval_mode("hybrid:refidx")[1]["globals"] == {"REF_LEX": "index"}
    assert S.eval_mode("rerank:refimpl")[1]["globals"] == {"REF_LEX": "index+implicit"}
    assert S.eval_mode("hybrid:refrg")[1]["globals"] == {"REF_LEX": "rg"}


# ---------------------------------------------------------------- no text lost on the way

def test_check_chunks_stops_on_lost_repeated_or_moved_text(tmp_path, monkeypatch):
    """A chunker that drops, repeats or moves a paragraph stops the run (LostText)."""
    lines = book(tmp_path, "a", BODY).read_text(encoding="utf-8").split("\n")
    _, body = S.read_front(lines)
    real = S.paragraphs
    S.chunk_lines(lines)
    for wrong in (lambda ps: ps[:2] + ps[3:], lambda ps: ps[:3] + ps[2:], lambda ps: ps[:-2] + ps[-2:][::-1]):
        monkeypatch.setattr(S, "paragraphs", lambda *a, f=wrong, **k: f(real(*a, **k)))
        with pytest.raises(S.LostText):
            S.chunk_lines(lines)


def test_embed_windows_keep_every_word_within_the_cap():
    count = lambda t: len(t) // 4 + 2                                   # noqa: E731
    head = "Doe, J. (1990): A Title"
    short = head + "\nA short chunk."
    assert S.embed_windows(short, count, 100) == [short]
    dense = " ".join(["ab"] * 200 + ["x" * 37] * 60 + ["cd"] * 100)      # uneven words
    for body in (dense, dense.replace(" ", "\n"), dense.replace(" ", "\n\n", 40)):
        got = S.embed_windows(head + "\n" + body, count, 100)
        assert len(got) > 1 and all(count(w) <= 100 for w in got)
        assert all(w.startswith(head + "\n") for w in got)
        assert [x for w in got for x in w[len(head) + 1:].split()] == body.split()


def test_the_end_of_a_long_chunk_reaches_its_vector():
    """The model reads MAX_LEN tokens: two long one-line paragraphs with the same start and
    another end had the same vector, so nothing after the cut could be found by meaning."""
    e = S.Embedder.__new__(S.Embedder)
    e.n_tokens = lambda ts: [len(t.split()) for t in ts]
    fake = FakeEmb()
    e._encode = lambda ts, batch=8: fake.encode([" ".join(t.split()[:S.MAX_LEN]) for t in ts])
    start = "Book line\n" + " ".join(f"same{i % 90}" for i in range(S.MAX_LEN + 50)) + " "
    a, b, c = e.encode([start + "the mustard seed " * 40, start + "a storm at night " * 40, "Book line\nshort"])
    assert not np.allclose(a, b) and np.allclose([np.linalg.norm(v) for v in (a, b, c)], 1)
    assert np.allclose(c, fake.encode(["Book line\nshort"])[0])


def test_rechunked_file_with_the_same_count_makes_the_side_files_stale(tmp_path):
    """The last file changes its text but not its number of chunks: SQLite used to give the
    freed largest ids out again, so the FTS file with the old text passed as current."""
    con, emb, a, b = fts_index(tmp_path)
    db = str(tmp_path / "i.sqlite")
    S.build_fts(db, log=lambda *_: None)
    n = con.execute("select count(*) from chunks").fetchone()[0]
    b = book(tmp_path, "b", ["<!-- p. 8 | pdf 9 -->", "La tempesta sul lago.", "", para(320, "altro")],
             book_id="bb", lang="it", input_hash="h2")
    S.index_files(con, [b], emb, log=lambda *_: None)
    assert con.execute("select count(*) from chunks").fetchone()[0] == n
    with pytest.raises(S.FtsMissing, match="stale"):
        S.fts_connect(db)


def test_reembed_over_makes_only_the_long_chunks_vectors_anew(tmp_path):
    con, emb = S.connect(tmp_path / "i.sqlite"), FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", ["<!-- p. 1 | pdf 1 -->", para(1500, "long"), "", para(300, "short")])
    b = book(tmp_path, "b", BODY, book_id="bb")
    S.index_files(con, [a, b], emb, log=lambda *_: None)
    n, emb.calls = con.execute("select count(*) from chunks").fetchone()[0], 0
    st = S.index_files(con, [a, b], emb, log=lambda *_: None, reembed_over=S.TMAX)
    assert emb.calls == 1 and st["skipped"] == 1
    assert con.execute("select count(*) from chunks").fetchone()[0] == n
    assert len(vq_ids(tmp_path / "i.sqlite")) == n


def test_verify_index_names_lost_missing_and_orphan_files(tmp_path, monkeypatch):
    lib = tmp_path / "library"
    lib.mkdir()
    con, emb = S.connect(tmp_path / "i.sqlite"), FakeEmb()
    S.check_model(con, emb)
    files = [book(lib, n, BODY, book_id="b" + n) for n in "abc"]
    S.index_files(con, files, emb, log=lambda *_: None, rel_of=lambda p: "library/" + p.name)
    ok = S.verify_index(con, lib)
    assert ok["files"] == 3 and not (ok["lost"] or ok["not_indexed"] or ok["no_file"] or ok["stale"])
    con.execute("delete from chunks where id = (select max(id) from chunks where book_id = 'bb')")
    files[2].unlink()
    book(lib, "d", BODY, book_id="bd")
    con.commit()
    bad = S.verify_index(con, lib)
    assert [x["path"] for x in bad["lost"]] == ["library/b.pdf.md"] and "words in the file" in bad["lost"][0]["why"]
    assert bad["not_indexed"] == ["library/d.pdf.md"] and bad["no_file"] == ["library/c.pdf.md"]
    assert S.main(["verify", "--db", str(tmp_path / "i.sqlite"), "--library", str(lib)]) == 1


def test_named_paths_ignores_biblical_names(tmp_path):
    """P6.13: a library author called "Paul" or "Jesus" must not make every question name a book."""
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", ["<!-- p. 1 | pdf 1 -->", para(320, "a")], author=["Paul, I.", "Quillfeather, J."],
             title="Mark. A Commentary")
    S.index_files(con, [a], emb, log=lambda *_: None)
    S._NAMES.clear()
    flt = S.Filters(lib_root=Path("/"))
    assert S.named_paths(con, "What does Paul say about the law?", flt) == []
    assert S.named_paths(con, "What does Quillfeather say about the law?", flt) == [S.rel(a)]


def test_vietnamese_is_recognised_with_and_without_tone_marks():
    assert S.vietnamese("Đức Giêsu dạy gì về sự tha thứ?")
    assert S.vietnamese("Duc Giesu day gi ve su tha thu trong Tin Mung?")
    assert not S.vietnamese("What does Jesus teach about forgiveness in Matthew?")
    assert not S.vietnamese("la parabola del seminatore in Marco")


def test_vi_order_moves_only_vietnamese_places(monkeypatch):
    con = sqlite3.connect(":memory:")
    con.executescript("create table files(path text, lang text); create table chunks(id int, path text);"
                      "insert into files values('v','vi'),('e','en');"
                      "insert into chunks values(1,'e'),(2,'v'),(3,'e'),(4,'v'),(5,'v')")
    ranked = [(1, .9), (2, .8), (3, .7), (4, .6), (5, .5)]
    monkeypatch.setattr(S, "vi_words", lambda *a: [(5, 2.0)])
    assert S.vi_order(con, "q", None, ranked, 4) == [(1, .9), (5, .8), (3, .7), (2, .6)]
    monkeypatch.setattr(S, "vi_words", lambda *a: [])
    assert S.vi_order(con, "q", None, ranked, 4) == ranked[:4]


def test_restore_marks_puts_back_what_the_books_write():
    con = sqlite3.connect(":memory:")
    con.executescript("create table files(path text, lang text); create table chunks(id int, path text, text text);"
                      "insert into files values('v','vi')")
    con.execute("insert into chunks values(1,'v', ?)", ("Đức Giêsu dạy về sự tha thứ cho người có tội. " * 3,))
    assert S.restore_marks(con, "Duc Giesu day gi ve su tha thu cho nguoi?") == "Đức Giêsu dạy gi về sự tha thứ cho người?"
    assert S.restore_marks(con, "What does Jesus teach about forgiveness?") == "What does Jesus teach about forgiveness?"
    assert S.restore_marks(con, "Đức Giêsu dạy su tha thứ") == "Đức Giêsu dạy su tha thứ"


def test_english_with_repeated_glue_words_is_not_vietnamese():
    for q in ("the son of the man", "the man in the boat", "to be or not to be"):
        assert not S.vietnamese(q), q
    assert S.vietnamese("Vi sao Phero choi Thay ba lan")


def test_restore_marks_ignores_a_rare_ocr_slip():
    con = sqlite3.connect(":memory:")
    con.executescript("create table files(path text, lang text); create table chunks(id int, path text, text text);"
                      "insert into files values('v','vi')")
    con.execute("insert into chunks values(1,'v', ?)",
                ("dụ ngôn người gieo giống có ý nghĩa gì. " * 200 + "du ngón nguoi. " * 1,))
    assert S.restore_marks(con, "du ngon nguoi gieo giong co y nghia gi") == "dụ ngôn người gieo giống có ý nghĩa gì"


def test_an_author_question_gives_the_named_list_full_weight():
    sem = [(i, 1.0) for i in range(1, 8)]
    named = [(50, 1.0)]
    half = [c for c, _ in S.fuse_routed([], sem, 8, "none", False, named, {}, [])]
    full = [c for c, _ in S.fuse_routed([], sem, 8, "none", False, named, {}, [], True)]
    assert full.index(50) < half.index(50)
    assert S.AUTHOR_WEIGHT == 1.0 and S.NAMED_WEIGHT == 0.5


def test_named_author_is_a_family_name_not_a_title(monkeypatch):
    monkeypatch.setattr(S, "book_names", lambda con, root=None: [("p", {"Marcus"}, "the parables")])
    flt = S.Filters()
    assert S.named_author(None, "Marcus commentary on the Gerasene demoniac", flt)
    assert not S.named_author(None, "What do commentators say on the parables?", flt)


def test_author_questions_name_their_author():
    path = Path(__file__).resolve().parents[1] / "feedback" / "rag-eval" / "questions.author.jsonl"
    if not path.exists():
        pytest.skip("the evaluation questions are not in the public app repo")
    qs = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert len(qs) == 24 and all(q["author"] in q["question"] for q in qs)
