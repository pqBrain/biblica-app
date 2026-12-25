import re

import names as N
import pytest
import visual as V


def test_flight_into_egypt():
    r = V.visual("Matt", (2, 13), (2, 15))
    assert "Egypt" in [p["en"] for p in r["places"]]
    assert any(x["to"].startswith("Hos.11.1") for x in r["xrefs"]["items"])
    assert not r["deutero"]


def test_parallels_of_the_storm():
    r = V.visual("Mark", (4, 35), (4, 41))
    (p,) = r["parallels"]
    assert p["title_vi"] == "Dẹp yên bão tố" and p["Matt"] and p["Luke"] and not p["John"]


def test_deuterocanon_and_non_gospel():
    r = V.visual("Tob", (1, 0), (1, 999))
    assert r["deutero"] and r["parallels"] == [] and r["xrefs"]["total"] == 0


def test_axis_and_map():
    assert len(V.books()) == 73 and all(n for _, n in V.books())
    m = V.map_data()
    assert m["land"] and m["lakes"] and m["rivers"]
    assert "error" in V.visual("Nope", (1, 1), (1, 1))


need_table = pytest.mark.skipif(not N.available(), reason="no data/names/ubkt-2025.tsv")


@need_table
def test_vietnamese_place_names():
    names = {p["en"]: p["name"] for p in V.visual("Matt", (2, 1), (2, 23))["places"]}
    assert names["Judea"] == "Giuđê"
    mark = {p["en"]: p["name"] for p in V.visual("Mark", (1, 1), (11, 33))["places"]}
    assert mark["Mount of Olives"] == "Núi Ôliu"


@need_table
def test_every_place_name_id_is_in_the_handbook():
    lines = (V.VIZ / "place_names.tsv").read_text(encoding="utf-8").splitlines()
    assert len(V._place_names()) == len(lines)
    assert set(V._place_names()) <= {p[0] for p in V._places()}


def test_directions_are_not_places():
    assert "East" not in [p["en"] for p in V.visual("Matt", (2, 1), (2, 23))["places"]]


def test_the_public_file_holds_ids_not_names():
    for line in (V.VIZ / "place_names.tsv").read_text(encoding="utf-8").splitlines():
        assert re.fullmatch(r"ubkt\.\d+a?(\+ubkt\.\d+a?)*", line.split("\t")[2]), line


def test_without_the_handbook_the_source_names_stay(monkeypatch):
    monkeypatch.setattr(N, "load", lambda path=None: N._load(""))
    V._place_names.cache_clear()
    try:
        assert V._place_names() == {}
        assert "Judea" in [p["name"] for p in V.visual("Matt", (2, 1), (2, 23))["places"]]
    finally:
        V._place_names.cache_clear()
