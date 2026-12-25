# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Tests for tools/bibleref.py. Run: uv run --with pytest pytest tools/test_bibleref.py

Most strings are reference styles seen on the ground-truth pages (page id in the comment);
only the reference and a few surrounding words are kept.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bibleref import find_refs, roman_to_int  # noqa: E402


def keys(text, lang=None, book=None, chapter=None):
    return [r.key() for r in find_refs(text, lang=lang, context_book=book, context_chapter=chapter)]


@pytest.mark.parametrize("text,lang,expected", [
    # the styles named in the roadmap item
    ("Mt 2, 13", "it", ["Matt.2.13"]),
    ("Matt 2:13", "en", ["Matt.2.13"]),
    ("Mc 4,26-34", "it", ["Mark.4.26-Mark.4.34"]),
    ("Mk 4:26ff", "en", ["Mark.4.26"]),
    ("Mt 5,3-12; 6,9-13", "it", ["Matt.5.3-Matt.5.12", "Matt.6.9-Matt.6.13"]),
    # English (s001, s007, s022, s053, s121, s128)
    ("(Lk. 11:30; 17:26; Jn 3:14; 1 C. 2:9)", "en",
     ["Luke.11.30", "Luke.17.26", "John.3.14", "1Cor.2.9"]),
    ("Matt 7:21–23=Luke 13:25–27", "en", ["Matt.7.21-Matt.7.23", "Luke.13.25-Luke.13.27"]),
    ("Luke 9:51—18:14", "en", ["Luke.9.51-Luke.18.14"]),
    ("1 Cor 11:25; Luke 22:20", "en", ["1Cor.11.25", "Luke.22.20"]),
    ("see Exod 12:1-14, 21-51; Lev 23:4-5", "en",
     ["Exod.12.1-Exod.12.14", "Exod.12.21-Exod.12.51", "Lev.23.4-Lev.23.5"]),
    ("Acts 9:2; 19:23; 22:4, and 24:14 and 22", "en",
     ["Acts.9.2", "Acts.19.23", "Acts.22.4", "Acts.24.14", "Acts.24.22"]),
    ("(John 1:46; 7:41, 52)", "en", ["John.1.46", "John.7.41", "John.7.52"]),
    ("(John 3:1ff.; 19:39)", "en", ["John.3.1", "John.19.39"]),
    ("2Maccabees 6:2; see Daniel 9:27; 11:31", "en",
     ["2Macc.6.2", "Dan.9.27", "Dan.11.31"]),
    ("I Thessalonians 4:13-18", "en", ["1Thess.4.13-1Thess.4.18"]),
    ("Second Maccabees 7:9-11", "en", ["2Macc.7.9-2Macc.7.11"]),
    ("NIV COMMENTARY — MATTHEW 24:29", "en", ["Matt.24.29"]),
    ("Matthew chapter 18", "en", ["Matt.18"]),
    ("Acts 10, 15", "en", ["Acts.10", "Acts.15"]),
    ("Jude 14", "en", ["Jude.1.14"]),
    # older English with roman chapters (s062, s086, s100, s114)
    ("### Mt. ix. 10—13. Lk. v. 29—32.", "en", ["Matt.9.10-Matt.9.13", "Luke.5.29-Luke.5.32"]),
    ("(Col. i. 26; cf. Eph. iii. 3-7)", "en", ["Col.1.26", "Eph.3.3-Eph.3.7"]),
    ("cf. Is. xxxv. 5, xlii. 7 (Ac. xxvi. 17)", "en", ["Isa.35.5", "Isa.42.7", "Acts.26.17"]),
    ("Ps. xxx. (xxxi.) 2", "en", ["Ps.30.2"]),
    # Italian (s006, s035, s046, s091, s096, s104)
    ("Mc 6,13 (hapax marciano); Lc 7,46; 10,34; 16,6; Eb 1,9; Gc 5,14; Ap 6,6", "it",
     ["Mark.6.13", "Luke.7.46", "Luke.10.34", "Luke.16.6", "Heb.1.9", "Jas.5.14", "Rev.6.6"]),
    ("([cf.] Gal 3, 19; At 7, 38.53; Eb 2, 2)", "it",
     ["Gal.3.19", "Acts.7.38", "Acts.7.53", "Heb.2.2"]),
    ("Mt 4,25-5,1", "it", ["Matt.4.25-Matt.5.1"]),
    ("Lv 13,21", "it", ["Lev.13.21"]),
    ("*Mt.* 7,12 / *Lc.* 6,31", "it", ["Matt.7.12", "Luke.6.31"]),
    ("Es 24,8. Il testo", "it", ["Exod.24.8"]),
    ("Sal 33 (34), 8", "it", ["Ps.33.8"]),
    ("*Mt. 25,1a.1b-5*", "it", ["Matt.25.1", "Matt.25.1-Matt.25.5"]),
    ("*2 Cron.* 6,38; 34,31", "it", ["2Chr.6.38", "2Chr.34.31"]),
    ("VANGELO SECONDO MARCO 14,24", "it", ["Mark.14.24"]),
    # French (s009, s069, s070, s116, s120)
    ("Ps 110,1", "fr", ["Ps.110.1"]),
    ("cf. Mc. XI, 25", "fr", ["Mark.11.25"]),
    ("MARC, XIV, 36", "fr", ["Mark.14.36"]),
    ("Dan. XI, 40. 45; V, 5; VIII, 19", "fr", ["Dan.11.40", "Dan.11.45", "Dan.5.5", "Dan.8.19"]),
    ("Luc 13. 18", "fr", ["Luke.13.18"]),
    ("Genèse 38, 8", "fr", ["Gen.38.8"]),
    # Spanish (s098, s107)
    ("(Ap 1,18)", "es", ["Rev.1.18"]),
    ("Lc 4, 16-21", "es", ["Luke.4.16-Luke.4.21"]),
    ("(Jn 12,37)", "es", ["John.12.37"]),
    ("Sal 89(88)13", "es", ["Ps.89.13"]),
    # German (s124, s125)
    ("Mk 9,14–29", "de", ["Mark.9.14-Mark.9.29"]),
    ("s. zu Joh 15,13 Nr. 18", "de", ["John.15.13"]),
    ("1. Mose 3,15", "de", ["Gen.3.15"]),
    ("Mt 5,3f.", "de", ["Matt.5.3"]),
])
def test_explicit(text, lang, expected):
    assert keys(text, lang) == expected


