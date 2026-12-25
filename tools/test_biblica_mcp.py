# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "pytest-anyio", "anyio>=4", "mcp>=1.9,<2", "numpy>=1.26", "sqlite-vec>=0.1.6"]
# ///
"""Tests for tools/biblica_mcp.py (P8.1). Fixtures are invented books; no model is loaded (a
hashing fake embedder). The last tests run against the real library and skip when it is absent.

Run: uv run --with pytest --with "mcp>=1.9,<2" --with numpy --with sqlite-vec \
         pytest tools/test_biblica_mcp.py
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import biblica_mcp as B  # noqa: E402
import semsearch as S  # noqa: E402

REAL_LIB = B.ROOT / "library"
REAL_INDEX = B.ROOT / "build" / "index" / "semsearch.sqlite"


class FakeEmb:
    tag, dtype, device = "fake@0", "fp32", "cpu"

    def __init__(self):
        self.calls = 0

    def encode(self, texts, batch=8):
        self.calls += 1
        out = np.zeros((len(texts), S.DIM), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in t.lower().split():
                out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % S.DIM] += 1
            out[i] /= np.linalg.norm(out[i]) or 1
        return out


def front(**kw) -> str:
    return "---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in kw.items()) + "---\n"


def filler(tag: str, n: int = 80) -> str:
    return " ".join(f"{tag}{i % 40}" for i in range(n)) + "."


BOOK_A = front(book_id="aaaaaaaaaaaa", author=["Rossi, Mario"], title="Il Vangelo di Marco",
               year="1999", lang="it", gospel=["Mark"], edition_id="e_aaaaaaaaaaaa",
               source="Commentari - Marco/Rossi, M., Il Vangelo di Marco (1999).pdf") + f"""
<!-- p. ix | pdf 1 -->
# Introduzione

{filler("intro")}

<!-- p. 11 | pdf 13 -->
## Mc 1,16-20: la chiamata dei primi discepoli

Gesù passa lungo il mare di Galilea e chiama Simone e Andrea (Mc 1,16). I pescatori di uomini
lasciano le reti. La parola ἁλιεῖς indica il mestiere.

{filler("chiamata")}

<!-- p. 12 | pdf 14 -->
Il seguito del racconto (Mc 1,21-28) mostra l'autorità di Gesù nella sinagoga di Cafarnao.

{filler("sinagoga")}

<!-- p. 13 | pdf 15 -->
Le parabole del regno (Mc 4,1-34) e il seminatore.

<!-- p. 14 | pdf 16 -->
Una pagina ancora.
"""

BOOK_B = front(book_id="bbbbbbbbbbbb", author=["Smith, John"], title="Matthew", year="2010",
               lang="en", gospel=["Matthew"], edition_id="e_bbbbbbbbbbbb",
               covers=["Matt.1.1-Matt.7.29"],
               source="01.Matteo-Commentari/Smith, J., Matthew (2010).pdf") + f"""
<!-- p.  | pdf 1 -->
MATTHEW

<!-- p. 5 | pdf 7 -->
The flight into Egypt (Matt 2:13-15) recalls the exodus. Compare the call of the fishermen
in Mark 1:16-20, which Matthew follows closely in Matt 4:18-22.

{filler("egypt")}
"""

DOCX = front(book_id="cccccccccccc", author=[], title="Appunti", year=None, lang="it",
             gospel=["Mark"], kind="docx", source="Commentari - Marco/Appunti.docx") + """
# Appunti

