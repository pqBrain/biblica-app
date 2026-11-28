"""Tests for tools/citations.py (P7.1). Synthetic text only: every name, title and book here is
invented for the tests.

    uv run --with pytest pytest tools/test_citations.py -q
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import citations as C  # noqa: E402


def fams(cs):
    return [c["family"] for c in cs]


# ------------------------------------------------------------------ bibliography

def test_bib_family_given_forms():
    e = C.parse_bib("Quillard, Henrietta M. The Lamp and the Road. Springfield: Fable Press, 1984.", None)
    assert (e["family"], e["given"], e["title"], e["year"]) == (
        "Quillard", "Henrietta M.", "The Lamp and the Road", 1984)
    e = C.parse_bib("Ostrander, P. T., The Hidden Garden (Northvale 1971).", None)
    assert (e["family"], e["title"], e["year"]) == ("Ostrander", "The Hidden Garden", 1971)


def test_bib_initials_then_space():
    e = C.parse_bib("Velmont, J. The Seven Bridges. Arden: Lark, 1999.", None)
    assert e["family"] == "Velmont" and e["title"] == "The Seven Bridges"


def test_bib_upper_and_paren_forms():
    e = C.parse_bib("ZANFORTI R., Il libro delle ombre, Torino 1977.", None)
    assert (e["family"], e["given"], e["year"]) == ("Zanforti", "R.", 1977)
    e = C.parse_bib("Morvan (E.)-Talbec (R.), Le chemin des pierres, Paris 1960.", None)
    assert e["family"] == "Morvan" and e["title"].startswith("Le chemin")


def test_bib_ditto_and_author_date():
    a = C.parse_bib("Hallgren, Oskar. The First Lamp. Vale: Ink, 1970.", None)
    b = C.parse_bib("———. The Second Lamp. Vale: Ink, 1975.", a)
    assert b["form"] == "ditto" and b["family"] == "Hallgren" and b["year"] == 1975
    d = C.parse_bib("Brisk, T. 1988. A Field of Reeds. Dunmore: Owl.", None)
    assert d["year"] == 1988 and d["title"] == "A Field of Reeds"


def test_bib_title_keeps_saint_abbreviation():
    e = C.parse_bib("Corran, W. The Letters of St. Ambrel. Wex: Hill, 1955.", None)
    assert e["title"] == "The Letters of St. Ambrel"


def test_bib_several_entries_in_one_block():
    es = C.bib_entries("Pell, Ada R. The Quiet Hill. Moor: Sand, 2001. Treve, Owen D. “The Well.” "
                       "Pages 1–9 in Stones. Moor: Sand, 2003.", None)
    assert fams(es) == ["Pell", "Treve"]


def test_bib_rejects_non_entries():
    assert C.parse_bib("New York: Harper & Row, 1973.", None) is None
    assert C.parse_bib("(b) The disciples on the road (8:32–33)", None) is None


# ------------------------------------------------------------------ footnotes

def test_footnote_full_citations():
    cs = C.parse_footnote("See E. Quillard, The Lamp and the Road (Springfield, 1984), 33; cf. also "
                          "R. T. Ostrander, “The Garden,” JQS 4 (1990): 1-9.", {}, [])
    assert fams(cs) == ["Quillard", "Ostrander"]
    assert cs[0]["given"] == "E." and cs[0]["title"] == "The Lamp and the Road" and cs[0]["year"] == 1984


def test_footnote_lead_words_are_not_given_names():
    cs = C.parse_footnote("Già R. Zanforti, Il libro, 12; diversamente W. Morlacchi, ivi.", {}, [])
    assert [(c["family"], c["given"]) for c in cs] == [("Zanforti", "R."), ("Morlacchi", "W.")]


def test_footnote_full_name_needs_reference():
    cs = C.parse_footnote("See Dorian Velmont, The Seven Bridges (Arden: Lark, 1999), 4.", {}, [])
    assert fams(cs) == ["Velmont"]
    assert C.parse_footnote("The Maccabean Revolt, and the war that followed.", {}, []) == []


def test_footnote_short_and_author_date():
    cs = C.parse_footnote("Quillard, p. 37. See Ostrander, Garden, 14-15.", {}, [])
    assert fams(cs) == ["Quillard", "Ostrander"] and cs[1]["title"] == "Garden"
    cs = C.parse_footnote("Brisk (1988: 277) argues this (contra Pell 2001, 12).", {}, [])
    assert [(c["family"], c["year"]) for c in cs] == [("Brisk", 1988), ("Pell", 2001)]


def test_footnote_title_slot_is_not_an_author():
    cs = C.parse_footnote("Velmont, Bridges, 51, followed by Treve, Wells, spec. 85.", {}, [])
    assert fams(cs) == ["Velmont", "Treve"]


def test_footnote_small_capitals():
    cs = C.parse_footnote("Cf. M. HALLGREN, «La lampe», in RQB 4 (1996), 1-9; R. TreVENNA, The Ford, 3.", {}, [])
    assert [C.fold(f) for f in fams(cs)] == ["hallgren", "trevenna"]


def test_footnote_ignores_bible_places_publishers():
    t = "Cf. Matt 5:3; Mark, 5. London, 1990. New York: T&T Clark, 2012."
    assert C.parse_footnote(t, {}, []) == []


def test_footnote_ibid_repeats_previous():
    prev = C.parse_footnote("E. Quillard, The Lamp, 12.", {}, [])
    cs = C.parse_footnote("Ibid., 14.", {}, prev)
    assert cs[0]["form"] == "ibid" and cs[0]["family"] == "Quillard"


def test_footnote_bibliography_form():
    cs = C.parse_footnote("Pell, Ada R. “The Quiet Hill.” JQS 2 (1980): 1–9. ———. “The Field.” JQS 3 "
                          "(1981): 4–8.", {}, [])
    assert fams(cs) == ["Pell", "Pell"] and cs[1]["form"] == "ditto"


def test_particle_is_a_preposition_in_prose():
    cs = C.parse_footnote("la tesi di Zanforti, p. 4.", {}, [])
    assert fams(cs) == ["Zanforti"]


# ------------------------------------------------------------------ identity and links

def test_title_keys_and_clean():
    assert C.key_words("Matthew 2:538") == ["matthew"]
    assert C.clean_title("“Matthew,” 153.") == "Matthew"
    assert C.title_match(["matthew", "hermeneia"], ["matthew"])
    assert not C.title_match(["mark", "marcan", "epistemology"], ["mark"])
    assert not C.title_match(["gospel", "according", "st", "john"], ["gospel", "according", "st", "matthew"])


def _book(bid, pages, authors=("Writer, A.",)):
    return {"schema_version": 1, "book": {"id": bid, "title": f"Book {bid}", "authors": list(authors),
                                          "year": 2000, "lang": ["en"]}, "pages": pages}


def _page(n, blocks, printed=None):
    return {"pdf_page": n, "printed_page": printed or str(n), "blocks": blocks}


def _blk(i, typ, text):
    return {"id": f"p{i}", "type": typ, "text": text}


def make_corpus(tmp: Path):
    books = tmp / "books"
    books.mkdir()
    a = _book("aaaaaaaaaaaa", [
        _page(3, [_blk(1, "footnote", "See E. Quillard, The Lamp and the Road (Springfield, 1984), 33.")]),
        _page(4, [_blk(2, "footnote", "Quillard, Lamp, 40.")]),
        _page(9, [_blk(3, "bibliography", "Quillard, Elm. The Lamp and the Road. Springfield: Fable, 1984."),
                  _blk(4, "bibliography", "Ostrander, P. T. The Hidden Garden. Northvale: Owl, 1971.")]),
    ])
    b = _book("bbbbbbbbbbbb", [
        _page(5, [_blk(1, "footnote", "Cf. E. Quillard, The Lamp and the Road, 12; P. T. Ostrander, "
                                      "The Hidden Garden (Northvale, 1971), 3.")]),
    ], authors=("Quillard, E.",))
    for d in (a, b):
        (books / f"{d['book']['id']}.json").write_text(json.dumps(d))
    cat = tmp / "catalog.sqlite"
    con = sqlite3.connect(cat)
    con.executescript("""
        create table people(person_id, display, family, given, ancient, viaf, wikidata, orcid);
        create table works(work_id, title, subtitle, authors, author_ids, covers, original_lang, kind,
                           translation_of, n_editions, n_files, source_kind);
        create table files(sha256, book_id, kind, size_mb, pages, empty, n_paths);
        create table file_paths(path, sha256, folder, file, edition_id, work_id, part, copy_markers,
                                lang, lang_source, primary_copy);
        insert into people values ('p_quillard_e', 'Elm Quillard', 'Quillard', 'Elm', 0, null, null, null);
        insert into works values ('w_quillard_lamp', 'The Lamp and the Road', null, '[]',
                                  '["p_quillard_e"]', '[]', null, null, null, 1, 1, null);
        insert into files values ('s1', 'bbbbbbbbbbbb', 'pdf', 1, 1, 0, 1);
        insert into file_paths values ('x.pdf', 's1', 'x', 'x.pdf', 'e_b', 'w_quillard_lamp', null, null, 'en', null, 1);
    """)
    con.commit()
    con.close()
    return books, cat


def test_extract_and_build_graph(tmp_path):
    books, cat = make_corpus(tmp_path)
    layers = tmp_path / "layers"
    graph = tmp_path / "citations.sqlite"
    C.cmd_extract(SimpleNamespace(books=str(books), limit=None, jobs=1, out=str(layers)))
    head = json.loads((layers / "aaaaaaaaaaaa.jsonl").read_text().splitlines()[0])
    assert head["header"] and head["n_footnotes"] == 2
    C.cmd_build(SimpleNamespace(layers=str(layers), out=str(graph), catalog=str(cat),
                                index=str(tmp_path / "none.sqlite"), refs=str(tmp_path / "none2.sqlite")))
    con = C.open_graph(graph)
    meta = C.graph_info(con)
    assert meta["books"] == 2 and meta["cites"] >= 6
    # the short title "Lamp" joins the full title; the work links to the catalog
    w = con.execute("select * from works where author_id = 'quillard|e'").fetchall()
    assert len(w) == 1 and w[0]["catalog_work_id"] == "w_quillard_lamp"
    r = C.who_cites(con, author="Quillard")
    assert r["n_books"] == 2 and r["citing_books"][0]["book_id"] == "aaaaaaaaaaaa"
    assert "33" in r["citing_books"][0]["pages"][0] or r["citing_books"][0]["pages"]
    r = C.who_cites(con, book="bbbbbbbbbbbb")            # the library book is cited by book a
    assert r["target"]["catalog_work_id"] == "w_quillard_lamp"
    assert {b["book_id"] for b in r["citing_books"]} >= {"aaaaaaaaaaaa"}
    r = C.book_cites(con, "aaaaaaaaaaaa")
    labels = [x["label"] for x in r["works"]]
    assert any("Lamp and the Road" in x for x in labels) and any("Hidden Garden" in x for x in labels)
    lamp = next(x for x in r["works"] if "Lamp" in x["label"])
    assert lamp["in_library"] == "bbbbbbbbbbbb"
    assert C.who_cites(con, author="Nobody")["n_cites"] == 0