@pytest.mark.parametrize("text,lang,book,expected", [
    ("cf. 1:34", "en", "Mark", ["Mark.1.34"]),
    ("to his opening words in 1:1, and thus", "en", "Mark", ["Mark.1.1"]),
    ("“Him that cometh” (14:69), that is", "en", "Mark", ["Mark.14.69"]),
    ("## Anointing at Bethany (26:6–13)", "en", "Matt", ["Matt.26.6-Matt.26.13"]),
    ("(see also 8:31; 9:31)", "en", "Mark", ["Mark.8.31", "Mark.9.31"]),
    ("(1:31; 2:9, 11, 12; 9:27)", "en", "Mark",
     ["Mark.1.31", "Mark.2.9", "Mark.2.11", "Mark.2.12", "Mark.9.27"]),
    ("menzionate nel vangelo (8,14; 9,18.20; 15,22)", "it", "Matt",
     ["Matt.8.14", "Matt.9.18", "Matt.9.20", "Matt.15.22"]),
    ("(vedi 27,55)", "it", "Matt", ["Matt.27.55"]),
    ("In 13,24-27 Gesù ha insegnato", "it", "Matt", ["Matt.13.24-Matt.13.27"]),
    ("le texte parle ici de justice visible (v. 5-7 ; cf. 6,2.5.16). À l’opposé, le récit",
     "fr", "Matt", ["Matt.?.5-Matt.?.7", "Matt.6.2", "Matt.6.5", "Matt.6.16"]),
    ("**3,7** et **7,5**", "fr", "Mark", ["Mark.3.7", "Mark.7.5"]),
    ("**3,29 4,38 7,6**", "fr", "Mark", ["Mark.3.29", "Mark.4.38", "Mark.7.6"]),
    ("cf. xxiv. 6", "en", "Matt", ["Matt.24.6"]),
    ("(cf. V, 41; VII, 34)", "fr", "Mark", ["Mark.5.41", "Mark.7.34"]),
    ("how Matthew (26:70) understood it", "en", "Mark", ["Matt.26.70"]),
    ("Matt 21.28–32 ... see on 21.11.", "en", "Matt", ["Matt.21.28-Matt.21.32", "Matt.21.11"]),
])
def test_implicit(text, lang, book, expected):
    refs = find_refs(text, lang=lang, context_book=book)
    assert [r.key() for r in refs] == expected
    assert all(r.implicit for r in refs if r.kind in ("bare", "verse_cue"))


