"""The Reader (reader.js, pdfview.js, report.js): the page on screen, the page in the toolbar, the
page cited and the page reported are the same one, whatever the network's timing.

The book answers (/api/read, /api/pages, /api/cite, page images) are made up here through route
interception, so these tests need no library and can hold one answer back while another arrives.
Two PDF books of 41 pages: in `aaa` the printed page is pdf + 8, in `bbb` it is pdf + 100.
"""
from __future__ import annotations

import json
import struct
import time
import zlib
from urllib.parse import parse_qs, urlparse

import pytest



def png(w, h):
    """A blank grey image of this size."""
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + part(b"IDAT", zlib.compress((b"\0" + b"\xee" * w) * h)) + part(b"IEND", b""))


# the module the page itself runs: its address carries the release
READER_MODULE = "import(performance.getEntriesByType('resource').map(x => x.name).find(x => /\\/pdfview\\.js/.test(x)))"
PNG = png(20, 30)
SHIFT = {"aaa": 8, "bbb": 100}
N = 41


class Books:
    """The fake book API of one page; `hold(test)` keeps matching requests until `release()`."""

    def __init__(self, page):
        self.page, self.test, self.held, self.fail = page, None, [], None
        self.pdf_state, self.has_pdf, self.printed, self.reports, self.asked = {"state": "local"}, True, {}, [], []
        self.long, self.image = False, lambda pdf: PNG
        page.route("**/api/*", self.handle)
        page.route("**/api/*?*", self.handle)

    def hold(self, test):
        self.test = test

    def release(self):
        self.test, held, self.held = None, self.held, []
        for r in held:
            self.handle(r)

    def label(self, book, pdf):
        return self.printed.get(pdf, str(pdf + SHIFT[book]))

    def handle(self, route):
        u = urlparse(route.request.url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        name, book = u.path.split("/")[-1], q.get("book")
        if name not in ("read", "pages", "cite", "pdf_state", "page.png", "report"):
            return route.fallback()
        self.asked.append((name, q))
        if self.test and self.test(name, q):
            self.held.append(route)
            return None
        if self.fail and self.fail(name, q):
            return route.fulfill(status=200, content_type="application/json", body="cut off")   # no console error, unlike a 500
        if name == "page.png":
            return route.fulfill(status=200, content_type="image/png", body=self.image(int(q["pdf"])))
        if name == "report":
            self.reports.append(json.loads(route.request.post_data))
            out = {"ok": True, "saved_to": "x"}
        elif name == "pdf_state":
            out = self.pdf_state
        elif name == "pages":
            out = {"book": book, "has_pdf": self.has_pdf, "pages": [[i, self.label(book, i), 400, 600] for i in range(1, N + 1)]}
        elif name == "cite":
            out = {"short": f"{book}, {q.get('printed')}", "printed_page": q.get("printed"),
                   "note": "edition not in the catalog: short form from the front matter only"}
        else:
            pdf = int(q.get("pdf") or 0) or (int(q["printed"]) - SHIFT[book] if q.get("printed") else 3)
            if not 1 <= pdf <= N:
                return route.fulfill(status=400, content_type="application/json", body='{"error": "not in this book"}')
            words = f"Text of {book} page {pdf}. " + "\n\n".join(f"Paragraph {i}." for i in range(80 if self.long else 1))
            meta = {"book_id": book, "author": "Rossi", "title": book, "year": "2001", "lang": "it", "has_pdf": self.has_pdf}
            out = {"meta": meta, "book": meta, "quality": {"source": "text_layer"}, "first_pdf": 1, "last_pdf": N, "n_pages": N,
                   "prev": pdf - 1 or None, "next": pdf + 1 if pdf < N else None,
                   "pages": [{"pdf_page": pdf, "printed_page": self.label(book, pdf), "flags": [], "markdown": words}],
                   "geometry": {"width": 400, "height": 600, "rotation": 0},
                   "blocks": [{"id": f"b{pdf}", "type": "body", "bbox": [40, 40, 360, 90], "text": words, "refs": []}],
                   "hl_blocks": [f"b{pdf}"] if q.get("hl") else []}
        return route.fulfill(status=200, content_type="application/json", body=json.dumps(out))


@pytest.fixture
def reader(open_page):
    def make(hash_="#/read?book=aaa&pdf=5", viewport=None, setup=None):
        p = open_page(viewport)
        b = Books(p.page)
        if setup:
            setup(b)
        p.go(hash_)
        p.page.wait_for_selector("#b-close")
        return p.page, b
    return make


def shown(page):
    """(pdf page, printed page) in the toolbar."""
    return page.evaluate("[document.querySelector('#jpdf').value, document.querySelector('#jp').value]")


def until(page, js, s=6.0):
    """Wait until this expression is true (wait_for_function needs an eval the page's CSP refuses)."""
    end = time.time() + s
    while not page.evaluate(js):
        assert time.time() < end, js
        page.wait_for_timeout(50)


def settle(page, ms=900):
    page.wait_for_timeout(ms)


def on_screen(page, pdf):
    """How much of this page's height is inside the strip, 0 to 1."""
    return page.evaluate("""n => { const s = document.querySelector('#strip').getBoundingClientRect(), r = document.querySelector('#pg-' + n).getBoundingClientRect();
        return Math.max(0, Math.min(s.bottom, r.bottom) - Math.max(s.top, r.top)) / r.height; }""", pdf)


# ---------------------------------------------------------------- answers that arrive late

def test_late_citation_of_the_page_before_does_not_replace_the_one_on_screen(reader):
    page, b = reader()
    settle(page)
    b.hold(lambda name, q: name == "cite" and q.get("pdf") == "6")
    page.click("#next")
    settle(page)
    page.click("#next")
    until(page, "document.querySelector('#c-full')?.textContent === 'aaa, 15'")
    assert b.held
    b.release()
    settle(page, 400)
    assert shown(page) == ["7", "15"]
    assert page.text_content("#c-full") == "aaa, 15"


def test_citation_is_not_offered_for_the_page_before_while_the_new_one_loads(reader):
    page, b = reader()
    until(page, "document.querySelector('#c-full')?.textContent === 'aaa, 13'")
    b.hold(lambda name, q: name in ("read", "cite") and q.get("pdf") == "6")
    page.click("#next")
    settle(page)
    assert shown(page) == ["6", "14"]
    assert page.locator("#cp-full").count() == 0, "the Copy button still copies page 13"
    b.release()
    until(page, "document.querySelector('#c-full')?.textContent === 'aaa, 14'")


def test_a_page_whose_answer_fails_does_not_keep_the_citation_or_text_of_another(reader):
    page, b = reader(setup=lambda b: setattr(b, "fail", lambda name, q: name == "read" and q.get("pdf") == "6"))
    page.click('[data-mode="text"]')
    page.click("#next")
    settle(page)
    assert "aaa, 13" not in page.text_content("#cite")
    assert page.locator("#text .spinner").count() == 0, "Loading... for ever"
    b.fail = None
    page.click("#text [data-again]")
    until(page, "document.querySelector('#text').textContent.includes('Text of aaa page 6.')")
    until(page, "document.querySelector('#c-full')?.textContent === 'aaa, 14'")


def test_late_page_of_the_book_before_is_not_shown_in_the_next_book(reader):
    page, b = reader()
    settle(page)
    b.hold(lambda name, q: name == "read" and q.get("book") == "aaa" and q.get("pdf") == "6")
    page.click("#next")
    settle(page, 500)
    assert b.held
    page.evaluate("location.hash = '#/read?book=bbb&pdf=5'")
    until(page, "document.querySelector('.rd-title i')?.textContent === 'bbb'")
    b.release()
    settle(page, 300)
    page.click("#next")
    settle(page)
    assert shown(page) == ["6", "106"]
    page.click('[data-mode="text"]')
    assert "Text of bbb page 6." in page.text_content("#text")
    assert page.text_content("#c-full") == "bbb, 106"


def test_keys_pressed_while_the_next_book_opens_do_not_write_the_old_page_in_its_link(reader):
    page, b = reader()
    page.click('[data-mode="text"]')
    settle(page, 400)
    b.hold(lambda name, q: name == "read" and q.get("book") == "bbb")
    page.evaluate("document.activeElement.blur(); location.hash = '#/read?book=bbb&pdf=20'")
    settle(page, 300)
    page.keyboard.press("ArrowRight")
    settle(page, 200)
    assert "at=" not in page.url
    b.release()
    until(page, "document.querySelector('.rd-title i')?.textContent === 'bbb'")
    assert shown(page) == ["20", "120"]


def test_the_strip_still_moving_does_not_write_its_page_in_the_link_of_the_next_book(reader):
    page, _ = reader()
    settle(page)
    url = page.evaluate("async () => { const v = await " + READER_MODULE + """;
        location.hash = '#/read?book=bbb&pdf=20'; v.setCurrent(9); return location.hash; }""")
    assert url == "#/read?book=bbb&pdf=20"
    until(page, "document.querySelector('.rd-title i')?.textContent === 'bbb'")
    assert shown(page) == ["20", "120"]


def test_going_back_to_a_book_before_the_other_one_opened_draws_it_once(reader):
    page, b = reader()
    settle(page)
    b.hold(lambda name, q: name == "read" and q.get("pdf") in ("20", "30"))
    for h in ("aaa&pdf=20", "bbb&pdf=30", "aaa&pdf=20"):
        page.evaluate("h => { location.hash = '#/read?book=' + h; }", h)
        settle(page, 200)
    first, b.held = b.held[0], b.held[1:]
    keep, b.test = b.test, None
    b.handle(first)
    settle(page, 400)
    b.test = keep
    turned = page.locator("#jpdf").count()              # drawn from the first answer: the reader reads on
    if turned:
        page.click("#next")
        settle(page)
    b.release()
    until(page, "!!document.querySelector('#jpdf')")
    settle(page, 500)
    assert page.text_content(".rd-title i") == "aaa"
    assert shown(page)[0] == ("21" if turned else "20"), "the second answer threw the reader back"


def test_a_page_above_that_changes_height_does_not_move_the_page_on_screen(reader):
    # Safari has no scroll anchoring: said to the page, and switched off in this browser
    def sizes_unknown(b):
        b.page.add_init_script("const f = CSS.supports.bind(CSS); CSS.supports = (...a) => a[0] === 'overflow-anchor' ? false : f(...a);"
                               "addEventListener('DOMContentLoaded', () => { const s = new CSSStyleSheet(); s.replaceSync('* { overflow-anchor: none !important }'); document.adoptedStyleSheets = [s]; });")
        b.image = lambda pdf: png(30, 20) if pdf < 10 else PNG
    page, _ = reader("#/read?book=aaa&pdf=10", setup=sizes_unknown)
    settle(page, 1500)
    assert shown(page) == ["10", "18"]
    assert on_screen(page, 10) > 0.7                    # its top is at the top of the pane


# ---------------------------------------------------------------- turning and jumping

def test_three_fast_clicks_turn_three_pages(reader):
    page, _ = reader()
    settle(page)
    page.evaluate("for (let i = 0; i < 3; i++) document.querySelector('#next').click()")
    settle(page, 1500)
    assert shown(page) == ["8", "16"]
    page.focus("#strip")
    for _i in range(4):
        page.keyboard.press("ArrowLeft")
    settle(page, 1500)
    assert shown(page) == ["4", "12"]
    assert on_screen(page, 4) > 0.5


def test_after_a_jump_and_a_scroll_the_page_does_not_jump_back(reader):
    page, _ = reader()
    page.click("#jp")
    page.fill("#jp", "20")
    page.keyboard.press("Enter")
    settle(page, 400)
    assert shown(page) == ["12", "20"]
    page.evaluate("document.querySelector('#strip').scrollTop = document.querySelector('#pg-18').offsetTop")
    settle(page, 500)
    assert shown(page) == ["18", "26"], "the toolbar names another page than the one on screen"
    page.click(".rd-title")
    settle(page, 500)
    assert shown(page) == ["18", "26"]
    assert on_screen(page, 18) > 0.5


def test_page_boxes_left_empty_or_wrong_name_the_page_on_screen_again(reader):
    page, _ = reader()
    for sel, v in (("#jpdf", ""), ("#jpdf", "0"), ("#jp", ""), ("#jp", "9999")):
        page.fill(sel, v)
        page.click(".rd-title")
        settle(page, 150)
        assert shown(page) == ["5", "13"], (sel, v)


def test_printed_page_inside_a_two_page_scan(reader):
    page, _ = reader(setup=lambda b: b.printed.update({12: "246-247", 13: "248–249"}))
    for v, pdf in (("247", "12"), ("248", "13"), ("249", "13")):
        page.fill("#jp", v)
        page.keyboard.press("Enter")
        settle(page, 300)
        assert shown(page)[0] == pdf, v


def test_last_page_stays_the_page_on_screen_when_several_fit(reader):
    page, _ = reader(viewport={"width": 1100, "height": 1300})
    for _i in range(5):
        page.click("#zout")
    page.fill("#jpdf", "41")
    page.keyboard.press("Enter")
    settle(page)
    assert shown(page) == ["41", "49"]
    assert "at=41" in page.url
    page.click("#prev")
    settle(page, 1300)
    assert shown(page) == ["40", "48"]
    page.click("#next")
    settle(page, 1300)
    assert shown(page) == ["41", "49"]
    page.evaluate("document.querySelector('#strip').scrollTop = 0")          # and scrolling still tells the page
    settle(page, 1300)
    assert shown(page)[0] == "1"


def test_text_view_reaches_the_last_page_when_the_pdf_shows_two(reader):
    page, _ = reader("#/read?book=aaa&pdf=39")
    page.click("#b-spread")
    page.click('[data-mode="text"]')
    for _i in range(2):
        page.click("#next", timeout=3000)
        settle(page, 400)
    assert shown(page) == ["41", "49"]
    assert page.is_disabled("#next")


def test_text_view_starts_each_page_at_its_top(reader):
    page, _ = reader(setup=lambda b: setattr(b, "long", True))
    page.click('[data-mode="text"]')
    page.click("#next")
    settle(page)
    page.evaluate("document.querySelector('.rd-tv').scrollTop = 900")
    page.click("#prev")                          # page 5 is known: drawn at once
    settle(page)
    assert "page 5." in page.text_content("#text")
    assert page.evaluate("document.querySelector('.rd-tv').scrollTop") == 0


def test_clicking_the_open_passage_again_goes_back_to_it(reader):
    page, _ = reader()
    settle(page)
    page.evaluate("document.querySelector('#strip').scrollTop = document.querySelector('#pg-18').offsetTop")
    settle(page, 400)
    assert "at=18" in page.url
    page.evaluate("location.hash = '#/read?book=aaa&pdf=5'")
    settle(page, 600)
    assert shown(page) == ["5", "13"]


# ---------------------------------------------------------------- zoom and width

def test_zoom_in_keeps_the_page(reader):
    page, _ = reader()
    settle(page)
    # page 9 just above the line that tells the page on screen
    page.evaluate("""() => { const s = document.querySelector('#strip'), e = document.querySelector('#pg-9');
        s.scrollTop += e.getBoundingClientRect().top - s.getBoundingClientRect().top - s.clientHeight / 3 + 6; }""")
    settle(page, 400)
    assert shown(page)[0] == "9"
    for _i in range(4):
        page.click("#zin")
    settle(page, 400)
    assert shown(page)[0] == "9"


def test_a_pane_that_changes_width_keeps_the_place_in_the_page(reader):
    page, _ = reader()
    settle(page)
    frac = """() => { const s = document.querySelector('#strip').getBoundingClientRect(), r = document.querySelector('#pg-9').getBoundingClientRect(); return (s.top - r.top) / r.height; }"""
    page.evaluate("""() => { const s = document.querySelector('#strip'), e = document.querySelector('#pg-9');
        s.scrollTop += e.getBoundingClientRect().top - s.getBoundingClientRect().top + e.clientHeight * 0.6; }""")
    settle(page, 400)
    was = page.evaluate(frac)
    assert was > 0.5
    page.set_viewport_size({"width": 1100, "height": 900})
    settle(page, 600)
    assert abs(page.evaluate(frac) - was) < 0.05
    assert shown(page)[0] == "9"


# ---------------------------------------------------------------- the passage, the modes, closing

def test_the_passage_is_still_outlined_after_reading_many_pages(reader):
    page, _ = reader("#/read?book=aaa&pdf=5&hl=Text+of+aaa+page")
    page.wait_for_selector("#pg-5 .bb.hl", state="attached")
    page.evaluate("async () => { const v = await " + READER_MODULE + """;
        for (let i = 6; i <= 41; i++) { v.READER.cur = i; await v.pageInfo(i); } }""")
    page.click("#b-hl")
    settle(page)
    page.wait_for_selector("#pg-5 .bb.hl", state="attached", timeout=3000)


def test_a_book_without_its_pdf_does_not_turn_the_next_book_to_text(reader):
    page, b = reader(setup=lambda b: setattr(b, "pdf_state", {"state": "none", "reason": "not found"}))
    page.wait_for_selector("#rd.mtext")
    b.pdf_state = {"state": "local"}
    page.evaluate("location.hash = '#/read?book=bbb&pdf=20'")
    until(page, "document.querySelector('.rd-title i')?.textContent === 'bbb'")
    settle(page, 300)
    assert page.locator("#rd.mtext").count() == 0
    page.click("#next")
    settle(page)
    assert shown(page) == ["21", "121"]
    assert on_screen(page, 21) > 0.5


def test_a_link_by_line_shows_the_pdf_of_a_book_that_has_one(reader):
    page, _ = reader("#/read?book=aaa&line=30")
    assert page.locator("#strip").count() == 1
    assert shown(page) == ["3", "11"]


def test_a_page_past_the_end_goes_to_the_last_page_of_a_text_book(reader):
    page, _ = reader(setup=lambda b: setattr(b, "has_pdf", False))
    page.fill("#jump", "9999")
    page.keyboard.press("Enter")
    until(page, "document.querySelector('#jump')?.value === '41'")


def test_closing_the_book_in_the_verse_workspace_stays_on_the_verse(reader):
    page, _ = reader("#/verse?ref=Mark.4.26&book=aaa&pdf=5")
    page.click("#b-close")
    settle(page, 300)
    assert page.evaluate("location.hash") == "#/verse?ref=Mark.4.26"


def test_the_note_under_a_citation_is_in_the_language_of_the_page(reader):
    page, _ = reader(setup=lambda b: b.page.add_init_script("localStorage.setItem('biblica.chat.lang', '\"vi\"')"))
    until(page, "!!document.querySelector('#c-full')")
    assert "edition not in the catalog" not in page.text_content("#cite")


# ---------------------------------------------------------------- error reports

def test_a_report_names_the_page_it_was_opened_on(reader):
    page, b = reader()
    settle(page)
    page.evaluate("document.querySelector('#showblocks').click()")
    page.click("#pg-5 .bb")
    page.evaluate("document.querySelector('#rp-open').click()")
    assert "Text of aaa page 5." in page.text_content("#rp-sel")
    page.evaluate("document.querySelector('#strip').scrollTop = document.querySelector('#pg-9').offsetTop")
    settle(page)
    page.evaluate("document.querySelector('#rp-send').click()")
    settle(page, 300)
    r = b.reports[0]
    assert (r["pdf_page"], r["printed_page"], r["block_id"]) == (5, "13", "b5")
    assert r["selected"].startswith("Text of aaa page 5.")


def test_words_selected_while_the_report_form_is_open_are_reported(reader):
    page, books = reader("#/read?book=aaa&pdf=5")
    page.evaluate("() => document.querySelector('#rd .rd-body').classList.add('mtext')")
    page.evaluate("async () => { const m = await " + READER_MODULE + "; m.setMode('text'); }")
    until(page, "() => /page 5/.test(document.querySelector('#text').textContent)")
    page.evaluate("async () => { const r = await import(performance.getEntriesByType('resource').map(x => x.name).find(x => /\\/report\\.js/.test(x))); r.REPORT.open(); }")
    page.evaluate("""() => { const w = document.createTreeWalker(document.querySelector('#text'), NodeFilter.SHOW_TEXT);
        let n; while ((n = w.nextNode()) && !/Text of/.test(n.textContent)) {}
        const g = document.createRange(); g.setStart(n, 0); g.setEnd(n, 4);
        getSelection().removeAllRanges(); getSelection().addRange(g);
        document.querySelector('#text').dispatchEvent(new MouseEvent('mouseup', {bubbles: true})); }""")
    until(page, "() => document.querySelector('#rp-sel').textContent === 'Text'")
    page.evaluate("() => document.querySelector('#rp-form').requestSubmit()")
    until(page, "() => document.querySelector('#rp-form').hidden")
    assert books.reports[0]["selected"] == "Text"
