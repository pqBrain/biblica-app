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