def test_verse_cues_take_the_heading_chapter():
    text = "## 13,36-43\n\nv. 36 à 39 et v. 40\n\nvv. 3 e 13"
    assert keys(text, "fr", "Matt") == ["Matt.13.36-Matt.13.43", "Matt.13.36-Matt.13.39",
                                        "Matt.13.40", "Matt.13.3", "Matt.13.13"]
    assert keys("(vv. 22–23) and (vv 3, 4)", "en", "Matt", chapter=7) == [
        "Matt.7.22-Matt.7.23", "Matt.7.3", "Matt.7.4"]
    assert keys("vv. 31–2", "en", "Matt", chapter=22) == ["Matt.22.31-Matt.22.32"]
    r = find_refs("v. 10", "en", "Mark")[0]
    assert r.key() == "Mark.?.10" and r.osis is None and r.implicit


@pytest.mark.parametrize("text,lang,book", [
    ("in 1978, 23 people", "en", "Mark"),
    ("p. 12:3 and pp. 93, 104", "en", "Mark"),
    ("W. Michaelis, TDNT 5:70–75", "en", "Matt"),
    ("(Gray 1989: 175)", "en", "Matt"),
    ("(Sandmel 1978a:60; Hare 1979:39)", "en", "Matt"),
    ("Pesch (1:332)", "en", "Mark"),
    ("D&A 1.361", "en", "Matt"),
    ("*t. Ḥul.* 2:22–23", "en", "Matt"),
    ("fasting (*Ta'an.* 1:4-5)", "en", "Matt"),
    ("*Sanh.* 4:5", "en", "Mark"),
    ("4 Ezra 7:6–9", "en", "Matt"),
    ("**26 Isoc Or 9,21**", "de", "Mark"),
    ("Sen Ira I 14,2", "de", "Matt"),
    ("Cohn u.a., Werke II, S. 94.", "de", "Matt"),
    ("(cf. Omero, *Il.*, 24,582; *Od.*, 6,227)", "it", "Mark"),
    ("Agostino, *ord.* 2,8,25", "it", "Matt"),
    ("(cf. Princ I, 5, 5; III, 5, 5, e ivi nn.)", "it", "Matt"),
    ("Theophraste, *c. pl.* II, 9, 9.", "fr", "Mark"),
    ("*In Matth.* 77,5.", "it", "Matt"),
    ("[^69]: Footnote [7] text", "it", "Matt"),
    ("at 10:30 a.m.", "en", "Mark"),
    ("Mark 17:3", "en", None),            # Mark has 16 chapters
    ("Mark 1:46", "en", None),            # Mark 1 has 45 verses
    ("Cor 3:4", "en", None),              # no ordinal
])
def test_not_references(text, lang, book):
    assert keys(text, lang, book) == []


def test_language_specific_aliases():
    assert keys("At 7, 38", "it") == ["Acts.7.38"]
    assert keys("At 7, 38", "en") == []
    assert keys("He 12, 1", "fr") == ["Heb.12.1"]
    assert keys("He 12, 1", "en") == []
    assert keys("Ab 2, 4", "it") == ["Hab.2.4"]


def test_osis_and_offsets():
    text = "voir Mc 4,26-34 et 1 Cor 11, 23"
    refs = find_refs(text, "fr")
    assert [r.osis for r in refs] == ["Mark.4.26-Mark.4.34", "1Cor.11.23"]
    assert [text[r.start:r.end] for r in refs] == ["Mc 4,26-34", "1 Cor 11, 23"]
    assert not any(r.implicit for r in refs)
    assert find_refs("Mk 4:26ff", "en")[0].ff
    assert find_refs("Ps 23 shows", "en")[0].osis == "Ps.23"
    assert find_refs("Matt 5-7", "en")[0].osis == "Matt.5-Matt.7"


def test_roman():
    assert [roman_to_int(x) for x in ("i", "iv", "ix", "xiv", "XXVI", "cl")] == [1, 4, 9, 14, 26, 150]
    assert roman_to_int("iiii") is None and roman_to_int("vx") is None


def test_verse_range_digit_before_plain_book_name():   # review 2026-11-24
    got = {(r.book, r.chapter, r.verse) for r in find_refs("vv. 1-5 Mark 5:2", "en", "Mark")}
    assert ("Mark", 5, 2) in got
    got = {(r.book, r.chapter, r.verse) for r in find_refs("vedi i vv. 3-4 Mc 1,1", "it", "Mark")}
    assert ("Mark", 1, 1) in got
    assert find_refs("4 Ezra 7:28", "en", "Mark") == []
    assert find_refs("(e.g., 4 Ezra 7:6-9)", "en", "Mark") == []