Una riga sul discepolato in Mc 1,17.
"""


@pytest.fixture
def lib(tmp_path, monkeypatch):
    root = tmp_path / "library"
    (root / "Commentari - Marco").mkdir(parents=True)
    (root / "01.Matteo-Commentari").mkdir()
    (root / "Commentari - Marco" / "Rossi, M., Il Vangelo di Marco (1999).pdf.md").write_text(BOOK_A)
    (root / "01.Matteo-Commentari" / "Smith, J., Matthew (2010).pdf.md").write_text(BOOK_B)
    (root / "Commentari - Marco" / "Appunti.docx.md").write_text(DOCX)
    (root / "INDEX.md").write_text("# index\n")
    monkeypatch.setenv("BIBLICA_LIBRARY", str(root))
    monkeypatch.setenv("BIBLICA_INDEX", str(tmp_path / "none.sqlite"))
    monkeypatch.setenv("BIBLICA_CATALOG", str(tmp_path / "none-catalog.sqlite"))
    monkeypatch.setenv("BIBLICA_VERSES", str(tmp_path / "none-verses.sqlite"))
    monkeypatch.setattr(B, "EMBEDDER_FACTORY", None)
    monkeypatch.setattr(B, "_emb", None)
    B.reset()
    yield root
    B.reset()


@pytest.fixture
def index(lib, tmp_path, monkeypatch):
    db = tmp_path / "idx.sqlite"
    con = S.connect(db)
    S.check_model(con, FakeEmb())
    S.index_files(con, [p for p in sorted(lib.rglob("*.md")) if p.name != "INDEX.md"], FakeEmb(),
                  log=lambda m: None)
    con.close()
    monkeypatch.setenv("BIBLICA_INDEX", str(db))
    made = []
    monkeypatch.setattr(B, "EMBEDDER_FACTORY", lambda: made.append(FakeEmb()) or made[-1])
    return made


@pytest.fixture
def verses(tmp_path, monkeypatch):
    db = tmp_path / "verses.sqlite"
    c = sqlite3.connect(db)
    c.executescript("""
      create table texts (text_id text primary key, short text, title text, lang text,
        versification text, licence text, attribution text, url text, retrieved text,
        sha256 text, book_id text, n_verses int);
      create table verses (text_id text, osis text, book text, chapter int, verse int, part text,
        ord int, text text, text_raw text, primary key (text_id, osis));""")
    c.execute("insert into texts values ('sblgnt','SBLGNT','Greek NT','grc',null,'CC-BY-4.0',"
              "'Holmes 2010',null,null,null,null,3)")
    c.execute("insert into texts values ('kjv','KJV','King James','en',null,'public-domain',"
              "'KJV',null,null,null,null,3)")
    for i, (v, g, e) in enumerate([(16, "Καὶ παράγων", "Now as he walked"),
                                    (17, "καὶ εἶπεν", "And Jesus said"),
                                    (18, "καὶ εὐθὺς", "And straightway")]):
        c.execute("insert into verses values ('sblgnt',?,?,?,?,null,?,?,?)",
                  (f"Mark.1.{v}", "Mark", 1, v, i, g, g))
        c.execute("insert into verses values ('kjv',?,?,?,?,null,?,?,?)",
                  (f"Mark.1.{v}", "Mark", 1, v, i, e, e))
    c.commit()
    c.close()
    monkeypatch.setenv("BIBLICA_VERSES", str(db))
    return db


# ---------------------------------------------------------------- books and references

def test_books_and_resolve(lib):
    bs = B.books()
    assert set(bs) == {"aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc"}
    a = bs["aaaaaaaaaaaa"]
    assert B.resolve("aaaaaaaaaaaa") is a
    assert B.resolve("e_aaaaaaaaaaaa") is a
    assert B.resolve(a.rel) is a
    assert B.resolve(str(a.path)) is a
    assert B.resolve(a.rel + ":12") is a            # rg-style FILE:LINE
    for bad in ("/etc/passwd", "../../etc/passwd", "library/../tools/libsearch.py", "nope"):
        with pytest.raises(ValueError):
            B.resolve(bad)


@pytest.mark.parametrize("ref,osis,a,z", [
    ("Mc 1,16-20", "Mark.1.16-Mark.1.20", (1, 16), (1, 20)),
    ("Mc 1:16", "Mark.1.16", (1, 16), (1, 16)),
    ("Mark.4.35-Mark.5.2", "Mark.4.35-Mark.5.2", (4, 35), (5, 2)),
    ("Mark.1.16-20", "Mark.1.16-Mark.1.20", (1, 16), (1, 20)),
    ("Mt 5", "Matt.5", (5, 0), (5, 999)),
    ("Mt 5,3-7,27", "Matt.5.3-Matt.7.27", (5, 3), (7, 27)),
])
def test_parse_range(ref, osis, a, z):
    b, a2, z2, o = B.parse_range(ref)
    assert (o, a2, z2) == (osis, a, z)


def test_parse_range_rejects_garbage():
    with pytest.raises(ValueError):
        B.parse_range("hello world")


def test_window_caps_snippet():
    t = "x" * 1000 + "TARGET" + "y" * 1000
    w = B.window(t, 1000, 1006)
    assert len(w) <= B.SNIPPET and "TARGET" in w


# ---------------------------------------------------------------- read

def test_read_printed_pdf_and_context_cap(lib):
    r = B.tool_read("aaaaaaaaaaaa", printed_page="12")
    assert [p["pdf_page"] for p in r["pages"]] == [14]
    assert "Cafarnao" in r["pages"][0]["markdown"]
    assert "chiamata dei primi" not in r["pages"][0]["markdown"]     # one page only
    assert r["cite"] == "Rossi, Mario, Il Vangelo di Marco (1999), p. 12"
    r = B.tool_read("aaaaaaaaaaaa", pdf_page=14, context_pages=9)
    assert [p["printed_page"] for p in r["pages"]] == ["11", "12", "13"]
    assert "capped" in r["note"]
    r = B.tool_read("aaaaaaaaaaaa", printed_page="IX")              # roman, any case
    assert r["pages"][0]["pdf_page"] == 1
    assert "error" in B.tool_read("aaaaaaaaaaaa", printed_page="999")
    assert "error" in B.tool_read("aaaaaaaaaaaa", pdf_page=99)
    assert "error" in B.tool_read("aaaaaaaaaaaa")


def test_read_docx_by_line(lib):
    assert "error" in B.tool_read("cccccccccccc", pdf_page=1)
    r = B.tool_read("cccccccccccc", line=12)
    assert "discepolato" in r["markdown"]


def test_read_never_returns_whole_book(lib, monkeypatch):
    monkeypatch.setattr(B, "PAGE_CHARS", 50)
    r = B.tool_read("aaaaaaaaaaaa", printed_page="11", context_pages=1)
    assert len(r["pages"]) <= 3
    assert all(len(p["markdown"]) <= 50 for p in r["pages"])
    assert any(p.get("truncated") for p in r["pages"])


# ---------------------------------------------------------------- cite

def test_cite_without_catalog(lib):
    r = B.tool_cite("aaaaaaaaaaaa", "11")
    assert r["short"] == "Rossi, Mario, Il Vangelo di Marco (1999), p. 11"
    assert "citation" not in r and "note" in r and r["style"] == "chicago"
    r = B.tool_cite("aaaaaaaaaaaa", pdf_page=15)                 # printed page looked up
    assert r["printed_page"] == "13"
    r = B.tool_cite("bbbbbbbbbbbb", pdf_page=1)                  # marker without printed page
    assert r["printed_page"] is None and "warning" in r
    assert "pdf p. 1" in r["short"]


def test_cite_with_catalog(lib, tmp_path, monkeypatch):
    db = tmp_path / "catalog.sqlite"
    c = sqlite3.connect(db)
    c.executescript("""
      create table works (work_id text primary key, kind text);
      create table series (series_id text primary key, name text);
      create table people (person_id text primary key, family text, given text, display text);
      create table edition_people (edition_id text, person_id text, role text, ord int);
      create table editions (edition_id text primary key, work_id text, title text, subtitle text,
        year int, original_year int, edition int, volume text, covers_range text, lang text,
        publisher text, place text, series_id text, series_number text, host text, isbn text);
      insert into works values ('w1', 'book');
      insert into people values ('p1', 'Rossi', 'Mario', 'Rossi, Mario');
      insert into edition_people values ('e_aaaaaaaaaaaa', 'p1', 'author', 0);
      insert into editions values ('e_aaaaaaaaaaaa', 'w1', 'Il Vangelo di Marco', '', 1999, null,
        null, '', '1,1-8,26', 'it', 'Paoline', 'Milano', null, '', '', '');""")
    c.commit()
    c.close()
    monkeypatch.setenv("BIBLICA_CATALOG", str(db))
    B.reset()
    r = B.tool_cite("aaaaaaaaaaaa", "11")                        # Chicago by default (P8.7)
    assert r["style"] == "chicago" and r["citation"]["style"] == "chicago"
    assert r["citation"]["full_note"] == "Mario Rossi, *Il Vangelo di Marco* (Milano: Paoline, 1999), 11."
    assert r["citation"]["short_note"] == "Rossi, *Il Vangelo di Marco*, 11."
    assert r["short"] == "Rossi, Il Vangelo di Marco, 11"
    r = B.tool_cite("aaaaaaaaaaaa", "11", style="biblicum", ref="Mc 4,3-9")
    assert r["citation"]["full_note"] == "M. ROSSI, *Il Vangelo di Marco* (Milano 1999) 11."
    assert r["citation"]["bibliography"] == "ROSSI, M., *Il Vangelo di Marco* (Milano 1999)."
    assert r["short"] == "ROSSI, Il Vangelo di Marco, 11" and r["ref"] == "Mk 4,3-9"
    assert B.tool_cite("aaaaaaaaaaaa", "11", ref="Mc 4,3-9")["ref"] == "Mark 4:3–9"
    assert "error" in B.tool_cite("aaaaaaaaaaaa", "11", style="apa")
    # search hits carry the Chicago short note; an unknown printed page says so
    assert B.short_cite(B.books()["aaaaaaaaaaaa"], None, 7) == \
        "Rossi, Il Vangelo di Marco, pdf p. 7 (printed page unknown)"
    # catalog covers_range 1,1-8,26: Mark 4 inside, Mark 10 outside
    assert B.covers_spans(B.books()["aaaaaaaaaaaa"], "Mark")[0][0].startswith("catalog covers_range")
    assert "aaaaaaaaaaaa" in {b["book_id"] for b in B.tool_passage_map("Mc 4,3", cited_in=False)["books"]}
    assert "aaaaaaaaaaaa" not in {b["book_id"] for b in B.tool_passage_map("Mc 10,1", cited_in=False)["books"]}


# ---------------------------------------------------------------- passage_map

def test_passage_map_covers_and_refs(lib):
    r = B.tool_passage_map("Mc 1,16-20")
    by = {b["book_id"]: b for b in r["books"]}
    a = by["aaaaaaaaaaaa"]
    assert a["ref_hits"] >= 1 and a["pages"][0]["printed_page"] == "11"
    assert a["covers_basis"].startswith("gospel field")
    assert "bbbbbbbbbbbb" not in by                     # a Matthew book: not scanned for Mark refs
    assert r["books"][0]["book_id"] == "aaaaaaaaaaaa"   # most references first
    r = B.tool_passage_map("Mt 2,13")
    by = {b["book_id"]: b for b in r["books"]}
    assert by["bbbbbbbbbbbb"]["covers_basis"] == "front matter covers"
    assert by["bbbbbbbbbbbb"]["ref_hits"] == 1
    assert by["bbbbbbbbbbbb"]["pages"][0]["printed_page"] == "5"
    r = B.tool_passage_map("Mt 20,1")                   # outside the declared covers
    assert "bbbbbbbbbbbb" not in {b["book_id"] for b in r["books"]}
    assert "error" in B.tool_passage_map("nonsense")


def test_passage_map_ignores_wide_refs(lib):
    # Mc 4,1-34 (33 verses) is too wide for Mc 4,3; Mk 1 or Mk 1-8 too wide for Mk 1,16-20
    sp = ((4, 1), (4, 34))
    assert B.too_wide(sp, (4, 3), (4, 3))
    assert not B.too_wide(((1, 16), (1, 20)), (1, 16), (1, 20))
    assert B.too_wide(((1, 0), (8, 26)), (1, 16), (1, 20))


# ---------------------------------------------------------------- bible_text

def test_bible_text_not_available(lib):
    r = B.tool_bible_text("Mc 1,16")
    assert r["status"] == "not_available"


def test_bible_text(lib, verses):
    r = B.tool_bible_text("Mc 1,16-17")
    assert [t["version"] for t in r["texts"]] == ["sblgnt", "kjv"]
    assert [v["osis"] for v in r["texts"][0]["verses"]] == ["Mark.1.16", "Mark.1.17"]
    assert r["texts"][0]["licence"] == "CC-BY-4.0"
    r = B.tool_bible_text("Mc 1:18", versions=["kjv"])
    assert r["texts"][0]["verses"][0]["text"] == "And straightway"
    assert "error" in B.tool_bible_text("Mc 1:18", versions=["xyz"])
    assert B.tool_bible_text("Mc 9:1")["status"] == "not_found"


# ---------------------------------------------------------------- search

def test_search_rg_without_index(lib):
    r = B.tool_search("Mc 1,16", mode="rg")
    assert r["n"] >= 1 and "no semantic index" in r["note"]
    assert {h["book_id"] for h in r["hits"]} == {"aaaaaaaaaaaa", "bbbbbbbbbbbb"}   # Mark 1:16-20 too
    h = next(h for h in r["hits"] if h["book_id"] == "aaaaaaaaaaaa")
    assert h["printed_page"] == "11" and h["pdf_page"] == 13
    assert h["author"] == "Rossi, Mario" and h["year"] == "1999" and h["title"]
    assert h["source"].endswith(".pdf") and len(h["snippet"]) <= B.SNIPPET
    assert "Mc 1,16" in h["snippet"]
    r = B.tool_search("ἁλιεις", mode="rg")              # Greek without accents
    assert r["n"] == 1 and r["hits"][0]["printed_page"] == "11"
    assert B.tool_search("hybrid needs index", mode="hybrid")["status"] == "not_available"
    assert "error" in B.tool_search("x", mode="fuzzy")
    assert "error" in B.tool_search("   ")


def test_search_index_modes_and_lazy_model(lib, index):
    assert index == []                                  # nothing loaded yet
    r = B.tool_search("Cafarnao", mode="rg")
    assert index == [] and r["n"] == 1
    assert r["hits"][0]["printed_page"] == "12" and r["hits"][0]["pdf_page"] == 14
    r = B.tool_search("Gesù chiama Simone e Andrea", mode="semantic", k=3)
    assert len(index) == 1 and 1 <= r["n"] <= 3
    assert all(len(h["snippet"]) <= B.SNIPPET for h in r["hits"])
    r = B.tool_search("Mc 1,16 pescatori", mode="hybrid", k=5)
    assert len(index) == 1                              # loaded once
    assert r["hits"][0]["book_id"] == "aaaaaaaaaaaa"
    # filters pass through to semsearch
    r = B.tool_search("Egypt exodus", mode="hybrid", lang="en")
    assert {h["book_id"] for h in r["hits"]} == {"bbbbbbbbbbbb"}
    r = B.tool_search("Egypt exodus", mode="semantic", year_from=2000, year_to=2020)
    assert {h["book_id"] for h in r["hits"]} == {"bbbbbbbbbbbb"}
    r = B.tool_search("discepoli", mode="hybrid", author="Rossi", gospel="Mark")
    assert {h["book_id"] for h in r["hits"]} <= {"aaaaaaaaaaaa"}
    assert B.tool_search("x", k=999)["k"] == B.MAX_K


def test_search_leaves_out_authors_and_books(lib, index):
    """P8.3q: not_author (family name, accents folded) and not_book (book id) leave books out,
    in the index search and in the rg fallback over the library files."""
    base = {h["book_id"] for h in B.tool_search("Egypt exodus discepoli", mode="hybrid", k=20)["hits"]}
    assert {"aaaaaaaaaaaa", "bbbbbbbbbbbb"} <= base
    for kw in ({"not_author": ["Smith"]}, {"not_author": "smith, nobody"}, {"not_book": ["bbbbbbbbbbbb"]}):
        got = {h["book_id"] for h in B.tool_search("Egypt exodus discepoli", mode="hybrid", k=20, **kw)["hits"]}
        assert "bbbbbbbbbbbb" not in got and "aaaaaaaaaaaa" in got, kw
    got = {h["book_id"] for h in B.tool_search("Egypt exodus discepoli", mode="semantic", k=20,
                                                not_author=["Rossi"], not_book="bbbbbbbbbbbb")["hits"]}
    assert not got & {"aaaaaaaaaaaa", "bbbbbbbbbbbb"}
    assert S.Filters(not_author=" , ").paths(S.connect(B.index_db())) is None   # empty list: no filter


def test_search_files_leaves_out_books(lib):
    hits = B.search_files("Egitto|Egypt|discepoli", {}, 20)
    assert {h["book_id"] for h in hits} >= {"bbbbbbbbbbbb"}
    hits = B.search_files("Egitto|Egypt|discepoli", {"not_author": ["Smith"]}, 20)
    assert "bbbbbbbbbbbb" not in {h["book_id"] for h in hits}
    hits = B.search_files("Egitto|Egypt|discepoli", {"not_book": "bbbbbbbbbbbb"}, 20)
    assert "bbbbbbbbbbbb" not in {h["book_id"] for h in hits}


def test_server_lists_tools_and_prompt(lib):
    import anyio
    srv = B.build_server()

    async def go():
        tools = {t.name for t in await srv.list_tools()}
        prompts = {p.name for p in await srv.list_prompts()}
        res = await srv.call_tool("read", {"book": "aaaaaaaaaaaa", "printed_page": "11"})
        return tools, prompts, res
    tools, prompts, res = anyio.run(go)
    assert tools == {"search", "passage_map", "read", "bible_text", "cite", "positions",
                     "word_study", "citations", "names"}
    assert "cite_or_not_found" in prompts
    assert "UBKT 2025" in B.INSTRUCTIONS
    assert "not found in the library" in B.INSTRUCTIONS
    assert "user's language" in B.INSTRUCTIONS
    assert srv.instructions == B.INSTRUCTIONS
    assert "chiamata" in json.dumps(res, ensure_ascii=False, default=str)


# ---------------------------------------------------------------- real library (smoke)

_real_skip = pytest.mark.skipif(not (REAL_LIB / "INDEX.md").exists(), reason="library/ not present")


def real(f):
    """Needs the real library: marked `data` (P8.5n: run by the Mac gate, not on GitHub)."""
    return pytest.mark.data(_real_skip(f))


@pytest.fixture
def real_lib(monkeypatch):
    for k in ("BIBLICA_LIBRARY", "BIBLICA_INDEX", "BIBLICA_CATALOG", "BIBLICA_VERSES"):
        monkeypatch.delenv(k, raising=False)
    B.reset()
    yield
    B.reset()


@real
def test_real_library_rg_read_cite(real_lib):
    assert len(B.books()) > 500
    r = B.tool_search("Mc 1,16", mode="rg", gospel="Mark", lang="it", k=3)
    assert r["n"] >= 1
    h = r["hits"][0]
    assert h["author"] and h["title"] and h["pdf_page"] and len(h["snippet"]) <= B.SNIPPET
    p = B.tool_read(h["book_id"], pdf_page=h["pdf_page"], context_pages=1)
    assert 1 <= len(p["pages"]) <= 3
    c = B.tool_cite(h["book_id"], h["printed_page"], h["pdf_page"])
    # casefold: a catalog may print the surname in capitals (BECK, 2026-12-12; feedback/cases/cite-surname-caps.md)
    assert c["short"].casefold().startswith(h["author"].split(";")[0].split(",")[0].casefold())
    assert c["citation"]["style"] == "chicago"


@real
def test_real_bible_text(real_lib):
    r = B.tool_bible_text("Mc 1:16")
    if r.get("status") == "not_available":
        pytest.skip("no build/open/verses.sqlite")
    assert any(t["version"] == "sblgnt" for t in r["texts"])


# ---------------------------------------------------------------- P6.5 verse index (opt-in)

@pytest.fixture
def refs(lib, index, monkeypatch):
    import verse_index as VI
    assert VI.main(["build", "--src", str(B.index_db()), "--workers", "1"]) == 0
    assert VI.refs_path(B.index_db()).exists()
    return VI


def test_passage_map_verse_index_matches_scan(refs, monkeypatch):
    monkeypatch.setenv("BIBLICA_REF_INDEX", "0")          # opt-out keeps the scan
    scan = B.tool_passage_map("Mc 1,16-20")
    assert scan["ref_source"] == "library scan"
    monkeypatch.delenv("BIBLICA_REF_INDEX")               # on by default since P6.3c
    r = B.tool_passage_map("Mc 1,16-20")
    assert r["ref_source"] == "verse index"
    assert {b["book_id"] for b in r["books"] if b["ref_hits"]} == {b["book_id"] for b in scan["books"] if b["ref_hits"]}
    by = {b["book_id"]: b for b in r["books"]}
    assert by["aaaaaaaaaaaa"]["ref_hits"] >= 1 and by["aaaaaaaaaaaa"]["pages"][0]["printed_page"] == "11"
    assert "bbbbbbbbbbbb" not in by
    r = B.tool_passage_map("Mt 2,13")
    by = {b["book_id"]: b for b in r["books"]}
    assert by["bbbbbbbbbbbb"]["ref_hits"] == 1 and by["bbbbbbbbbbbb"]["pages"][0]["printed_page"] == "5"


def test_router_verse_legs_from_the_verse_index(refs, monkeypatch, capsys):
    """P6.3b: the router's verse and passage legs read `<index>.refs.sqlite`; without it they
    are skipped with one stderr line."""
    import semsearch as S
    con = S.connect(B.index_db())
    plan = S.lexical_plan(con, "Mc 1,16-20 fishers", S.Filters())
    legs = S.verse_legs(con, plan, S.Filters(), 50, {"verse": 0.5, "passage": 0.25})
    assert legs and legs[0][1] == 0.5 and legs[0][0]
    cited = {con.execute("select book_id from chunks where id = ?", (c,)).fetchone()[0] for c, _ in legs[0][0]}
    assert "aaaaaaaaaaaa" in cited
    assert S.verse_legs(con, plan, S.Filters(), 50, {}) == []
    assert S.verse_legs(con, S.lexical_plan(con, "fishers", S.Filters()), S.Filters(), 50, {"verse": 1}) == []
    hits = S.run_search(con, B.embedder(), "Mc 1,16-20", 5, S.Filters(), "hybrid", router=True)
    assert hits
    S.close_side_files()                    # Windows: an open file cannot be deleted
    refs.refs_path(B.index_db()).unlink()
    try:
        assert S.verse_legs(con, plan, S.Filters(), 50, {"verse": 0.5}) == []
        assert "router verse legs off" in capsys.readouterr().err
    finally:
        S.close_side_files()
        con.close()


def test_passage_map_stale_verse_index_falls_back(refs, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("BIBLICA_REF_INDEX", raising=False)
    monkeypatch.setattr(B, "_WARNED", set())
    monkeypatch.setenv("BIBLICA_REF_INDEX_FILE", str(tmp_path / "missing.refs.sqlite"))
    r = B.tool_passage_map("Mc 1,16-20")
    assert r["ref_source"] == "library scan" and r["books"][0]["book_id"] == "aaaaaaaaaaaa"
    assert "scans the library" in capsys.readouterr().err


def test_passage_map_stale_verse_index_after_reindex(refs, monkeypatch, capsys):
    """P6.3c: an index changed after the verse-index build is stale: warn and scan."""
    import sqlite3
    monkeypatch.delenv("BIBLICA_REF_INDEX", raising=False)
    monkeypatch.setattr(B, "_WARNED", set())
    c = sqlite3.connect(B.index_db())
    c.execute("delete from chunks where id = (select max(id) from chunks)")
    c.commit()
    c.close()
    r = B.tool_passage_map("Mc 1,16-20")
    assert r["ref_source"] == "library scan" and r["books"][0]["book_id"] == "aaaaaaaaaaaa"
    assert "stale" in capsys.readouterr().err


def test_search_ref_filter(refs):
    r = B.tool_search("", ref="Mt 2,13", k=5)          # empty query: lookup alone
    assert r["n"] >= 1 and {h["book_id"] for h in r["hits"]} == {"bbbbbbbbbbbb"}
    assert r["ref"] == "Mt 2,13" and "ref filter" in r["note"]
    r = B.tool_search("pescatori di uomini", mode="hybrid", ref="Mt 2,13", k=5)
    assert {h["book_id"] for h in r["hits"]} == {"bbbbbbbbbbbb"}   # the Mark books do not cite it
    r = B.tool_search("pescatori di uomini", mode="hybrid", ref="Mc 1,16-20", k=5)
    assert r["hits"][0]["book_id"] == "aaaaaaaaaaaa"       # hybrid order kept inside the filter
    assert "error" in B.tool_search("x", ref="nonsense")
    assert "error" in B.tool_search("")                 # empty query without ref still refused


def test_search_ref_filter_without_verse_index_falls_back(lib, index, monkeypatch, capsys):
    """P6.3c: no verse index: warn, search the reference as text, never fail."""
    monkeypatch.setattr(B, "_WARNED", set())
    r = B.tool_search("pescatori", mode="rg", ref="Mc 1,16")
    assert "error" not in r and "searched as text" in r["note"]
    assert r["n"] >= 1 and r["hits"][0]["book_id"] == "aaaaaaaaaaaa"
    assert "ref filter off" in capsys.readouterr().err
    r = B.tool_search("", ref="Mc 1,16", mode="semantic")      # semantic alone cannot match a reference
    assert "error" not in r and r["mode"] == "hybrid"


# ---------------------------------------------------------------- P8.1b agentic tools

def test_norm_queries_and_ids():
    assert B.norm_queries("a", ["b", "A", " ", "c", "d"]) == ["a", "b", "c"]
    assert B.norm_queries(None, None) == []
    assert B.norm_queries("", ["x"]) == ["x"]
    assert B.norm_ids([3, "7", "c12", None, "x"]) == {3, 7, 12}


def test_short_title():
    assert B.short_title("Mark. A Commentary (NTL 2006)") == "Mark"
    assert B.short_title("The Gospel of Mark: A Commentary") == "The Gospel of Mark"
    assert B.short_title("Il Vangelo di Marco") == "Il Vangelo di Marco"
    assert len(B.short_title("x" * 200)) == 60
    assert B.short_title(None) is None


def test_search_queries_fused_and_back_compat(lib, index):
    one = B.tool_search("Cafarnao sinagoga", mode="hybrid", k=5)
    assert one["query"] == "Cafarnao sinagoga" and one["hits"][0]["chunk_id"]
    many = B.tool_search(queries=["Cafarnao sinagoga", "flight into Egypt exodus"], mode="hybrid", k=5)
    assert many["queries"] == ["Cafarnao sinagoga", "flight into Egypt exodus"]
    books = {h["book_id"] for h in many["hits"]}
    assert {"aaaaaaaaaaaa", "bbbbbbbbbbbb"} <= books          # both wordings contribute
    both = B.tool_search("Cafarnao sinagoga", queries=["flight into Egypt exodus"], mode="hybrid", k=5)
    assert both["queries"] == many["queries"]                 # `query` and `queries` merge
    r = B.tool_search(queries=["a", "b", "c", "d"], mode="rg")
    assert "only the first 3" in r["note"]
    assert B.tool_search(queries="Cafarnao", mode="rg")["n"] == 1   # a bare string is one wording
    assert "error" in B.tool_search(queries=["  "])


def test_search_exclude_ids(lib, index):
    r = B.tool_search(queries=["Gesù chiama Simone e Andrea"], mode="semantic", k=3)
    seen = [h["chunk_id"] for h in r["hits"]]
    r2 = B.tool_search(queries=["Gesù chiama Simone e Andrea"], mode="semantic", k=3,
                       exclude_ids=seen)
    assert r2["excluded"] == len(seen)
    assert not set(seen) & {h["chunk_id"] for h in r2["hits"]}
    r3 = B.tool_search(queries=["Gesù chiama Simone e Andrea"], mode="semantic", k=3,
                       exclude_ids=[str(x) for x in seen])            # ids as strings too
    assert {h["chunk_id"] for h in r3["hits"]} == {h["chunk_id"] for h in r2["hits"]}


def test_search_compact_hits(refs):
    r = B.tool_search(queries=["pescatori di uomini"], mode="hybrid", ref="Mc 1,16-20", k=5,
                      compact=True)
    h = r["hits"][0]
    assert set(h) >= {"id", "book_id", "author", "title", "year", "printed_page", "pdf_page",
                      "snippet", "cite"}
    assert "path" not in h and "source" not in h                       # compact: no file paths
    assert h["book_id"] == "aaaaaaaaaaaa" and h["printed_page"] == "11" and h["pdf_page"] == 13
    assert len(h["snippet"]) <= B.COMPACT_SNIPPET
    assert "Mark 1:16" in h["refs"]                                     # refs from the verse index
    long = {"chunk_id": 1, "snippet": "x " * 300, "title": "T", "cite": "c"}
    assert len(B.compact_hit(long)["snippet"]) <= B.COMPACT_SNIPPET


def test_span_label():
    import verse_index as VI
    k = lambda b, c, v: VI.key(b, c, v)                                 # noqa: E731
    assert B.span_label(k("Mark", 12, 1), k("Mark", 12, 12)) == "Mark 12:1-12"
    assert B.span_label(k("Mark", 4, 35), k("Mark", 5, 2)) == "Mark 4:35-5:2"
    assert B.span_label(k("Matt", 5, 0), k("Matt", 5, 999)) == "Matt 5"
    assert B.span_label(k("Matt", 2, 13), k("Matt", 2, 13)) == "Matt 2:13"


def test_search_mode_param(lib, index):
    for m in ("rg", "semantic", "hybrid"):
        assert B.tool_search(queries=["Cafarnao"], mode=m)["mode"] == m
    assert "error" in B.tool_search(queries=["x"], mode="fuzzy")
    calls = []

    class FakeRR:
        def score(self, q, texts):
            calls.append(q)
            return [float(len(t)) for t in texts]
    import semsearch as S
    old = S.default_reranker
    S.default_reranker = lambda: FakeRR()
    try:
        r = B.tool_search(queries=["Cafarnao", "Egypt"], mode="rerank", k=3)
    finally:
        S.default_reranker = old
    assert r["mode"] == "rerank" and r["n"] >= 1 and calls == ["Cafarnao", "Egypt"]


@pytest.fixture
def long_book(lib):
    """A book long enough for several chunks (written before `index` builds the index)."""
    body = "".join(f"\n<!-- p. {n} | pdf {n + 2} -->\nPagina {n}. " + filler(f"w{n}x", 400)
                   + (" La sinagoga di Cafarnao." if n == 23 else "") + "\n"
                   for n in range(20, 27))
    (lib / "Commentari - Marco" / "Verdi, L., Marco (2001).pdf.md").write_text(
        front(book_id="dddddddddddd", author=["Verdi, Luca"], title="Marco", year="2001",
              lang="it", gospel=["Mark"], source="Commentari - Marco/Verdi, L., Marco (2001).pdf")
        + body)
    B.reset()
    return "dddddddddddd"


def test_read_chunk_neighbours(long_book, index):
    r = B.tool_search(queries=["sinagoga Cafarnao"], mode="rg", author="Verdi", k=1)
    cid = r["hits"][0]["chunk_id"]
    one = B.tool_read(chunk_id=cid)
    assert [c["position"] for c in one["chunks"]] == ["hit"]
    assert one["chunks"][0]["id"] == cid and "Cafarnao" in one["chunks"][0]["markdown"]
    assert one["book"]["book_id"] == long_book and one["cite"].startswith("Verdi")
    nb = B.tool_read(chunk_id=cid, neighbours=1)
    pos = [c["position"] for c in nb["chunks"]]
    assert "hit" in pos and len(pos) >= 2 and set(pos) <= {"before", "hit", "after"}
    lines = [c["lines"][0] for c in nb["chunks"]]
    assert lines == sorted(lines)                                       # book order
    capped = B.tool_read(chunk_id=cid, neighbours=9)
    assert "capped" in capped["note"] and len(capped["chunks"]) <= 2 * B.MAX_NEIGHBOURS + 1
    assert "error" in B.tool_read(chunk_id=999999)
    assert "error" in B.tool_read(chunk_id="nonsense")
    assert "error" in B.tool_read()


def test_read_page_neighbours_alias(lib):
    r = B.tool_read("aaaaaaaaaaaa", printed_page="12", neighbours=1)
    assert [p["printed_page"] for p in r["pages"]] == ["11", "12", "13"]
    r = B.tool_read("aaaaaaaaaaaa", printed_page="12", neighbours=3)
    assert len(r["pages"]) == 3 and "capped" in r["note"]


def test_read_chunk_without_index(lib):
    assert "error" in B.tool_read(chunk_id=1)


def test_positions_one_per_author(lib, index):
    r = B.tool_positions("discepoli pescatori Egypt exodus", mode="hybrid", k_authors=5)
    authors = [p["author"] for p in r["positions"]]
    assert len(authors) == len(set(authors)) and r["n_authors"] == len(authors) >= 2
    assert [p["rank"] for p in r["positions"]] == list(range(1, len(authors) + 1))
    assert "not agreement" in r["note"]
    r = B.tool_positions("discepoli pescatori Egypt exodus", mode="hybrid", k_authors=1)
    assert r["n_authors"] == 1
    assert "error" in B.tool_positions("")


def test_instructions_prompt_rules():
    ins = B.INSTRUCTIONS
    for rule in ("2-3 wordings", "corpus languages", "search again with the vocabulary",
                 "exclude_ids", "Read every passage you cite whole", "Cover every part",
                 "PRINTED", "not found in the library", "simple lookup", "user's language",
                 "translate"):
        assert rule in ins, rule
    p = B.PROMPT.format(instructions=ins, question="Q?")
    assert "Q?" in p and "neighbours=1" in p


def test_http_bearer_auth_and_loopback(lib, monkeypatch):
    import anyio

    async def ok_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    app = B.BearerAuth(ok_app, "s3cret")

    async def hit(headers):
        sent = []

        async def send(m):
            sent.append(m)
        await app({"type": "http", "headers": headers}, None, send)
        return sent[0]["status"]

    async def go():
        return (await hit([]), await hit([(b"authorization", b"Bearer wrong")]),
                await hit([(b"authorization", b"Bearer s3cret")]))
    assert anyio.run(go) == (401, 401, 200)
    assert B.main(["--http", "--host", "0.0.0.0"]) == 2                 # decision 0041
    a = B.http_app("127.0.0.1", 8799, None)
    assert not isinstance(a, B.BearerAuth)
    assert isinstance(B.http_app("127.0.0.1", 8799, "t"), B.BearerAuth)


def test_main_builds_server_before_preload(monkeypatch):
    """The preload thread imports torch; started first, it held the import lock and the client's
    initialize timed out (P8.1b pilot). The server must be built before the thread starts, and
    stdout bound before it too (the preload redirects sys.stdout)."""
    order = []

    def serve(srv, on_bound):
        order.append("bind")
        on_bound()

    class T:
        def __init__(self, target, daemon):
            pass

        def start(self):
            order.append("thread")
    monkeypatch.setattr(B, "build_server", lambda *a: order.append("build") or object())
    monkeypatch.setattr(B, "serve_stdio", serve)
    monkeypatch.setattr(B.threading, "Thread", T)
    monkeypatch.setenv("BIBLICA_PRELOAD", "1")
    assert B.main([]) == 0
    assert order == ["build", "bind", "thread"]


# ---------------------------------------------------------------- P6.10 positions

def test_claim_wordings_templates():
    w = B.claim_wordings("the rock is Peter himself.")
    assert [lab for lab, _ in w] == ["claim", "against", "alternative"]
    assert w[0][1] == "the rock is Peter himself"
    assert "Against the view that the rock is Peter himself" in w[1][1]
    it = B.claim_wordings("la roccia è Pietro stesso e non la sua fede")
    assert it[1][1].startswith("Contro l'opinione che")
    assert [lab for lab, _ in B.claim_wordings("x y", ["a b"], alternatives=False)] == ["claim", "query"]
    assert B.claim_wordings("  ") == []


def test_era_and_cues():
    assert B.era_of("1968.1977") == "1950-1979" and B.era_of(None) == "undated"
    assert B.era_of("2010") == "2000-" and B.era_of("1885") == "before 1900"
    assert B.contrast_cues("This view, however, is unlikely; pace Wrede.", "en") == ["however", "unlikely", "pace"]
    assert "tuttavia" in B.contrast_cues("Tuttavia non convince.", "it")
    assert B.contrast_cues("plain text", "en") == []


def test_pick_authors_one_per_author_and_eras(monkeypatch):
    monkeypatch.setattr(B, "ERA_DECAY", 0.85)
    c = [{"author_key": "a", "era": "2000-", "fused": 1.0},
         {"author_key": "a", "era": "2000-", "fused": 0.9},
         {"author_key": "b", "era": "2000-", "fused": 0.8},
         {"author_key": "c", "era": "2000-", "fused": 0.7},
         {"author_key": "d", "era": "1950-1979", "fused": 0.6}]
    plain = B.pick_authors(c, 3, diversify=False)
    assert [x["author_key"] for x in plain] == ["a", "b", "c"]
    div = B.pick_authors(c, 3)
    assert [x["author_key"] for x in div] == ["a", "b", "d"]       # 0.6 > 0.7 * 0.85**2
    assert len({x["author_key"] for x in B.pick_authors(c, 9)}) == 4


def test_positions_fields_and_options(lib, index):
    r = B.tool_positions("Gesù chiama i discepoli pescatori", k_authors=5)
    assert [w["label"] for w in r["wordings"]] == ["claim", "against", "alternative"]
    ps = r["positions"]
    assert len({p["author"] for p in ps}) == len(ps) == r["n_authors"] >= 2
    for p in ps:
        assert {"id", "author", "era", "found_by", "cues", "printed_page", "cite"} <= set(p)
        assert set(p["found_by"]) <= {"claim", "against", "alternative"}
    r2 = B.tool_positions("Gesù chiama i discepoli pescatori", alternatives=False, diversify=False)
    assert [w["label"] for w in r2["wordings"]] == ["claim"]
    seen = [p["id"] for p in ps]
    r3 = B.tool_positions("Gesù chiama i discepoli pescatori", exclude_ids=seen)
    assert not set(seen) & {p["id"] for p in r3["positions"]}
    assert "error" in B.tool_positions("x", mode="fuzzy")


def test_positions_ref_filter(refs):
    r = B.tool_positions("the flight into Egypt recalls the exodus", ref="Mt 2,13")
    inr = [p for p in r["positions"] if p["in_range"]]
    assert {p["book_id"] for p in inr} == {"bbbbbbbbbbbb"} and r["positions"][0] == inr[0]
    assert all(p["range_match"] == "outside the range" for p in r["positions"] if not p["in_range"])
    assert "ref Matt.2.13" in r["note"] and r["ref"] == "Mt 2,13"
    r = B.tool_positions(None, ref="Mc 1,16-20", k_authors=3)          # ref only (webapp tab)
    assert r["n_authors"] >= 1 and all(p["found_by"] == ["ref"] for p in r["positions"])


def test_positions_without_index(lib):
    assert B.tool_positions("anything")["status"] == "not_available"


# ---------------------------------------------------------------- P6.10b positions with ref

def test_approx_width():
    import verse_index as VI
    k = VI.key
    assert B.approx_width(k("Mark", 8, 27), k("Mark", 8, 30)) == 3
    assert B.approx_width(k("Mark", 8, 27), k("Mark", 9, 1)) == 14        # not 974
    assert B.approx_width(k("Mark", 8, 0), k("Mark", 8, 999)) == 40


def test_positions_ref_tiers_and_outside_fill(long_book, refs):
    r = B.tool_positions("discepoli pescatori chiamata", ref="Mc 1,16-20", k_authors=4)
    ps = r["positions"]
    assert ps[0]["book_id"] == "aaaaaaaaaaaa"                   # comments the pericope (heading)
    assert ps[0]["in_range"] is True and ps[0]["range_match"] == "comments"
    assert ps[0]["passage"].startswith("Mark 1:16")
    order = [p["range_match"] for p in ps]
    tiers = [list(B.RANGE_TIERS.values()).index(m) for m in order]
    assert tiers == sorted(tiers)                               # in-range tiers before outside
    out = [p for p in ps if not p["in_range"]]
    assert out and all(p["range_match"] == "outside the range" for p in out)
    assert "outside the range" in r["note"]
    for p in ps:
        if p["in_range"] and p["range_match"] != "comments":
            assert any(x.startswith("Mark 1:1") for x in p["range_refs"])


@real
def test_real_positions_ref_prefers_the_pericope(real_lib):
    """P6.10b, the coordinator's browser case: with ref Mk 8,27-30 the passages must be on that
    pericope, not ones that cite 8:30 in a list of the silence commands.
    Needs the real bge-m3 embedder: without torch it is skipped (P8.5a-drift: a test
    environment without torch made it fail with ModuleNotFoundError, read as data drift)."""
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    import verse_index as VI
    try:
        VI.open_index(B.index_db(), B.ref_index_db()).close()
    except VI.StaleIndex:
        pytest.skip("verse index missing or stale")
    r = B.tool_positions("the command to silence is part of Mark's messianic secret",
                         ref="Mc 8,27-30", k_authors=8)
    ps = r["positions"]
    assert len(ps) == 8 and all(p["in_range"] for p in ps)
    assert sum(p["range_match"] == "comments" for p in ps) >= 6
    for p in ps:
        if p["range_match"] == "comments":
            assert "8:" in p["passage"] or "Mark 8" in p["passage"]


# ---------------------------------------------------------------- P7.3 lemma search, word study

@pytest.fixture
def lemmas_on(lib, index, tmp_path, monkeypatch):
    import lemmas as LM
    from test_lemmas import raw_dir
    raw = raw_dir(tmp_path)
    p = raw / "greek_lemmata_cltk.py"
    p.write_text(p.read_text().replace("}", ", 'ἁλιεῖς': 'ἁλιεύς', 'ἁλιέων': 'ἁλιεύς'}"))
    lemma_db = tmp_path / "lemmas.sqlite"
    LM.build(lemma_db, raw)
    monkeypatch.setattr(LM, "LEMMA_DB", lemma_db)
    db = tmp_path / "idx.sqlite"
    S.build_fts(db, log=lambda *_: None)
    S.build_lemmas(db)
    LM._OPEN.clear()
    yield db
    LM._OPEN.clear()


def test_search_lemma_match_and_off(lemmas_on):
    r = B.tool_search(queries=["ἁλιέων"], mode="hybrid", k=5, compact=True)
    hit = next(h for h in r["hits"] if h["book_id"] == "aaaaaaaaaaaa")
    assert hit["lemma_match"] == [{"form": "ἁλιεῖς", "lemma": "ἁλιεύς"}]
    assert r["lemma"] == {"ἁλιέων": {"lemmas": ["ἁλιεύς"], "forms": 1}}
    off = B.tool_search(queries=["ἁλιέων"], mode="hybrid", k=5, compact=True, lemma=False)
    assert "lemma" not in off and not any(h.get("lemma_match") for h in off["hits"])


def test_word_study(lemmas_on):
    r = B.tool_word_study("ἁλιεύς", k=3)
    assert [l["lemma"] for l in r["lemmas"]] == ["ἁλιεύς"]
    assert r["forms"] == [{"form": "ἁλιεῖς", "chunks": 1, "count": 1}]
    assert r["passages"][0]["book_id"] == "aaaaaaaaaaaa"
    assert r["passages"][0]["lemma_match"][0]["form"] == "ἁλιεῖς"
    assert "error" in B.tool_word_study("fishermen")
    assert "error" in B.tool_word_study("")
    assert "error" in B.tool_word_study("ἁλιεύς", mode="semantic")


# ---------------------------------------------------------------- P8.5a-fix: "Exact words" with frequent words

def test_rg_mode_searches_frequent_words(lib, index, monkeypatch):
    """Every word frequent ("common", left to the semantic leg in hybrid): rg mode used to
    search nothing and answer 0 hits (`parable`, `regno di Dio` on the live library)."""
    monkeypatch.setattr(S, "DF_MIN", 0)
    monkeypatch.setattr(S, "DF_MAX", 0.0)                    # every word counts as frequent
    con = S.connect(B.index_db())
    plan = S.lexical_plan(con, "sinagoga Cafarnao", S.Filters())
    assert plan and all(t.kind == "common" for t in plan)
    assert all(t.kind == "word" for t in S.exact_plan(plan))
    con.close()
    r = B.tool_search("sinagoga Cafarnao", mode="rg", k=5)
    assert r["hits"] and r["hits"][0]["book_id"] == "aaaaaaaaaaaa"


@real
@pytest.mark.skipif(not REAL_INDEX.exists(), reason="no build/index/semsearch.sqlite")
def test_rg_mode_real_library_frequent_words(monkeypatch):
    for k in ("BIBLICA_LIBRARY", "BIBLICA_INDEX", "BIBLICA_DATA"):
        monkeypatch.delenv(k, raising=False)
    B.reset()
    for q in ("parable", "regno di Dio", "kingdom of God", "seminatore"):
        assert B.tool_search(q, mode="rg", k=3)["hits"], q
    B.reset()


def test_citations_tool(tmp_path, monkeypatch):
    """P7.1: the citations tool reads the graph next to the index (or BIBLICA_CITATIONS);
    not_available without it. Invented books from tools/test_citations.py."""
    from types import SimpleNamespace
    import citations as CI
    import test_citations as TC
    monkeypatch.setenv("BIBLICA_CITATIONS", str(tmp_path / "none.sqlite"))
    assert "not_available" in B.tool_citations(author="Quillard")
    books, cat = TC.make_corpus(tmp_path)
    CI.cmd_extract(SimpleNamespace(books=str(books), limit=None, jobs=1, out=str(tmp_path / "L")))
    CI.cmd_build(SimpleNamespace(layers=str(tmp_path / "L"), out=str(tmp_path / "g.sqlite"), catalog=str(cat),
                                 index=str(tmp_path / "x"), refs=str(tmp_path / "y")))
    monkeypatch.setenv("BIBLICA_CITATIONS", str(tmp_path / "g.sqlite"))
    r = B.tool_citations(author="Ostrander")
    assert r["n_books"] == 2 and "note" in r
    r = B.tool_citations(book="aaaaaaaaaaaa", direction="cites")
    assert r["works"] and r["authors"]
    assert "error" in B.tool_citations()


def test_names_tool(monkeypatch, tmp_path):
    """P8.6: UBKT form with candidates; not_available when the handbook table is missing."""
    import names as NM
    if NM.available():
        out = B.tool_names("Gia-cô-bê", "Mc 10,35", 3)
        assert out["ubkt"] == "Giacôbê" and len(out["candidates"]) == 3
        assert B.tool_names("Ê-li-a", "Gđt 8,1")["ubkt"] == "Êliab"
        assert B.tool_names("Zzyzx")["ubkt"] is None
    monkeypatch.setattr(NM, "TSV", tmp_path / "none.tsv")
    monkeypatch.delenv("BIBLICA_NAMES", raising=False)
    monkeypatch.setenv("BIBLICA_DATA", str(tmp_path))
    monkeypatch.setattr(B, "data_root", lambda s=None: tmp_path)
    assert "not_available" in B.tool_names("Phao-lô")


def test_index_path_in_another_case_still_finds_the_book(lib):
    """The index can hold `Padre Nostro/…` for a file in the folder `Padre nostro`."""
    b = next(iter(B.books().values()))
    other = "library/" + b.rel.removeprefix("library/").swapcase()
    assert B.resolve(other) is b
    assert B._by_rel().get(other) is b and other in B._by_rel()
    assert S.LS.lib_path(B.lib_dir().parent, other).samefile(b.path)


def test_index_rel_matches_another_case():
    c = sqlite3.connect(":memory:")
    c.execute("create table chunks(path text)")
    c.execute("insert into chunks values ('library/Padre Nostro/a.pdf.md')")
    assert S.index_rel(c, "library/Padre nostro/a.pdf.md") == "library/Padre Nostro/a.pdf.md"
    assert S.index_rel(c, "library/none.md") == "library/none.md"


# ---------------------------------------------------------------- cut text says so and reads on

@pytest.fixture
def long_docx(lib):
    """A DOCX source without page markers, one long paragraph per line."""
    lines = [f"Paragraph {n}. " + filler(f"k{n}z", 60) if n % 2 else "" for n in range(1, 121)]
    (lib / "Commentari - Marco" / "Long, L., Notes (2010).docx.md").write_text(
        front(book_id="eeeeeeeeeeee", author=["Long, L."], title="Notes", year="2010", lang="en",
              gospel=["Mark"], source="Commentari - Marco/Long, L., Notes (2010).docx") + "\n".join(lines) + "\n",
        encoding="utf-8")
    B.reset()
    return "eeeeeeeeeeee"


def test_read_docx_window_holds_the_asked_line_and_true_line_numbers(long_docx, monkeypatch):
    """The window was cut at PAGE_CHARS from its first line, with no word about it: with long
    paragraphs the asked line itself was gone, while `lines` named the whole window."""
    monkeypatch.setattr(B, "PAGE_CHARS", 1500)
    lines, _ = B.load(B.resolve(long_docx).path)
    ln = next(i for i, x in enumerate(lines, 1) if x.startswith("Paragraph 61."))
    r = B.tool_read(long_docx, line=ln)
    a, z = r["lines"]
    assert "Paragraph 61." in r["markdown"] and a <= ln <= z and len(r["markdown"]) <= 1500
    assert r["markdown"] == "\n".join(lines[a - 1:z]) and f"line={z + 1}" in r["note"]
    whole = B.tool_read(long_docx, line=ln, whole=True)
    assert whole["lines"] == [ln - 19, ln + 40] and whole["markdown"] == "\n".join(lines[ln - 20:ln + 40])
    # one paragraph longer than the cap: cut, said, read on
    monkeypatch.setattr(B, "PAGE_CHARS", 100)
    parts, at = [], 0
    while at is not None:
        r = B.tool_read(long_docx, line=ln, offset=at)
        parts.append(r["markdown"])
        at = r.get("cut_at")
        assert r["lines"] == [ln, ln] and (at is None or f"cut at character {at}" in r["note"])
    assert len(parts) > 1 and "".join(parts) == lines[ln - 1]


def test_a_cut_page_or_passage_reads_on_with_offset(long_book, index, monkeypatch):
    full = B.tool_read(long_book, printed_page="23")["pages"][0]["markdown"]
    cid = B.tool_search(queries=["sinagoga Cafarnao"], mode="rg", author="Verdi", k=1)["hits"][0]["chunk_id"]
    chunk = B.tool_read(chunk_id=cid)["chunks"][0]["markdown"]
    monkeypatch.setattr(B, "PAGE_CHARS", 300)

    def rest(call, pick):
        parts, at = [], 0
        while at is not None:
            r = call(at)
            p = pick(r)
            assert len(p["markdown"]) <= 300 and bool(p.get("truncated")) == ("cut_at" in p)
            parts.append(p["markdown"])
            at = p.get("cut_at")
            assert at is None or f"cut at character {at}" in r["note"]
        assert len(parts) > 1
        return "".join(parts)

    assert rest(lambda o: B.tool_read(long_book, printed_page="23", offset=o), lambda r: r["pages"][0]) == full
    assert rest(lambda o: B.tool_read(chunk_id=cid, offset=o), lambda r: r["chunks"][0]) == chunk


def test_a_long_page_reads_on_by_line(lib, monkeypatch):
    """What the MCP client can do with the parameters it has: `line` gives the part of a long
    page that holds that line (it always gave the page's start), and the note names the next."""
    paras = [f"Paragraph {n}. " + filler(f"q{n}w", 20) for n in range(1, 13)]
    (lib / "Commentari - Marco" / "Wide, W., Page (2011).pdf.md").write_text(
        front(book_id="ffffffffffff", author=["Wide, W."], title="Page", year="2011", lang="en",
              gospel=["Mark"], source="Commentari - Marco/Wide, W., Page (2011).pdf")
        + "\n<!-- p. 1 | pdf 1 -->\n\n" + "\n\n".join(paras) + "\n\n<!-- p. 2 | pdf 2 -->\nEnd.\n",
        encoding="utf-8")
    B.reset()
    monkeypatch.setattr(B, "PAGE_CHARS", 400)
    lines, _ = B.load(B.resolve("ffffffffffff").path)
    for ln, x in enumerate(lines, 1):
        if x.startswith("Paragraph"):
            r = B.tool_read("ffffffffffff", line=ln)
            assert x[:12] in r["pages"][0]["markdown"] and r["pages"][0]["pdf_page"] == 1
    r = B.tool_read("ffffffffffff", pdf_page=1)
    parts = [r["pages"][0]["markdown"]]
    while m := re.search(r"line=(\d+)", r.get("note", "")):
        r = B.tool_read("ffffffffffff", line=int(m.group(1)))
        parts.append(r["pages"][0]["markdown"])
    assert len(parts) > 3 and "".join(parts) == "\n\n".join(paras)
