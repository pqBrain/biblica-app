# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "numpy>=1.26", "sqlite-vec>=0.1.6"]
# ///
"""Tests for tools/lemmas.py and the P7.3 lemma search in semsearch (tiny fixtures, no model).
Run: uv run --with pytest --with numpy --with sqlite-vec pytest tools/test_lemmas.py"""

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lemmas as LM  # noqa: E402
import semsearch as S  # noqa: E402
from test_semsearch import FakeEmb, book, para  # noqa: E402

MORPHGNT = """\
020205 V- 3PPI-P-- ἀφίενται ἀφίενται ἀφίενται ἀφίημι
020205 V- 3XPI-P-- ἀφέωνται ἀφέωνται ἀφέωνται ἀφίημι
020603 V- 3IPI-P-- ἐσκανδαλίζοντο ἐσκανδαλίζοντο ἐσκανδαλίζοντο σκανδαλίζω
020603 C- -------- καὶ καὶ καί καί
"""


def raw_dir(tmp: Path) -> Path:
    d = tmp / "raw"
    d.mkdir()
    with zipfile.ZipFile(d / "morphgnt-sblgnt-master.zip", "w") as z:
        z.writestr("sblgnt-master/62-Mk-morphgnt.txt", MORPHGNT)
    (d / "greek_lemmata_cltk.py").write_text(
        "LEMMATA = {'ἀφῆκα': 'ἀφίημι', 'σκανδαλίσει': 'σκανδαλίζω', 'δι': 'Ζεύς', "
        "'προκαταλελεγμένους': 'πρό,κατάλέγω3', 'λύσεως': 'λύσις1'}\n", encoding="utf-8")
    (d / "dodson.csv").write_text(
        '"Strong\'s"\t"GK"\t"Greek Word"\t"brief"\t"long"\n'
        '"0863"\t"0918"\t"a)fi/hmi"\t"I send away, forgive"\t"x"\n'
        '"4624"\t"4997"\t"skandali/zw"\t"I cause to stumble"\t"y"\n', encoding="utf-8")
    with zipfile.ZipFile(d / "morphhb-master.zip", "w") as z:
        z.writestr("morphhb-master/wlc/Gen.xml",
                   '<w lemma="1254 a" morph="HVqp3ms">בָּרָ֣א</w>'
                   '<w lemma="c/1254 a" morph="HC/Vqw3ms">וַ/יִּבְרָ֣א</w>')
    (d / "strongs-hebrew-dictionary.js").write_text(
        'var strongsHebrewDictionary = {"H1254":{"lemma":"בָּרָא","strongs_def":"to create"}};\n'
        "module.exports = strongsHebrewDictionary;\n", encoding="utf-8")
    return d


def test_fold_matches_semsearch():
    for w in ["ἀφέωνται", "Ἰησοῦς", "בְּרֵאשִׁית", "Đức", "ᾠδῇ"]:
        assert LM.fold(w) == S.fts_fold(w)
    assert LM.beta_fold("a)fi/hmi") == "αφιημι"
    assert LM.beta_fold("*)abba=") == "αββα"
    assert LM.script("ἀφίημι") == "grc" and LM.script("ברא") == "hbo" and LM.script("abc") is None


def test_build_map(tmp_path):
    out = tmp_path / "lemmas.sqlite"
    meta = LM.build(out, raw_dir(tmp_path))
    import sqlite3
    c = sqlite3.connect(out)
    forms = set(c.execute("select form, lemma, src from forms"))
    assert ("αφεωνται", "αφιημι", "morphgnt") in forms
    assert ("αφηκα", "αφιημι", "cltk") in forms
    assert ("σκανδαλισει", "σκανδαλιζω", "cltk") in forms
    assert ("λυσεωσ", "λυσισ", "cltk") in forms               # homonym digit dropped
    assert not any(f == "δι" for f, _, _ in forms)            # short CLTK form left out
    assert not any("," in l for _, l, _ in forms)            # compound analyses skipped
    assert ("ויברא", "H1254", "morphhb") in forms and ("ברא", "H1254", "strongs") in forms
    disp, gloss, strong = c.execute("select display, gloss, strong from lemmas where lemma = 'αφιημι'").fetchone()
    assert (disp, gloss, strong) == ("ἀφίημι", "I send away, forgive", "G863")
    assert meta["hebrew_lemmas"] == 1


