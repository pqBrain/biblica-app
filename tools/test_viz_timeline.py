import csv
import json
import re

import bible_align as BA
import names as N
import pytest
import viz_timeline as T

BOOKS = BA.OT + BA.NT
PLAIN = {"Hai", "Đen", "đốc", "Hy Lạp"}        # Vietnamese words that the handbook also has as names


def tl(first: str, last: str = "") -> dict:
    return T.timeline(first.split(".")[0], T._key(first), T._key(last or first, True))


def ids(d: dict, link: str) -> set:
    return {e["id"] for e in d["events"] if e["link"] == link}


def test_every_verse_has_exactly_one_narrated_time_and_one_written_row():
    with (T.VIZ.parent / "bible_versification.csv").open(encoding="utf-8", newline="") as f:
        chapters = [(r["book"], int(r["chapter"]), int(r["max_verse"])) for r in csv.DictReader(f) if r["book"] in BOOKS]
    assert {b for b, _, _ in chapters} == set(BOOKS)
    for table in ("passages", "written"):
        rows = T.tables()[table]
        for b, c, last in chapters:
            for v in (1, last):
                k = T._key(f"{b}.{c}.{v}")
                assert sum(r["_lo"] <= k <= r["_hi"] for r in rows) == 1, (table, b, c, v)
        rows = sorted(rows, key=lambda r: r["_lo"])
        assert all(a["_hi"] < b["_lo"] for a, b in zip(rows, rows[1:]))


def test_rows_are_well_formed():
    t = T.tables()
    ev = t["events"]
    assert len({r["id"] for r in ev}) == len(ev)
    for r in ev + t["passages"] + t["written"]:
        assert (r["start"] is None) == (r["end"] is None) == (r["form"] == "")
        assert r["start"] is None or (r["start"] <= r["end"] and 0 not in (r["start"], r["end"]) and r["form"] in T.FORMS)
        assert all(s in t["sources"] for s in T._src(r))
        assert bool(r["note_en"]) == bool(r["note_vi"])
        if r["start"] is not None:
            assert T._src(r), r                     # no date without a source
        for ref in re.findall(r"\[([^\]]+)\]", r["note_en"] + r["note_vi"]):
            T._span(ref)
        assert re.findall(r"\[[^\]]+\]", r["note_en"]) == re.findall(r"\[[^\]]+\]", r["note_vi"]), r["note_en"]
    for r in t["passages"]:
        assert r["kind"] in T.KINDS and (not r["zone"] or r["zone"] in T.ZONES)
        assert r["start"] is not None or r["note_en"] or r["kind"] in ("letter", "poem")
    used = {s for r in ev + t["passages"] + t["written"] for s in T._src(r)}
    assert used == set(t["sources"])
    assert all(s["url"].startswith("https://") and s["checked"] for s in t["sources"].values())
    p = [(int(x["start"]), int(x["end"])) for x in t["periods"]]
    assert all(a[1] == b[0] for a, b in zip(p, p[1:]))


def test_no_event_in_the_time_before_the_judges():
    """Primeval history, the ancestors and the exodus get no year, only the reason why."""
    for ref in ("Gen.1.1", "Gen.12.1", "Exod.14.1", "Num.13.1"):
        d = tl(ref)
        (p,) = d["passages"]
        assert "start" not in p and p["note"] and p["zone"] and not d["events"], ref
    assert min(r["start"] for r in T.tables()["events"]) == -1208


def test_fall_of_jerusalem_and_its_echo():
    d = tl("2Kgs.25.1", "2Kgs.25.21")
    assert ids(d, "told") == {"s587"}
    e = next(e for e in d["events"] if e["id"] == "s587")
    assert (e["start"], e["end"], e["form"]) == (-587, -586, "or") and e["src"] and e["refs"][0].startswith("2Kgs.25")
    assert "s597" in ids(d, "")
    psalm = tl("Ps.137.1", "Ps.137.9")
    assert "start" not in psalm["passages"][0] and ids(psalm, "see") == {"s587"} and not ids(psalm, "")


def test_told_time_is_kept_apart_from_the_time_of_writing():
    d = tl("Mark.13.1", "Mark.13.2")
    assert d["passages"][0]["start"] == 28 and d["written"][0]["start"] == 65
    assert "temple70" in ids(d, "see") and "ministry" in ids(d, "told")
    rom = tl("Rom.8")
    assert rom["passages"][0]["kind"] == "letter" and "start" not in rom["passages"][0] and rom["written"][0]["start"] == 57


def test_deuterocanon():
    assert "rededication" in ids(tl("1Macc.4.36", "1Macc.4.61"), "told")
    assert tl("Tob.1")["passages"][0]["kind"] == "story"
    judith = tl("Jdt.1")["passages"][0]
    assert judith["kind"] == "story" and "start" not in judith and judith["note"]
    assert ids(tl("Sir.50"), "see") == {"simon2"}
    for b in BA.DEUTERO:
        assert tl(f"{b}.1")["written"][0].get("start"), b


def test_payload_is_small():
    for ref in ("Matt.2.1", "1Macc.1", "Dan.11", "Isa.7", "Acts.18"):
        assert len(json.dumps(tl(ref), ensure_ascii=False).encode()) < 15_000, ref
    whole = T.timeline("2Kgs", T._key("2Kgs.1"), T._key("2Kgs.25", True))
    assert len(whole["passages"]) == T.MAX_PASSAGES < whole["passages_total"]
    assert len(json.dumps(whole, ensure_ascii=False).encode()) < 40_000


def test_public_tables_are_plain_and_hold_no_handbook_name():
    """Names stand in braces, in English; the reader's Vietnamese comes from the handbook at run time."""
    for p in T.VIZ.glob("timeline*.tsv"):
        assert p.stat().st_size < 900_000
        rows = p.read_text(encoding="utf-8").splitlines()
        assert len({r.count("\t") for r in rows}) == 1, p.name
    if not N.available():
        return
    for table in ("periods", "events", "passages", "written"):
        for r in T.tables()[table]:
            bare = re.sub(r"\{[^}]*\}|\[[^\]]*\]", ".", " . ".join(r.get(k) or "" for k in ("title_vi", "note_vi")))
            assert not {m.text for m in N.find_in_text(bare)} - PLAIN, bare


@pytest.mark.skipif(not N.available(), reason="no data/names/ubkt-2025.tsv")
def test_every_name_mark_is_in_the_handbook():
    for table in ("periods", "events", "passages", "written"):
        for r in T.tables()[table]:
            for name, book in T.NAME.findall((r.get("title_vi") or "") + (r.get("note_vi") or "")):
                assert N.to_ubkt(T.HANDBOOK.get(name, name), book or None, columns=("english",)), name
            assert not T.NAME.search((r.get("title_en") or "") + (r.get("note_en") or ""))
    e = next(e for e in tl("2Kgs.18")["events"] if e["id"] == "s701")
    assert "{" not in e["title_vi"] and "Hezekiah" not in e["title_vi"]
    e = next(e for e in tl("2Kgs.25.22", "2Kgs.25.26")["events"] if e["id"] == "gedaliah")
    assert e["title_vi"].startswith(N.to_ubkt("Gedaliah", "Jr"))     # not his namesake
