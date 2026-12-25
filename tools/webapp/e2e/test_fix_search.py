"""The search page: late answers, "load more", grouping, errors, the tab's answer cache and the
highlighting. The search answers are faked in the browser, so no library or index is needed."""
from __future__ import annotations

import json
import re
import unicodedata
from urllib.parse import parse_qs, urlparse

import pytest


def hit(i, **kw):
    return {"chunk_id": i, "book_id": f"book{i % 3}", "path": f"x/{i % 3}.pdf", "author": f"Author{i % 3}, A.", "title": f"Title {i % 3}",
            "year": str(1900 + i), "genre": [], "lang": "en", "kind": "body", "snippet": f"passage number {i}", "pdf_page": i, "printed_page": str(i),
            "line": 1, "refs": [], **kw}


def answer(hits, q="seed", end=False, **kw):
    return {"query": q, "text_query": q, "mode": "hybrid", "ref": None, "detected": {"kind": "text"}, "n": len(hits), "hits": hits,
            "note": None, "end": end, "after": 0, "lemma": None, "elapsed_s": 0.1, "api_s": 0.1, **kw}


class Fake:
    """/api/search and /api/positions answered by `search(q)` and `positions(q)`: a dict, an int (an
    HTTP status with an HTML body, as a proxy answers) or "abort" (no network). A path in `held`
    waits until release()."""

    def __init__(self, page):
        self.page, self.calls, self.held, self.waiting = page, [], set(), []
        self.search = lambda q: answer([hit(i) for i in range(1, 21)], q.get("q", ""))
        self.positions = lambda q: {"positions": [], "elapsed_s": 0.1}
        page.route(re.compile(r"/api/(search|positions)\?"), self.handle)

    def handle(self, route):
        u = urlparse(route.request.url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        name = u.path.rsplit("/", 1)[1]
        self.calls.append((name, q))
        if name in self.held or q.get("q") in self.held or ("after" in q and "after" in self.held):
            self.waiting.append((route, name, q))
            return
        self.fulfill(route, name, q)

    def fulfill(self, route, name, q):
        a = getattr(self, name)(q)
        if a == "abort":
            route.abort("internetdisconnected")
        elif isinstance(a, int):
            route.fulfill(status=a, content_type="text/html", body="<html>gateway</html>")
        else:
            route.fulfill(status=503 if a.get("status") == "loading" else 400 if "error" in a else 200, content_type="application/json", body=json.dumps(a))

    def release(self):
        self.held.clear()
        for w in self.waiting:
            self.fulfill(*w)
        self.waiting.clear()

    def wait(self, n=1):
        for _ in range(100):
            if len(self.waiting) >= n:
                return
            self.page.wait_for_timeout(50)
        raise AssertionError(f"no request is waiting: {self.calls}")


@pytest.fixture
def pg(open_page):
    p = open_page()
    p.fake = Fake(p.page)
    return p


def first_ids(page):
    return page.eval_on_selector_all("#results .hit", "els => els.map(e => e.dataset.pdf)")


# ---------------------------------------------------------------- late answers

def test_late_answer_does_not_fill_an_emptied_search(pg):
    """A slow search, then the Library page without a query: the old answer must not appear there."""
    pg.fake.held.add("slow")
    page = pg.go("#/search?q=slow")
    pg.fake.wait()
    page.evaluate("location.hash = '#/search'")
    page.wait_for_selector("#results ul")
    pg.fake.release()
    page.wait_for_timeout(400)
    assert page.locator("#results .hit").count() == 0
    assert page.locator("#results ul").count() == 1


def test_late_positions_do_not_replace_the_list(pg):
    """By author (slow), then back to List: the authors' answer must not replace the list."""
    page = pg.go("#/search?q=seed")
    page.wait_for_selector("#results .hit")
    pg.fake.positions = lambda q: {"positions": [{**hit(99), "id": 99, "rank": 1}], "elapsed_s": 0.1}
    pg.fake.held.add("positions")
    page.select_option("#grp", "author")
    pg.fake.wait()
    page.select_option("#grp", "")
    page.wait_for_selector("#results .hit")
    pg.fake.release()
    page.wait_for_timeout(400)
    assert first_ids(page)[0] == "1"
    assert "authors" not in page.locator("#rcount").inner_text()


def test_load_more_answer_after_leaving_the_page(pg):
    """More results on their way when the user opens the Verse page: no error, nothing drawn there."""
    pg.fake.held.add("after")
    page = pg.go("#/search?q=seed")
    page.wait_for_selector("#more-b")
    page.evaluate("document.querySelector('#more-b')?.scrollIntoView()")
    pg.fake.wait()
    page.evaluate("location.hash = '#/verse'")
    page.wait_for_selector("#ws.ws-verse")
    pg.fake.release()
    page.wait_for_timeout(400)          # open_page fails the test on an uncaught error


@pytest.mark.parametrize("group", ["", "&group=author"])
def test_the_models_still_load_when_the_user_leaves(pg, group):
    """The server asks to try again in a moment; meanwhile the user opens the Verse page: no error there."""
    loading = {"status": "loading", "retry_after_s": 0.5, "error": "the search models are still loading"}
    if group:
        pg.fake.positions = lambda q: loading
    else:
        pg.fake.search = lambda q: loading
    page = pg.go("#/search?q=seed" + group)
    page.wait_for_selector("#results .spinner")
    page.wait_for_timeout(300)
    page.evaluate("location.hash = '#/verse'")
    page.wait_for_selector("#ws.ws-verse")
    n = len(pg.fake.calls)
    page.wait_for_timeout(2300)
    assert len(pg.fake.calls) == n
    pg.errors[:] = [e for e in pg.errors if "503" not in e]      # the browser's own line for the 503


# ---------------------------------------------------------------- load more

def more(q):
    n0 = len((q.get("after") or "").split(",")) if q.get("after") else 0
    return answer([hit(i) for i in range(n0 + 1, n0 + 21)], q.get("q", ""), end=n0 >= 40)


def test_load_more_keeps_the_chosen_sort_and_group(pg):
    """Newest first and By book are chosen on the page; the next page of results keeps them."""
    pg.fake.search = more
    pg.fake.held.add("after")
    page = pg.go("#/search?q=seed")
    page.wait_for_selector("#results .hit")
    page.select_option("#srt", "new")
    page.select_option("#grp", "book")
    assert page.locator("#results .group").count() == 3
    page.evaluate("document.querySelector('#more').scrollIntoView()")
    pg.fake.wait()
    pg.fake.release()
    page.locator("#results .hit").nth(39).wait_for()
    assert page.locator("#results .group").count() == 3
    years = page.eval_on_selector_all("#results .group:first-child .hit", "els => els.map(e => +e.dataset.pdf)")
    assert years == sorted(years, reverse=True)


def test_load_more_failure_is_not_the_end_of_the_results(pg):
    """The network fails on the next page: the list says so and offers to try again."""
    fail = {"on": True}
    pg.fake.search = lambda q: 502 if q.get("after") and fail["on"] else more(q)
    page = pg.go("#/search?q=seed")
    page.wait_for_selector("#results .hit")
    page.evaluate("document.querySelector('#more').scrollIntoView()")
    page.wait_for_selector("#more .err")
    assert "End of the results" not in page.locator("#results").inner_text()
    n = len(pg.fake.calls)
    page.wait_for_timeout(500)
    assert len(pg.fake.calls) == n              # it does not hammer a server that is down
    fail["on"] = False
    page.click("#more-b")
    page.locator("#results .hit").nth(39).wait_for()
    pg.errors.clear()                           # the browser's own line for the 502


# ---------------------------------------------------------------- errors, empty queries

@pytest.mark.parametrize("bad", ["abort", 502])
def test_a_failed_search_says_so_and_offers_to_try_again(pg, bad):
    """No network, or a proxy's error page: words the user can read, in Vietnamese, and a button."""
    state = {"a": bad}
    pg.fake.search = lambda q: state["a"] if state["a"] else more(q)
    pg.page.add_init_script("localStorage.setItem('biblica.chat.lang', '\"vi\"')")
    page = pg.go("#/search?q=seed")
    page.wait_for_selector("#results .err")
    text = page.locator("#results .err").inner_text()
    assert "Không kết nối được" in text and "Failed to fetch" not in text, text
    state["a"] = None
    page.click("#results .err button")
    page.wait_for_selector("#results .hit")
    pg.errors.clear()                           # the browser's own line for the failed request


def test_a_query_of_spaces_is_no_query(pg):
    pg.fake.search = lambda q: {"error": "empty query"} if not q.get("q", "").strip() else more(q)
    page = pg.go("#/search")
    page.fill("#q", "   ")
    page.press("#q", "Enter")
    page.wait_for_timeout(300)
    assert page.locator("#results .err").count() == 0
    assert pg.fake.calls == []


def test_no_place_ticked_means_the_default_places(pg):
    """Every "Search in" box unticked searches the default places: no chip that says "nothing"."""
    page = pg.go("#/search?q=seed")
    page.wait_for_selector("#results .hit")
    page.click("#fbtn")
    for w in ("body", "footnote", "scripture", "heading"):
        page.uncheck(f"#fpop input[name=where][value={w}]")
    page.click("#fapply")
    page.wait_for_selector("#results .hit")
    assert "where" not in page.evaluate("location.hash")
    assert page.locator(".fchip").count() == 0


# ---------------------------------------------------------------- grouping

def test_by_verse_is_in_bible_order_and_passages_without_reference_come_last(pg):
    refs = [["Mark.4.3"], [], ["Gen.1.1"], ["Mark.4.1"], [], ["1Cor.13.4"], ["Isa.6.9"], ["Matt.13.3"]]
    pg.fake.search = lambda q: answer([hit(i + 1, refs=r) for i, r in enumerate(refs)], end=True)
    page = pg.go("#/search?q=seed&group=verse")
    page.wait_for_selector("#results .group")
    heads = page.eval_on_selector_all("#results .group-h", "els => els.map(e => (e.querySelector('a') || { textContent: '-' }).textContent)")
    assert heads == ["St 1,1", "Is 6,9", "Mt 13,3", "Mc 4,1", "Mc 4,3", "1 Cr 13,4", "-"]


def test_by_author_keeps_the_filters_of_the_search(pg):
    page = pg.go("#/search?q=seed&group=author&xauthor=Marcus&xbook=b1&author=Gundry&genre=study&year_from=1990&year_to=2000&lang=en")
    page.wait_for_selector("#results .empty:not(:has(.spinner))")
    q = next(q for n, q in pg.fake.calls if n == "positions")
    assert {k: q.get(k) for k in ("xauthor", "xbook", "author", "genre", "year_from", "year_to", "lang")} == {
        "xauthor": "Marcus", "xbook": "b1", "author": "Gundry", "genre": "study", "year_from": "1990", "year_to": "2000", "lang": "en"}


# ---------------------------------------------------------------- the citations of a book

def test_citations_are_asked_again_after_a_failure(pg):
    """The network failed when the Book section was opened: opening it again loads the citations."""
    state = {"ok": False}
    pg.page.route(re.compile(r"/api/citations\?"), lambda r: r.fulfill(
        status=200, content_type="application/json", body='{"citing_books": [], "works": []}') if state["ok"] else r.abort())
    page = pg.go("#/search")
    url = page.evaluate("() => performance.getEntriesByType('resource').map(e => e.name).find(n => n.includes('/citations.js'))")
    page.evaluate("() => { const d = document.createElement('div'); d.id = 'citebox'; d.dataset.book = 'b1'; document.body.append(d); }")
    load = "async u => { await (await import(u)).loadCitations(); return document.querySelector('#citebox').innerText; }"
    assert "could not be reached" in page.evaluate(load, url)
    state["ok"] = True
    assert "No library book cites this one yet" in page.evaluate(load, url)
    pg.errors.clear()                           # the browser's own lines for the failed requests


# ---------------------------------------------------------------- the tab's answer cache

def test_new_data_drops_the_answers_kept_in_the_tab(pg):
    """The library got new books: a reload must search again, not show the old answer."""
    ver = {"v": "d1"}

    def status(route):
        r = route.fetch()
        route.fulfill(response=r, json={**r.json(), "data_version": ver["v"]})
    pg.page.route("**/api/status", status)
    page = pg.go("#/search?q=seed")
    page.wait_for_selector("#results .hit")
    page.reload()
    page.wait_for_selector("#results .hit")
    assert len(pg.fake.calls) == 1              # same data: the tab's answer
    ver["v"] = "d2"
    page.reload()
    page.wait_for_selector("#results .hit")
    assert len(pg.fake.calls) == 2


# ---------------------------------------------------------------- highlighting

@pytest.mark.parametrize("text,query,marked", [
    ("𝔓45 reads the seed here", "seed", ["seed"]),                    # a papyrus siglum is two UTF-16 units
    ("ΛΟΓΟΣ and λόγος", "λόγος", ["ΛΟΓΟΣ", "λόγος"]),                  # final sigma
    ("nơi này nói về hạt giống", "nói về hạt giống", ["hạt", "giống"]),   # "nói" is a stop word
    ("Đức tin", "duc tin", ["Đức", "tin"]),
    (unicodedata.normalize("NFD", "một hạt giống nhỏ"), "hạt giống", [unicodedata.normalize("NFD", w) for w in ("hạt", "giống")]),
    ("the word מֶלֶךְ here", "מלך", ["מֶלֶךְ"]),                          # Hebrew points
])
def test_highlight(pg, text, query, marked):
    page = pg.go("#/search")
    url = page.evaluate("() => performance.getEntriesByType('resource').map(e => e.name).find(n => n.includes('/text.js'))")
    out = page.evaluate("async ([u, t, q]) => (await import(u)).highlight(t, q)", [url, text, query])
    assert re.findall(r"<mark>(.*?)</mark>", out) == marked, out
    assert re.sub(r"</?mark>", "", out) == text