@pytest.fixture
def lemma_index(tmp_path, monkeypatch):
    lemma_db = tmp_path / "lemmas.sqlite"
    LM.build(lemma_db, raw_dir(tmp_path))
    monkeypatch.setattr(LM, "LEMMA_DB", lemma_db)
    con = S.connect(tmp_path / "i.sqlite")
    emb = FakeEmb()
    S.check_model(con, emb)
    a = book(tmp_path, "a", ["<!-- p. 5 | pdf 7 -->", "The verb ἀφίημι: Jesus forgives the paralytic.",
                             "", para(320, "filler")])
    b = book(tmp_path, "b", ["<!-- p. 8 | pdf 9 -->", "Mk 2,5 ἀφέωνταί σου αἱ ἁμαρτίαι, and ἀφίενται.",
                             "", para(320, "riempi")], book_id="bb", lang="it")
    c = book(tmp_path, "c", ["<!-- p. 3 | pdf 4 -->", "Mk 6,3 καὶ ἐσκανδαλίζοντο ἐν αὐτῷ, וַיִּבְרָא.",
                             "", para(320, "altro")], book_id="bc")
    S.index_files(con, [a, b, c], emb, log=lambda *_: None)
    con.commit()
    db = tmp_path / "i.sqlite"
    S.build_fts(db, log=lambda *_: None)
    meta = S.build_lemmas(db)
    assert meta["lfts_chunks"] >= 3, meta
    return con, emb, db


def test_corpus_and_expand(lemma_index):
    con, emb, db = lemma_index
    lm = LM.open_for(db)
    x = lm.expand("ἀφίημι")
    assert [l["display"] for l in x["lemmas"]] == ["ἀφίημι"]
    assert {"αφιημι", "αφεωνται", "αφιενται"} <= set(x["forms"])
    assert [l["display"] for l in lm.expand("ἀφέωνται")["lemmas"]] == ["ἀφίημι"]   # any form
    tbl = lm.forms_table(["αφιημι"])
    assert {r["form"] for r in tbl} >= {"ἀφέωνταί", "ἀφίενται"}            # spelled as printed
    assert [l["lemma"] for l in lm.expand("ברא")["lemmas"]] == ["H1254"]
    assert [l["display"] for l in lm.expand("σκανδαλίσει")["lemmas"]] == ["σκανδαλίζω"]  # not in the corpus
    assert lm.meta["coverage"]["grc"]["forms_lemmatised"] >= 4


def ids(con, got):
    return {S.chunk_hits(con, c)[0] for c, _ in got}


def test_lemma_search_on_and_off(lemma_index):
    con, emb, db = lemma_index
    flt = S.Filters()
    assert ids(con, S.run_search(con, None, "ἀφίημι", 5, flt, "bm25", lemma=False)) == {"ba"}
    on = S.run_search(con, None, "ἀφίημι", 5, flt, "bm25")
    assert ids(con, on) == {"ba", "bb"} and S.chunk_hits(con, on[0][0])[0] == "ba"   # exact form first
    assert ids(con, S.run_search(con, None, "σκανδαλίζω", 5, flt, "bm25")) == {"bc"}
    assert ids(con, S.run_search(con, None, "σκανδαλίζω", 5, flt, "bm25", lemma=False)) == set()
    assert ids(con, S.run_search(con, None, "בָּרָא", 5, flt, "bm25")) == {"bc"}
    # hybrid takes the lemma list too; the language filter still applies
    assert "bb" in ids(con, S.run_search(con, emb, "ἀφίημι", 5, flt, "hybrid", parallel=False))
    assert ids(con, S.run_search(con, None, "ἀφίημι", 5, S.Filters(lang="it"), "bm25")) == {"bb"}
    tm: dict = {}
    S.run_search(con, None, "ἀφίημι", 5, flt, "bm25", timing=tm)
    assert "lemma" in tm


