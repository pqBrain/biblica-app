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
    assert {k.split("@")[0] for k in V._place_names()} <= {p[0] for p in V._places()}
    firsts = {f"{p[0]}@{V._osis(p[5][0])}" for p in V._places()}
    assert {k for k in V._place_names() if "@" in k} <= firsts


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


def test_each_view_lists_what_it_can_show():
    places = V.catalogue("map")["places"]
    assert len(places) > 1000
    # the page opens a place by its name and first verse: two places of one name stay apart
    assert len({(p["en"], p["verses"][0]) for p in places}) == len(places)
    people = V.catalogue("gen")["people"]
    assert len(people) > 1000 and "god_1324" not in [p[0] for p in people]
    assert len(V.catalogue("time")["timeline"]["events"]) > 50
    assert len(V.catalogue("par")["parallels"]) == 117
    whole = V.catalogue("xref")
    assert len(whole["books"]) == 73 and whole["total"] > 340_000 and len(whole["arcs"]) % 3 == 0
    assert "error" in V.catalogue("nothing")


def test_one_person_of_the_list():
    g = V.person("david_994")["genealogy"]
    assert g["named"] == ["david_994"] and g["people"]["david_994"]["ch"]
    assert "error" in V.person("nobody")


def test_the_references_between_two_books():
    d = V.xref_pair("Matt", "Hos")
    assert [2, 15, 11, 1] in [x[:4] for x in d["links"]] and not d["deutero"]
    none = V.xref_pair("Tob", "Matt")
    assert none["links"] == [] and none["deutero"] == ["Tob"] and len(none["books"][0][1]) == 14
    assert "error" in V.xref_pair("Matt", "Nope")


def test_references_follow_the_originals_numbering():
    # Matt 27,46 quotes Ps 22,1 (English) = Tv 22,2
    assert any(x[:4] == [27, 46, 22, 2] for x in V.xref_pair("Matt", "Ps")["links"])


@need_table
def test_one_source_name_for_two_places():
    names = {(p["en"], p["verses"][0]): p["name"] for p in V.catalogue("map")["places"]}
    assert names["Aroer", "Num.32.34"] == names["Aroer", "Josh.13.25"] == "Arôer"
    assert names["Ophel", "2Chr.27.3"] == "Ôphel" and names["Pontus", "Acts.2.9"] == "Pontô"
    # a passage labels the place as the list does, wherever in its verses the passage sits
    assert {p["en"]: p["name"] for p in V.visual("Judg", (11, 33), (11, 33))["places"]}["Aroer"] == "Arôer"


def test_daniel_typed_the_catholic_way():
    assert V.catholic_daniel("Đn 3,91-97", (3, 91), (3, 97)) == ((3, 24), (3, 30))
    assert V.catholic_daniel("Đn 3,20-95", (3, 20), (3, 95)) == ((3, 20), (3, 28))
    assert V.catholic_daniel("Đn 3", (3, 0), (3, 999)) == ((3, 0), (3, 999))
    assert V.catholic_daniel("Đn 3,25", (3, 25), (3, 25)) is None
    assert V.catholic_daniel("Dan.3.24", (3, 24), (3, 24)) == ((3, 24), (3, 24))


def test_pauls_journeys_are_in_the_order_of_acts():
    ways = {j["id"]: j for j in V.catalogue("way")["journeys"]}
    assert list(ways) == ["first", "second", "third", "rome"]
    first = [s["en"] for s in ways["first"]["stops"]]
    assert first[:4] == ["Antioch (Syria)", "Seleucia", "Salamis", "Paphos"] and first[-1] == "Antioch (Syria)"
    assert all(j["legs"] and j["stops"] for j in ways.values())
    assert ways["rome"]["stops"][-1]["en"] == "Rome"