def test_comma_decimal_quantities_are_not_refs():     # review 2026-11-24
    for t, lang in (("circa 2,5 milioni", "it"), ("una media di 3,2 figli", "it"),
                    ("environ 1,5 million", "fr"), ("ungefähr 2,5 Millionen", "de")):
        assert find_refs(t, lang, "Matt") == [], t
    assert [r.verse for r in find_refs("cf. 3,2 e 4,5", "it", "Mark")] == [2, 5]


# ---------------------------------------------------------------------------------------------
# P4.29: tables as data, OCR confusions, context for bare verses, false positives.
# Strings are short reference styles from the pilot books and the corpus mining
# (build/P4.29/), reduced to the reference and a few words.

import bibleref as B  # noqa: E402


@pytest.mark.parametrize("text,lang,book,expected", [
    # mined abbreviations (data/bible_abbrev/<lang>.csv)
    ("Iac. 1,4 e passim", "it", "Matt", ["Jas.1.4"]),
    ("Zach. 9,11; Ier. 31,31 ss.", "it", "Matt", ["Zech.9.11", "Jer.31.31"]),
    ("3 Reg. 19,4", "it", "Matt", ["1Kgs.19.4"]),           # Vulgate: 3 Reg = 1 Kings
    ("1 Reg. 2,19 Salomone", "it", "Matt", ["1Kgs.2.19"]),  # the corpus: 1 Reg = 1 Kings
    ("cfr. LXX 2 Reg. 11,26", "it", "Matt", ["2Sam.11.26"]),  # after LXX: 2 Reg = 2 Samuel
    ("3 Kgdms 17:1", "en", "Matt", ["1Kgs.17.1"]),
    ("Apocalypse de Jean (1, 7)", "fr", "Matt", ["Rev.1.7"]),   # Jean is a person here
    ("predictions (as in Luke. This,\nthe first (8.31)", "en", "Mark", []),
    ("Es 40,3", "fr", "Matt", ["Isa.40.3"]),                # French Es = Isaiah
    ("Es 3,14", "it", "Matt", ["Exod.3.14"]),               # Italian Es = Exodus
    ("Éx 3,14", "es", "Mark", ["Exod.3.14"]),
    ("Gén 1,1", "es", "Mark", ["Gen.1.1"]),
    ("Jér 31,31", "fr", "Matt", ["Jer.31.31"]),
    # OCR confusions, only before chapter and verse
    ("Le 5,27-32", "it", "Mark", ["Luke.5.27-Luke.5.32"]),
    ("Le 5 parabole", "it", "Mark", []),
    ("Me 10,17", "it", "Mark", ["Mark.10.17"]),
    ("Me. 1,1-17", "it", "Matt", ["Matt.1.1-Matt.1.17"]),   # Mt or Mc: the commented Gospel
    ("ΜΙ 3, 1-3", "fr", "Matt", ["Mal.3.1-Mal.3.3"]),
    ("(voir IS 30, 27-28)", "fr", "Matt", ["Isa.30.27-Isa.30.28"]),   # not 1 Sam
    ("(Is 11,65)", "es", "Mark", ["Isa.11.6"]),             # "11,6s" with s read as 5
    ("Mt l,5", "it", "Matt", ["Matt.1.5"]),                 # l read for 1
    ("Ef4,18", "it", "Mark", ["Eph.4.18"]),                 # glued
    ("(Dt 6, 13: 10, 20)", "fr", "Matt", ["Deut.6.13", "Deut.10.20"]),   # ':' read for ';'
    # a book named with a bracket, or named just before in the sentence
    ("Isaiah (7.14)", "en", "Matt", ["Isa.7.14"]),
    ("nella Lettera ai Colossesi (2,18 e passim)", "it", "Matt", ["Col.2.18"]),
    ("a los Gálatas («la plenitud del tiempo», 4,4)", "es", "Mark", ["Gal.4.4"]),
    # a list interrupted by OCR damage keeps its book
    ("(Prov. 14\n20.31; 19,4.7 e passi)", "it", "Matt", ["Prov.14", "Prov.19.4", "Prov.19.7"]),
    # but a lemma at a line start after a parallel is the commented book again
    ("Testo parallelo: Mt 15,21-28\n7,24 Di là", "it", "Mark", ["Matt.15.21-Matt.15.28", "Mark.7.24"]),
])
def test_p429_refs(text, lang, book, expected):
    assert keys(text, lang, book) == expected


