"""The parallel Bible chapter (P8.36): verse numbering maps and the rows of a chapter."""
from __future__ import annotations

import sqlite3

import pytest

import bible_align as A


@pytest.mark.parametrize("scheme,verse,original", [
    ("kjv", ("Ps", 51, 1), ("Ps", 51, 3)),          # two title verses in the Hebrew
    ("kjv", ("Mal", 4, 1), ("Mal", 3, 19)),
    ("kjv", ("Joel", 2, 28), ("Joel", 3, 1)),
    ("kjv", ("Rom", 14, 24), ("Rom", 16, 25)),      # the doxology in the Byzantine place
    ("lxx", ("Ps", 50, 3), ("Ps", 51, 3)),
    ("lxx", ("Ps", 9, 22), ("Ps", 10, 1)),
    ("vulgate", ("Ps", 113, 9), ("Ps", 115, 1)),
    ("vulgate", ("Ps", 115, 1), ("Ps", 116, 10)),   # eBible restarts the psalm at 1
    ("vulgate", ("Ps", 147, 1), ("Ps", 147, 12)),
    ("vulgate", ("Mark", 9, 1), ("Mark", 9, 2)),
    ("leningrad", ("Ps", 51, 3), ("Ps", 51, 3)),
    (None, ("Mark", 4, 26), ("Mark", 4, 26)),
])
def test_canon(scheme, verse, original):
    assert A.canon(scheme, *verse) == original


def test_canon_greek_daniel():
    assert A.canon("vulgate", "Dan", 3, 24, True) == ("PrAzar", 1, 1)
    assert A.canon("vulgate", "Dan", 3, 91, True) == ("Dan", 3, 24)
    assert A.canon("kjv", "Dan", 3, 24) == ("Dan", 3, 24)
    assert A.canon("kjv", "Dan", 13, 5) == ("Sus", 1, 5)


def test_names_cover_the_catholic_canon():
    assert len(A.OT + A.NT) == 73 and all(b in A.names() for b in A.OT + A.NT)
    assert A.names()["Mark"] == "Marcô"


@pytest.fixture()
def db(tmp_path):
    p = tmp_path / "verses.sqlite"
    c = sqlite3.connect(p)
    c.executescript("""
      create table texts (text_id text primary key, short text, title text, lang text,
        versification text, licence text, attribution text);
      create table verses (text_id text, osis text, book text, chapter int, verse int, part text,
        ord int, text text, primary key (text_id, osis));""")
    texts = {
        "wlc": ("hbo", "leningrad", [("Ps", 51, v, f"h{v}") for v in (1, 2, 3, 4)] + [("Ps", 52, 1, "h52")]),
        "vulgate_clementine": ("la", "vulgate", [("Ps", 50, v, f"l{v}") for v in (1, 2, 3, 4)]),
        "kjv": ("en", "kjv", [("Ps", 50, 1, "other"), ("Ps", 51, 1, "e1"), ("Ps", 51, 2, "e2")]
                + [("Matt", 17, v, f"m{v}") for v in (20, 21, 22)]),
        "sblgnt": ("grc", "nrsv", [("Matt", 17, v, f"g{v}") for v in (20, 22)]),
    }
    for t, (lang, vs, rows) in texts.items():
        c.execute("insert into texts values (?,?,?,?,?,?,?)", (t, t.upper(), t, lang, vs, "public-domain", None))
        for i, (b, ch, v, x) in enumerate(rows):
            c.execute("insert into verses values (?,?,?,?,?,?,?,?)", (t, f"{b}.{ch}.{v}", b, ch, v, "", i, x))
    c.commit()
    c.close()
    return p


def cells(r):
    return [{t: [x["text"] for x in v] for t, v in row["cells"].items()} for row in r["rows"]]


def test_chapter_aligns_a_psalm(db):
    r = A.chapter(db, "Ps", 51, ["wlc", "vulgate_clementine", "kjv"])
    assert (r["anchor"], r["book"], r["chapter"]) == ("wlc", "Ps", 51)
    assert cells(r) == [
        {"wlc": ["h1"], "vulgate_clementine": ["l1"]}, {"wlc": ["h2"], "vulgate_clementine": ["l2"]},
        {"wlc": ["h3"], "vulgate_clementine": ["l3"], "kjv": ["e1"]},
        {"wlc": ["h4"], "vulgate_clementine": ["l4"], "kjv": ["e2"]}]
    assert r["prev"] is None and r["next"] == ("Ps", 52)


def test_changing_the_first_column_keeps_the_psalm(db):
    r = A.chapter(db, "Ps", 50, ["wlc", "vulgate_clementine"], "vulgate_clementine")
    assert (r["anchor"], r["chapter"]) == ("wlc", 51)
    assert A.chapter(db, "Ps", 51, ["vulgate_clementine"], "wlc")["chapter"] == 50


def test_a_verse_the_first_text_lacks_is_kept_in_place(db):
    r = A.chapter(db, "Matt", 17, ["sblgnt", "kjv"])
    assert cells(r) == [{"sblgnt": ["g20"], "kjv": ["m20"]}, {"kjv": ["m21"]}, {"sblgnt": ["g22"], "kjv": ["m22"]}]


def test_missing_text_unknown_text_and_defaults(db):
    r = A.chapter(db, "Matt", 17, ["wlc", "kjv"])
    assert r["anchor"] == "kjv" and r["missing"] == ["wlc"]
    assert "error" in A.chapter(db, "Matt", 17, ["nope"])
    assert [v["version"] for v in A.chapter(db, "Matt", 17)["versions"]] == ["sblgnt", "kjv"]
    assert A.chapter(db, "Gen", 1, ["wlc"])["status"] == "not_found"