def test_the_profile_of_a_person_and_of_a_place():
    d = V.profile("person", "david_994")
    assert len(d["verses"]) > 500 and "Matt.1.1" in d["verses"]
    assert "Jerusalem" in [p[0] for p in d["places"]] and "david_994" not in [p[0] for p in d["people"]]
    place = V.profile("place", "Bethlehem@Gen.35.19")
    assert "Matt.2.1" in place["verses"] and "david_994" in [p[0] for p in place["people"]]
    assert V.profile("person", "nobody")["verses"] == []


def test_events_have_titles_verses_and_known_places():
    events = V.catalogue("event")["events"]
    titles = [line.split("\t")[0] for line in (V.VIZ / "events_vi.tsv").read_text(encoding="utf-8").splitlines()
              if not line.startswith("#")]
    assert [e["id"] for e in events] == titles
    assert all(e["refs"] and e["vi"] and "{" not in e["vi"] for e in events)
    week = [e for e in events if e["s"] == "passion"]
    assert week[0]["en"] == "Triumphal Entry" and week[-1]["en"] == "Resurrection and Ascension"
    moses = next(e for e in events if e["en"] == "Death of Moses")
    assert moses["refs"] == ["Deut.34.1-Deut.34.12"]
    assert any(p["en"] == "Jerusalem" and p["key"].startswith("Jerusalem@") for e in week for p in e["places"])


def test_namesakes_tell_people_of_one_name_apart():
    people = V.G.namesakes("St. Joseph")
    assert len(people) > 2 and people[0]["id"] != people[1]["id"]
    assert any(p.get("father", {}).get("en") == "Jacob" for p in people)
    assert any(p["en"] == "John the Baptist" for p in V.G.namesakes("John"))
    assert V.G.namesakes("Moses") == [] and V.G.namesakes("what did Joseph do") == []
    assert V.G.namesakes("man") == V.G.namesakes("son") == V.G.namesakes("daughter") == []
    assert len(V.G.namesakes("Đức Mary")) == len(V.G.namesakes("Mary")) > 1
    jesus = next(p for p in V.G.namesakes("Jesus") if p["id"] == V.G.JESUS)
    assert "father" not in jesus and jesus["mother"]["en"] == "Mary"


def test_a_passage_names_its_events_and_journey_and_the_holy_spirit_has_no_profile():
    d = V.visual("Matt", (2, 1), (2, 12))
    events = {e["id"]: e for e in V.catalogue("event")["events"]}
    assert [events[i]["en"] for i in d["events"]] == ["Wise Men Visit Herod", "Wise Men Visit Jesus"] and d["journey"] == ""
    assert V.visual("Acts", (13, 1), (13, 12))["journey"] == "first"
    known = {p[0] for p in V.G.catalogue()}
    assert all(p[0] in known or p[:2] == ["", "Holy Spirit"] for e in events.values() for p in e["people"])


def test_the_family_tree_is_one_line_to_jesus_with_every_branch_under_it():
    t = V.catalogue("tree")
    trunk, matthew, luke, end = (t["spine"][k] for k in ("trunk", "matthew", "luke", "end"))
    assert t["people"][trunk[0][0]][0] == "Adam" and end[-1][0] == "jesus_905" and end[-1][3] == "mary_1938"
    spine = [r[0] for r in trunk + matthew + luke + end]
    assert len(spine) == len(set(spine))
    below = [c for kids in t["kids"].values() for c in kids]
    assert len(below) == len(set(below)) and not set(below) & set(spine)
    assert set(t["people"]) >= set(spine) | set(below)


def test_place_photos_are_free_ones_of_wikimedia_with_a_credit():
    known = {f"{p['en']}@{p['verses'][0]}" for p in V.catalogue("map")["places"]}
    photos = V.catalogue("photos")["photos"]
    assert len(photos) > 200 and set(photos) <= known
    for small, large, author, license, _ in photos.values():
        assert small.startswith("https://upload.wikimedia.org/") and large.startswith("https://upload.wikimedia.org/")
        assert author and license.split("-")[0] in ("CC", "PD", "FAL", "OGL", "attribution")