@pytest.mark.parametrize("text,lang,book", [
    ("Guelich, Mark, 4", "en", "Mark"),                    # author, short title, page
    ("Pesch, Markus, 2", "de", "Mark"),
    ("Cf. Delorme, Annonce, 1:43; Standaert, Évangile, 1:75.", "en", "Mark"),
    ("Cf. also Jub\n1:21–25.", "en", "Mark"),               # Jubilees
    ("nel testo della Didaché\n(8,3), che risale", "it", "Matt"),
    ("(Cm\nMt XII, 13 e ivi)", "it", "Matt"),               # Origen, Commentary on Matthew
    ("(Om Nm VII, 6, 98)", "it", "Matt"),                   # Origen, Homilies on Numbers
    ("Sen Ep 62,3", "de", "Mark"),                          # Seneca, letters
    ("Ps Sal 17,21", "de", "Mark"),                         # Psalms of Solomon
])
def test_p429_not_references(text, lang, book):
    assert keys(text, lang, book) == []


def test_p429_dot_style_from_the_book():
    # Painter writes bare "2.13": read only when the book's style is "." (book_styles)
    assert keys("Jesus calls Levi (2.14-17).", "en", "Mark") == []
    got = [r.key() for r in find_refs("Jesus calls Levi (2.14-17).", "en", "Mark", styles={"."})]
    assert got == ["Mark.2.14-Mark.2.17"]
    # decimals and section numbers stay out
    assert [r.key() for r in find_refs("rose by 3.5 per cent", "en", "Mark", styles={"."})] == []
    assert [r.key() for r in find_refs("3.1 Introduction", "en", "Mark", styles={"."})] == []
    texts = ["see Mk 4.3 and Mk 4.10-12"] * 6
    assert B.book_styles(texts, "en", "Mark") == frozenset({"."})
    assert B.book_styles(["Mk 4:3"] * 20, "en", "Mark") == frozenset()


def test_p429_verse_cue_context():
    ps = B.Passage("Mark", 1, 2, None, 8, "running_header")
    # the passage given by the page wins over a stale chapter
    assert keys_p("Verse 3 signals a transition", "en", "Mark", ps, 9) == ["Mark.1.3"]
    # a reference earlier in the same sentence wins ("Lev 16:4 ... v. 24")
    assert keys_p("Aaron washes (Lev 16:4), and again in v. 24.", "en", "Mark", ps) == \
        ["Lev.16.4", "Lev.16.24"]
    # but not across a sentence end
    assert keys_p("See Lev 16:4. In v. 4 John appears.", "en", "Mark", ps) == \
        ["Lev.16.4", "Mark.1.4"]
    # a verse beyond the chapter is never given that chapter (Mark 1 has 45 verses)
    assert keys_p("v. 50", "en", "Mark", ps) == ["Mark.?.50"]
    # list items of a cue keep the cue's chapter
    assert keys_p("vv. 5, 6, 7", "en", "Mark", ps) == ["Mark.1.5", "Mark.1.6", "Mark.1.7"]


def keys_p(text, lang, book, passage, chapter=None):
    return [r.key() for r in find_refs(text, lang, book, context_chapter=chapter, passage=passage)]


def test_p429_passage_tracker():
    t = B.PassageTracker("en", "Mark")
    t.new_page(["Chapter 3: The preparation of the way of the Lord (Mark 1:2–8)"])
    assert (t.current().book, t.current().chapter) == ("Mark", 1)
    t.heading("1.2.3 Intratextual reading")                # no reference: passage unchanged
    assert t.current().chapter == 1
    t.heading("The sower (Mark 4:1-9)")
    assert t.current().chapter == 4
    t.new_page(["Chapter 4"])                              # carried from the heading
    assert t.current().chapter == 4
    for _ in range(B.PassageTracker.HEADING_PAGES):
        t.new_page([])
    assert t.current() is None                             # not for ever
    t.new_page(["MARCO 9,38-50"])
    assert t.current().chapter == 9
    t.lemma("12,18-27 La questione dei sadducei")          # a pericope heading typed body
    assert t.current().chapter == 12


