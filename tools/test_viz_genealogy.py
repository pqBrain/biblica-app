import re
from pathlib import Path

import pytest

import names as N
import viz_genealogy as G
import visual as V

VIZ = Path(__file__).resolve().parents[1] / "data" / "viz"


def gen(book, a, z):
    return G.genealogy(book, V._key(book, *a), V._key(book, *z))


def test_two_fathers_of_joseph_are_both_given():
    r = gen("Matt", (1, 16), (1, 16))
    joseph = r["people"]["joseph_1715"]
    assert joseph["fa"] == [["jacob_683", "Matt.1.16"], ["heli_1484", "Luke.3.23"]]
    assert joseph["stop"] and r["lines"]["open"]
    assert {"jacob_683", "heli_1484"} <= set(r["people"])


def test_what_the_texts_do_not_say_is_not_drawn():
    r = gen("Mark", (6, 3), (6, 3))
    assert "fa" not in r["people"]["mary_1938"]                    # Heli is a reading of Luke
    assert "fa" not in r["people"]["james_719"] and r["people"]["james_719"]["bro"] == ["jesus_905"]
    assert [c for c, _ in r["people"]["mary_1938"]["ch"]] == ["jesus_905"]
    assert any("brothers of Jesus" in n["text"] for n in r["notes"])


def test_matthew_beside_luke():
    rows = gen("Luke", (3, 23), (3, 38))["lines"]["rows"]
    by = {r[1] or r[4]: r for r in rows}
    assert by["david_994"][0] == "same" and by["shealtiel_2456"][0] == "name"
    assert by["solomon_2762"][4] == "nathan_2152" and by["solomon_2762"][0] == "differ"
    assert len([r for r in rows if r[1]]) == 41 and len([r for r in rows if r[4]]) == 77  # from God to Jesus


def test_family_and_ancestors():
    r = gen("1Sam", (16, 13), (16, 13))
    david = r["people"]["david_994"]
    assert david["up"] == "jesse_903" and "solomon_2762" in [c for c, _ in david["ch"]]
    at, line = "david_994", []
    while at := r["people"][at].get("up"):
        line.append(at)
    assert "abraham_58" in line and line[-1] == "god_1324"
    assert not r["lines"]["open"]


def test_every_id_the_page_needs_is_there():
    for book, a, z in (("Matt", (1, 1), (1, 25)), ("Gen", (36, 1), (36, 43)), ("1Chr", (1, 0), (9, 999))):
        r = gen(book, a, z)
        need = set(r["named"]) | set(r["alone"])
        for p in r["named"]:
            x = r["people"][p]
            need |= {q for k in ("fa", "mo", "ch") for q, _ in x.get(k, [])} | set(x.get("sp", []) + x.get("bro", []))
        for x in r["people"].values():
            need |= {q for q, _ in x.get("alt", [])}
        if r["lines"]:
            need |= {row[i] for row in r["lines"]["rows"] for i in (1, 3, 4) if row[i]}
        assert need <= set(r["people"])
        assert len(r["named"]) <= G.MAX_PEOPLE


def test_nothing_in_the_deuterocanon():
    assert gen("Tob", (1, 0), (14, 999))["named"] == []


def test_data_files_are_small_and_carry_no_handbook_name():
    files = [*VIZ.glob("genealogy-*.tsv"), VIZ / "people_names.tsv"]
    assert files and all(p.stat().st_size < 900_000 for p in files)
    for line in (VIZ / "people_names.tsv").read_text(encoding="utf-8").splitlines():
        assert re.fullmatch(r"[a-z0-9_-]+\tubkt\.\d+\t(verse|chapter|name|hand)", line)


@pytest.mark.skipif(not N.available(), reason="no handbook table")
def test_vietnamese_names_come_from_the_handbook_table():
    people = gen("Matt", (1, 1), (1, 17))["people"]
    assert people["jesus_905"]["vi"] == "Giêsu" and people["joseph_1715"]["vi"] == "Giuse"
    ids = {e.id for e in N.load().entries}
    assert all(line.split("\t")[1] in ids for line in (VIZ / "people_names.tsv").read_text(encoding="utf-8").splitlines())


def test_english_names_without_the_table(monkeypatch):
    monkeypatch.setattr(N, "table_path", lambda: None)
    people = gen("Matt", (1, 16), (1, 16))["people"]
    assert people["joseph_1715"]["en"] == "Joseph" and "vi" not in people["joseph_1715"]