def test_lemma_notes(lemma_index):
    con, emb, db = lemma_index
    exp = S.lemma_expansions(str(db), S.lexical_plan(con, "ἀφίημι", S.Filters()))
    assert exp["ἀφίημι"]["lemmas"] == ["ἀφίημι"]
    assert exp["ἀφίημι"]["gloss"] == ["I send away, forgive"]          # the fixture's map, not build/
    m = S.lemma_matches("ἀφέωνταί σου αἱ ἁμαρτίαι, and ἀφίημι", exp)
    assert m == [{"form": "ἀφέωνταί", "lemma": "ἀφίημι", "query": "ἀφίημι"}]   # own form not listed
    assert S.lemma_expansions(str(db), S.lexical_plan(con, "ἀφίημι", S.Filters()), False) == {}


def test_common_lemma_not_expanded(lemma_index, monkeypatch):
    con, emb, db = lemma_index
    monkeypatch.setattr(S, "LEMMA_DF_MAX", 0.0)
    monkeypatch.setattr(S, "DF_MIN", 0)
    assert S.lemma_expansions(str(db), S.lexical_plan(con, "ἀφίημι", S.Filters())) == {}


def test_missing_or_stale_lemma_file_is_off(lemma_index, capsys):
    con, emb, db = lemma_index
    LM.corpus_path(db).unlink()
    LM._OPEN.clear()
    assert ids(con, S.run_search(con, None, "ἀφίημι", 5, S.Filters(), "bm25")) == {"ba"}
    assert "no lemma table" in capsys.readouterr().err
    LM._OPEN.clear()
    S.build_lemmas(db)
    S.build_fts(db, log=lambda *_: None)                    # FTS rebuilt after: lemma file stale
    assert LM.open_for(db) is None
    assert "stale" in capsys.readouterr().err


def test_lemma_weight_word_lookup_vs_question():
    T = S.Term
    exp = {"ἀφίημι": {}}
    assert S.lemma_weight([T("ἀφίημι", "x", "greek")], exp) == S.LEMMA_WEIGHT
    assert S.lemma_weight([T("ἀφίημι", "x", "greek"), T("Mk 2:5", "x", "ref"),
                           T("which", "x", "common")], exp) == S.LEMMA_WEIGHT
    assert S.lemma_weight([T("ἀφίημι", "x", "greek"), T("forgiveness", "x", "word")],
                          exp) == S.LEMMA_WEIGHT_MIXED


def test_fts_index_command_builds_lemmas(lemma_index, capsys):
    import argparse
    con, emb, db = lemma_index
    LM.corpus_path(db).unlink()
    S.cmd_fts_index(argparse.Namespace(db=db, out=None, no_lemmas=False))
    out = capsys.readouterr().out.splitlines()
    assert json.loads(out[-1])["lfts_chunks"] >= 3 and LM.corpus_path(db).exists()
    LM.corpus_path(db).unlink()
    S.cmd_fts_index(argparse.Namespace(db=db, out=None, no_lemmas=True))
    assert not LM.corpus_path(db).exists()


def test_full_map_found_when_recorded_path_is_from_another_machine(tmp_path, monkeypatch):
    """P8.5a-fix: the corpus table records the Mac's absolute path of lemmas.sqlite; on the
    Windows PC the map is found under the data root of the index instead."""
    import lemmas as LM
    root = tmp_path / "data"
    (root / "build" / "index").mkdir(parents=True)
    (root / "build" / "open").mkdir(parents=True)
    corpus = root / "build" / "index" / "semsearch.lemmas.sqlite"
    corpus.write_bytes(b"")
    full = root / "build" / "open" / "lemmas.sqlite"
    full.write_bytes(b"")
    monkeypatch.delenv("BIBLICA_LEMMA_DB", raising=False)
    monkeypatch.delenv("BIBLICA_DATA", raising=False)
    mac = "/Users/someone/dev/biblica/build/open/lemmas.sqlite"
    assert LM.full_map_path(mac, corpus) == full.resolve()
    assert LM.full_map_path("C:\\Users\\x\\lemmas.sqlite", corpus) == full.resolve()
    other = tmp_path / "elsewhere.sqlite"
    other.write_bytes(b"")
    monkeypatch.setenv("BIBLICA_LEMMA_DB", str(other))
    assert LM.full_map_path(mac, corpus) == other