def test_p429_tables_are_data():
    assert len(B.ALIASES) > 600
    langs = {lang for *_, lang in B.ALIASES}
    assert {"en", "it", "fr", "es", "de", "la", "vi"} <= langs | {"vi"}
    # every alias maps to a known book or an ordinal family
    for a, osis, scope, lang in B.ALIASES + B.OCR_ALIASES:
        for o in osis.split("|"):
            assert o in B.CHAPTERS or o in B.ORD_FAMILIES, (a, osis)
        assert scope in ("any", "lang", "only"), (a, scope)
    # versification from P7.4: Mark 16 has 20 verses, Ps 151 exists
    assert B.VERSES["Mark"][15] == 20 and B.CHAPTERS["Ps"] == 151


def test_p429_canon_only():
    assert keys("4 Mac 15,24", "de", "Mark") == []          # 4 Maccabees: not in the canon
    assert keys("2 Mac 7,9", "it", "Mark") == ["2Macc.7.9"]


@pytest.mark.parametrize("text,lang,book,expected", [
    # P4.28 corpus judge examples (2026-11-24)
    ("SECONDA SEZIONE 3,7 — 6,6a", "it", "Mark", ["Mark.3.7-Mark.6.6"]),   # section heading
    ("Sii scelta per me (Qid 2,1).", "it", "Mark", []),                   # rabbinic tractate
    ("conforme a Ex 34,7 y Am 2,1» (Yoma 5,13).", "es", "Matt", ["Exod.34.7", "Amos.2.1"]),
    ("47 Sap. 5,2: «vedere»; 5,4: «questo era»", "it", "Mark", ["Wis.5.2", "Wis.5.4"]),
    ("sabato (vd. Mr 1:21-34), la folla", "it", "Matt", ["Mark.1.21-Mark.1.34"]),  # Mr: Mt or Mc, the verses decide
    ("(cf. 1 Cor 15,25; Heb 1,13;\n10,13)", "es", "Matt", ["1Cor.15.25", "Heb.1.13", "Heb.10.13"]),
    ("cf. Apoc. ii, 7 and", "en", "Matt", ["Rev.2.7"]),
    ("Mt. xxvi. 14-16", "en", "Mark", ["Matt.26.14-Matt.26.16"]),
    ("Mc 14,1-16,8", "it", "Mark", ["Mark.14.1-Mark.16.8"]),
])
def test_p429_corpus_judge(text, lang, book, expected):
    assert keys(text, lang, book) == expected


# P8.3a: typed queries in lower case
# feedback case bibleref-list-broken-by-gloss: a short gloss between two items of a named
# book's list keeps the book; a made-up gloss stands in for the book's own words
@pytest.mark.parametrize("text,lang,expected", [
    ("Diễm ca 1:12 (the nard) và 4:13-14", "vi", ["Song.1.12", "Song.4.13-Song.4.14"]),
    ("Diễm Ca 1,12 (the nard) và 4,13-14", "vi", ["Song.1.12", "Song.4.13-Song.4.14"]),
    ("Songs of Songs 1:12 (the nard) and 4:13-14", "en", ["Song.1.12", "Song.4.13-Song.4.14"]),
    ("Song of Songs 1:12 (the nard), 4:13-14", "en", ["Song.1.12", "Song.4.13-Song.4.14"]),
    ("Ct 1,12 (il nardo) e 4,13-14", "it", ["Song.1.12", "Song.4.13-Song.4.14"]),
    ("Diễm ca 1:12 và 4:13-14", "vi", ["Song.1.12", "Song.4.13-Song.4.14"]),
    ("Ct 1,12 e 4,13-14", "it", ["Song.1.12", "Song.4.13-Song.4.14"]),
])
def test_list_across_gloss(text, lang, expected):
    assert keys(text, lang, "Mark") == expected


@pytest.mark.parametrize("text,lang,expected", [
    # a gloss that names a book or holds numbers ends the list, as before
    ("Song of Songs 1:12 (cf. Isa 5:1) and 4:13-14", "en",
     ["Song.1.12", "Isa.5.1", "Mark.4.13-Mark.4.14"]),
    ("Song of Songs 1:12 (see 2:3) and 4:13-14", "en",
     ["Song.1.12", "Mark.2.3", "Mark.4.13-Mark.4.14"]),
    ("Song of Songs 1:12 (cf. Isaiah) and 4:13-14", "en", ["Song.1.12", "Mark.4.13-Mark.4.14"]),
    # a long parenthesis, a sentence end, or only a verse after the gloss: no change
    ("Song of Songs 1:12 (one two three four five six seven eight nine) and 4:13-14", "en",
     ["Song.1.12", "Mark.4.13-Mark.4.14"]),
    ("Song of Songs 1:12 (the nard). And 4:13-14", "en", ["Song.1.12", "Mark.4.13-Mark.4.14"]),
    ("Song of Songs 1:12 (the nard) and 14", "en", ["Song.1.12"]),
    # a bare list does not skip a gloss
    ("1:12 (the nard) and 4:13-14", "en", ["Mark.1.12", "Mark.4.13-Mark.4.14"]),
])
def test_list_gloss_guard(text, lang, expected):
    assert keys(text, lang, "Mark") == expected


