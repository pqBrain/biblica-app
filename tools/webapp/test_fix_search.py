"""GET /api/search and /api/positions: the "Search in" filter goes on down the ranking until the page
is full, nothing is lost at the end of the list, and By author obeys the filters of the search.
A small library with fake embeddings (test_reload.py); no model, no book text.

Run: uv run --with pytest --with numpy --with sqlite-vec pytest tools/webapp/test_fix_search.py
"""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_reload import M, W, call, data, serve, srv  # noqa: E402, F401  (fixtures)


@pytest.fixture
def ranked(monkeypatch, srv):  # noqa: F811
    """/api/search over a made-up ranking of `n` chunks; every tenth one is a footnote."""
    base, box = srv[1], {"n": 200, "calls": 0}
    path = next(iter(M._by_rel()))

    def tool_search(query, mode="hybrid", k=10, ref=None, exclude_ids=None, **kw):
        box["calls"] += 1
        out = set(exclude_ids or [])
        ids = [i for i in range(1, box["n"] + 1) if i not in out][:k]
        return {"mode": mode, "elapsed_s": 0.0, "hits": [{"path": path, "line": i, "chunk_id": i} for i in ids]}
    monkeypatch.setattr(M, "tool_search", tool_search)
    monkeypatch.setattr(W, "block_kind", lambda lines, line: "footnote" if line % 10 == 0 else "body")
    monkeypatch.setattr(W, "looks_like_index", lambda t: False)
    monkeypatch.setattr(W, "hit_refs", lambda *a: [])

    def search(**q):
        code, body = call(base + "/api/search?" + urlencode({"q": "seme", **q}))
        assert code == 200, body
        return [h["chunk_id"] for h in body["hits"]], body["end"]
    return box, search


def test_footnotes_only_goes_down_the_ranking(ranked):
    box, search = ranked
    ids, end = search(where="footnote", k=10)
    assert ids == [10, 20, 30, 40, 50, 60, 70, 80, 90, 100] and end is False
    more, end = search(where="footnote", k=10, after=",".join(map(str, ids)))
    assert more[:3] == [110, 120, 130] and not set(more) & set(ids)


def test_a_place_that_is_not_there_does_not_search_for_ever(ranked):
    box, search = ranked
    box["n"] = 5000
    ids, _ = search(where="scripture", k=50)
    assert ids == [] and box["calls"] <= 4


def test_the_last_passages_are_not_lost(ranked):
    """28 passages in all, 20 a page: the first page is not the end of the list."""
    box, search = ranked
    box["n"] = 28
    ids, end = search(k=20)
    assert len(ids) == 20 and end is False
    more, end = search(k=20, after=",".join(map(str, ids)))
    assert more == list(range(21, 29)) and end is True


def test_without_an_index_nothing_comes_twice(ranked, monkeypatch):
    box, search = ranked
    find = M.tool_search
    monkeypatch.setattr(M, "tool_search", lambda *a, **kw: {**(r := find(*a, **kw)), "hits": [{**h, "chunk_id": None} for h in r["hits"]]})
    search(where="footnote", k=10)
    assert box["calls"] == 1


def test_the_usual_search_asks_once(ranked):
    box, search = ranked
    assert len(search(k=20)[0]) == 20 and box["calls"] == 1


@pytest.mark.parametrize("flt,want", [
    ({}, {"aaaaaaaaaaaa", "bbbbbbbbbbbb"}),
    ({"xauthor": "Rossi"}, {"bbbbbbbbbbbb"}),
    ({"xbook": "bbbbbbbbbbbb,zzz"}, {"aaaaaaaaaaaa"}),
    ({"author": "Smith"}, {"bbbbbbbbbbbb"}),
    ({"year_from": "2005"}, {"bbbbbbbbbbbb"}),
    ({"year_to": "2005"}, {"aaaaaaaaaaaa"}),
    ({"genre": "no such genre"}, set()),
])
def test_positions_obey_the_filters_of_the_search(srv, flt, want):  # noqa: F811
    code, body = call(srv[1] + "/api/positions?" + urlencode({"claim": "discepoli pescatori Egypt exodus", **flt}))
    assert code == 200, body
    assert {p["book_id"] for p in body["positions"]} == want


# ---------------------------------------------------------------- the query as typed or pasted

@pytest.mark.parametrize("q", ["“tìm khắp nơi”", "«tìm khắp nơi»", '"tìm khắp nơi"'])
def test_curly_quotes_are_an_exact_phrase(q):
    """Phones write “…” for "…": the page says "Exact phrase" for them too."""
    assert W.detect(q)["kind"] == "phrase"


def test_accents_written_apart_find_the_same(srv, monkeypatch):  # noqa: F811
    """Text copied on a Mac or from a PDF has its accents as characters of their own."""
    seen = []
    monkeypatch.setattr(M, "tool_search", lambda q, **kw: seen.append(q) or {"mode": "rg", "hits": []})
    monkeypatch.setattr(M, "tool_positions", lambda q, **kw: seen.append(q) or {"positions": []})
    apart = unicodedata.normalize("NFD", "hạt giống")
    assert call(srv[1] + "/api/search?" + urlencode({"q": apart}))[0] == 200
    assert call(srv[1] + "/api/positions?" + urlencode({"claim": apart}))[0] == 200
    assert seen == ["hạt giống", "hạt giống"]


def test_a_slow_filtered_search_shows_what_it_has(ranked, monkeypatch):
    """Four rounds took 5 to 15 s on the server: past WHERE_SECONDS a short page is shown as it is,
    "load more" goes on from there, and only an empty page is searched further."""
    box, search = ranked
    monkeypatch.setattr(W, "WHERE_SECONDS", 0)
    ids, end = search(where="footnote", k=10)
    assert ids == [10, 20, 30, 40, 50] and end is False and box["calls"] == 1
    more, _ = search(where="footnote", k=10, after=",".join(map(str, ids)))
    assert more and not set(more) & set(ids)