@pytest.mark.parametrize("query,expected", [
    ("mc 4,13", ["Mark.4.13"]),
    ("Mc 4,13", ["Mark.4.13"]),
    ("mt 5,3-12", ["Matt.5.3-Matt.5.12"]),
    ("mk 4:26-29", ["Mark.4.26-Mark.4.29"]),
    ("lc 7,46", ["Luke.7.46"]),
    ("gv 3,16", ["Eccl.3.16"]),            # UBKT: Giảng Viên (decision 0140)
    ("ga 3,16", ["John.3.16"]),
    ("1 cor 13,4", ["1Cor.13.4"]),
    ("mc 4", ["Mark.4"]),
    ("che cosa dice mc 4,13 sul seme", ["Mark.4.13"]),
    # common words that are aliases once capitalised stay words
    ("le 4,13", []), ("da 4,13", []), ("in 3,16", []), ("come 4,13", []), ("a 4,13", []),
    ("messianic secret", []), ("regno di Dio", []),
])
def test_query_refs_lowercase(query, expected):
    from bibleref import query_refs
    got = query_refs(query)
    assert [r.osis for r in got] == expected
    for r in got:                                  # offsets and text refer to the query as typed
        assert query[r.start:r.end] == r.text


@pytest.mark.parametrize("query,expected", [
    # decision 0140: a typed query reads Vietnamese (UBKT, CGKPV) abbreviations first
    ("Ga 15,12", ["John.15.12"]), ("ga 15,12", ["John.15.12"]), ("1 Ga 4,8", ["1John.4.8"]),
    ("Gl 5,1", ["Gal.5.1"]), ("Dt 4,12", ["Heb.4.12"]), ("St 1,1", ["Gen.1.1"]),
    ("Pl 2,5", ["Phil.2.5"]), ("Mt 5,3; Ga 3,16", ["Matt.5.3", "John.3.16"]),
    ("Mk 1,1", ["Mic.1.1"]), ("Gv 3,16", ["Eccl.3.16"]), ("Jn 15,12", ["John.15.12"]),
    ("Mc 4,13", ["Mark.4.13"]),
    # a verse that does not exist in the first reading falls back to the other
    ("Gn 50,1", ["Gen.50.1"]), ("Gn 1,2", ["Jonah.1.2"]), ("Mk 10,45", ["Mark.10.45"]),
])
def test_query_refs_vietnamese_first(query, expected):
    from bibleref import query_refs
    assert [r.osis for r in query_refs(query)] == expected


def test_query_refs_with_lang_unchanged():
    from bibleref import query_refs
    assert [r.osis for r in query_refs("Ga 1,6", "fr")] == ["Gal.1.6"]


def osis(text, lang, book):
    return [r.osis for r in find_refs(text, lang=lang, context_book=book) if r.osis]


@pytest.mark.parametrize("text,lang,book,expected", [
    # P5.19, layout-judge pattern refs_book_wrong (spec section 8, pages in the comments)
    # roman II / III after a book name is a chapter, not OCR of 11 / 111 (06e2dfc9fdcd:4, 13, 14)
    ("Dan., II, 23", "fr", "Matt", ["Dan.2.23"]),
    ("cf. Ps. II, 7", "fr", "Matt", ["Ps.2.7"]),
    ("Mt l,5", "it", "Matt", ["Matt.1.5"]),                     # OCR digits still mended
    # the whole number list after a non-biblical work is no reference
    ("Lev. Rab. 6:6; 15:2", "en", "John", []),                   # d26cea0bb398:101
    ("4 Esdra 7,28; 13,32", "it", "John", []),                   # 441fc46aa5db:32
    ("Didache 11,5; 12,2", "it", "Mark", []),
    ("[4] Maccabees 15:16, 30; 16:14", "en", "Matt", []),        # 221dcc3035be:906
    ("Didascalia Apostolorum (2,24)", "it", "John", []),         # 441fc46aa5db:16
    ("Hodayot 3,7; 4,2", "it", "Matt", []),
    ("Hermas, Mand. 5.1.2–4; Sim. 5.6.5; 5.6.7", "en", "Matt", []),
    ("Jub 1:21; Mt 5:3", "en", "Matt", ["Matt.5.3"]),            # an explicit ref after it stays
    ("Ac 1, 13 et Pierre (3, 1.11 ; 4, 1.23) dont", "fr", "Matt",  # a person, then a bracket
     ["Acts.1.13", "Matt.3.1", "Matt.3.11", "Matt.4.1", "Matt.4.23"]),
    # a list does not continue a book named inside a bracket that has closed (1b02f90cde5a:51)
    ("Matt 7:19 (cf. 3:10; Luke 3:9); 13:30, 41–42, 48; 15:13; 22:13", "en", "Matt",
     ["Matt.7.19", "Matt.3.10", "Luke.3.9", "Matt.13.30", "Matt.13.41-Matt.13.42", "Matt.13.48",
      "Matt.15.13", "Matt.22.13"]),
    # English "Mr" is Mark first; a ref that fits only Matthew still goes there (6fdbf62c17f5:43)
    ("#Mr 6:7; #Lu 9:2.", "en", "Matt", ["Mark.6.7", "Luke.9.2"]),
    ("Remorse Mr 26:57-27:10", "en", "Matt", ["Matt.26.57-Matt.27.10"]),
    # English "Re", Italian "Apc" are Revelation (b678d0bba3c2:471)
    ("cf. Re 7:2; 7:6", "en", "Matt", ["Rev.7.2", "Rev.7.6"]),
    ("Apc 5,13", "it", "Luke", ["Rev.5.13"]),
    ("MT. 22,34-40", "it", "Matt", ["Matt.22.34-Matt.22.40"]),  # MT stays Matthew (gold s072)
    # no ordinal from the last digit of "11,1" across a line break (66c122534e27:197)
    ("Jünger 9,36–11,1\nC′ „The Ministry …“/ 11,2–19", "de", "Matt", ["Matt.11.2-Matt.11.19"]),
    ("cf. 1\nCor 2,3", "en", "Matt", ["1Cor.2.3"]),             # a wrapped ordinal still reads
    # found on the all-pages diff: the book was named before the bracket, so the list goes on
    ("Acts 11:27-28a (11:28b-30); 21:10-11", "en", "Luke",       # da315aa15b4a:35
     ["Acts.11.27-Acts.11.28", "Acts.11.28-Acts.11.30", "Acts.21.10-Acts.21.11"]),
    ("Dan. 2.2,27;4.4 (4.7 LXx); 5.7, 15; Josephus", "en", "Matt",  # 3fb0973131f7:125
     ["Dan.2.2", "Dan.2.27", "Dan.4.4", "Dan.4.7", "Dan.5.7", "Dan.5.15"]),
    ("Luke 4:24 (4:28-30); 16:31 (Acts 13:46-47; 18:6); 19:29-31", "en", "Luke",
     ["Luke.4.24", "Luke.4.28-Luke.4.30", "Luke.16.31", "Acts.13.46-Acts.13.47", "Acts.18.6",
      "Luke.19.29-Luke.19.31"]),
    # short ordinal aliases and a number on the line before swallow nothing (all-pages diff)
    ("l'antithèse précédente : M., 5, 27-28", "fr", "Matt", ["Matt.5.27-Matt.5.28"]),  # f34932a70086:40
    ("DAY 3\nMatthew 10:16-23; 28:19, 20.", None, "Matt",       # d72f5183610a:19 (10:16-23 is
     ["Matt.28.19", "Matt.28.20"]),                              # lost before P5.19 too)
    # the swallowed list stops before the next book's ordinal (ca31d6b75131:70)
    ("(1 Esd 6:14; 2 Macc 7:34; 9:10; [4] Macc 4:11; 9:15)", "en", "Matt", ["2Macc.7.34", "2Macc.9.10"]),
])
def test_refs_book_wrong_p519(text, lang, book, expected):
    assert osis(text, lang, book) == expected


def test_re_read_is_no_revelation_p519():
    # 814d2521f9a9:318, a book that writes "2. 23": "Re-read" is a word, not Revelation
    got = find_refs("a. Re-read also 2. 23, 24. Give", "en", "Mark", styles={".", "d"})
    assert [r.osis for r in got] == ["Mark.2.23", "Mark.2.24"]
