# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "playwright>=1.49"]
# ///
"""End-to-end journeys of the Biblica web UI (P8.3j).

    tools/webapp/e2e/run.sh                      # starts a test server from this checkout
    E2E_BASE=http://127.0.0.1:8771 tools/webapp/e2e/run.sh   # an already running server

Each test opens a fresh browser context (empty localStorage and sessionStorage) and fails on
any console error. The chat tests use the fake CLI (fake_claude.py).
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from urllib.parse import quote

import pytest
from conftest import DESKTOP, PHONE, menu
from playwright.sync_api import expect

BOOK = "bed0d911bd2d"          # Geddert, Mark: the fake chat's citation, pdf 99 = p. 98


def need_library(server):
    if not server["library"]:
        pytest.skip("needs the library and index (build/, the book folders)")


def ready(page, p):
    page.wait_for_selector("#side-status .dot.ok" if p.library else "#side-status .dot", state="attached")


def search(page, q):
    page.fill("#q", q)
    page.press("#q", "Enter")
    page.wait_for_selector("#results .hit", timeout=60000)


def no_hscroll(page):
    w = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
    assert w[0] <= w[1], f"horizontal scroll: {w}"


# ---------------------------------------------------------------- search

def test_search_ref_text_greek(open_page, server):
    need_library(server)
    p = open_page()
    page = p.go()
    search(page, "mc 4,13")
    expect(page.locator("#detect")).to_contain_text("Mc 4,13")
    expect(page.locator("#detect a[href^='#/verse?ref=']")).to_have_count(1)
    assert page.locator("#results .hit").count() >= 5
    p.shot("search-ref")
    search(page, "messianic secret")
    expect(page.locator("#results .hit mark").first).to_be_visible()
    search(page, "αὐτομάτη")
    expect(page.locator("#detect")).to_contain_text("Greek")
    expect(page.locator("#detect")).to_contain_text("all forms of")
    assert "q=" in page.url


def test_filters_popup_badge(open_page, server):
    need_library(server)
    p = open_page()
    page = p.go()
    search(page, "messianic secret")
    expect(page.locator("#fbtn .badge")).to_have_count(0)
    page.click("#fbtn")
    expect(page.locator("#fpop")).to_be_visible()
    p.shot("filters-popup")
    page.select_option("#fpop select[name=lang]", "it")
    page.click("#fapply")
    page.wait_for_url(re.compile(r"lang=it"))
    page.wait_for_selector("#results .hit, #results .empty", timeout=60000)
    expect(page.locator("#fpop")).to_be_hidden()
    expect(page.locator("#fbtn .badge")).to_have_text("1")
    expect(page.locator(".fchip")).to_have_count(1)
    page.click(".fchip [data-unf=lang]")
    page.wait_for_url(lambda u: "lang=" not in u)
    expect(page.locator("#fbtn .badge")).to_have_count(0)
    # Escape and Cancel close the popup without searching
    page.click("#fbtn")
    page.keyboard.press("Escape")
    expect(page.locator("#fpop")).to_be_hidden()


# ---------------------------------------------------------------- reader (middle PDF pane)

def open_first(page):
    page.locator("#results .hit .hit-s").first.click()
    page.wait_for_url(re.compile(r"book="))
    page.wait_for_selector("#strip .pg[data-state=on] img", timeout=60000)


def test_open_result_in_pdf_pane(open_page, server):
    need_library(server)
    p = open_page()
    page = p.go()
    search(page, "mc 4,13")
    open_first(page)
    expect(page.locator("#results .hit.on")).to_have_count(1)
    expect(page.locator("#strip .bb.hl").first).to_be_visible(timeout=30000)
    p.shot("reader-open")
    pdf0 = int(page.input_value("#jpdf"))
    page.click("#next")
    expect(page.locator("#jpdf")).to_have_value(str(pdf0 + 1), timeout=10000)
    page.wait_for_url(re.compile(rf"at={pdf0 + 1}"))
    page.click("#prev")
    expect(page.locator("#jpdf")).to_have_value(str(pdf0), timeout=10000)
    # keyboard: right arrow, then jump to a printed page
    page.locator("#strip").click(position={"x": 5, "y": 5})
    page.keyboard.press("ArrowRight")
    expect(page.locator("#jpdf")).to_have_value(str(pdf0 + 1), timeout=10000)
    printed = page.input_value("#jp")
    page.fill("#jpdf", str(pdf0 + 5))
    page.press("#jpdf", "Enter")
    page.locator("#jpdf").dispatch_event("change")
    expect(page.locator("#jpdf")).to_have_value(str(pdf0 + 5), timeout=10000)
    if printed.isdigit():
        page.fill("#jp", printed)
        page.press("#jp", "Enter")
        expect(page.locator("#jpdf")).to_have_value(str(pdf0 + 1), timeout=10000)
    # zoom
    expect(page.locator("#zfit")).to_have_text("100%")
    page.click("#zin")
    expect(page.locator("#zfit")).to_have_text("110%")
    page.click("#zout")
    page.click("#zout")
    expect(page.locator("#zfit")).to_have_text("90%")
    page.click("#zfit")
    expect(page.locator("#zfit")).to_have_text("100%")
    # two-page view, remembered
    page.click("#b-spread")
    expect(page.locator("#strip")).to_have_class(re.compile(r"\bspread\b"))
    assert page.locator("#rows .prow.sp").count() > 1
    page.wait_for_selector("#strip .pg[data-state=on] img")
    p.shot("reader-spread")
    page.reload()
    page.wait_for_selector("#strip .pg[data-state=on] img", timeout=60000)
    expect(page.locator("#strip")).to_have_class(re.compile(r"\bspread\b"))
    page.click("#b-spread")
    expect(page.locator("#strip")).not_to_have_class(re.compile(r"\bspread\b"))
    # focus mode: only the book; Esc leaves it
    page.click("#rd [data-tg=focus]")
    expect(page.locator("#shell")).to_have_class(re.compile(r"\bfocus\b"))
    expect(page.locator(".ws-res")).to_be_hidden()
    page.locator("#strip").click(position={"x": 5, "y": 5})
    page.keyboard.press("Escape")
    expect(page.locator("#shell")).not_to_have_class(re.compile(r"\bfocus\b"))
    # page tools drawer
    page.click(".rd-more summary")
    page.click("[data-sec-open=cite]")
    expect(page.locator("#raside")).to_have_class(re.compile(r"\bopen\b"))
    expect(page.locator("#cite #c-full")).to_be_visible(timeout=15000)
    page.click("#rclose")
    expect(page.locator("#raside")).not_to_have_class(re.compile(r"\bopen\b"))


def test_back_forward_keep_results_and_scroll(open_page, server):
    need_library(server)
    p = open_page()
    page = p.go()
    calls = []
    page.on("request", lambda r: "/api/search" in r.url and calls.append(r.url))
    page.goto(p.base + "/#/search?q=" + quote("regno di Dio") + "&k=50")
    page.wait_for_selector("#results .hit", timeout=60000)
    n = page.locator("#results .hit").count()
    page.evaluate("document.getElementById('res-sc').scrollTop = 1500")
    page.wait_for_timeout(400)
    y0 = page.evaluate("document.getElementById('res-sc').scrollTop")
    assert y0 > 500
    # open a result (the book in the middle), then Back: same results, same scroll
    page.locator("#results .hit .hit-s").nth(6).click()
    page.wait_for_url(re.compile(r"book="))
    page.go_back()
    page.wait_for_url(lambda u: "book=" not in u)
    assert page.locator("#results .hit").count() == n
    # leave the workspace, then Back: the results come from the tab cache, scrolled
    page.click("[data-nav=verse]")
    page.wait_for_selector("#vf")
    page.go_back()
    page.wait_for_selector("#results .hit")
    assert page.locator("#results .hit").count() == n
    page.wait_for_timeout(300)
    y1 = page.evaluate("document.getElementById('res-sc').scrollTop")
    assert abs(y1 - y0) < 40, (y0, y1)
    page.go_forward()
    page.wait_for_selector("#vf")
    page.reload()
    page.go_back()
    page.wait_for_selector("#results .hit")
    searches = [c for c in calls if "after=" not in c]
    assert len(searches) == 1, searches


# ---------------------------------------------------------------- verse workspace

def test_verse_compare_positions(open_page, server):
    need_library(server)
    p = open_page()
    page = p.go("#/verse?ref=" + quote("Mc 4,26-29"))
    page.wait_for_selector(".bt-grid", timeout=60000)
    expect(page.locator("#vtitle")).to_have_text(re.compile(r"Mc 4,26"))
    page.wait_for_selector(".vbook")
    p.shot("verse")
    # word study
    page.locator(".bt-grid .gk .w").nth(3).click()
    expect(page.locator("#wstudy .ws")).to_be_visible()
    page.wait_for_selector("#wstudy #ws-close", timeout=60000)
    page.click("#ws-close")
    # compare two books
    boxes = page.locator("[data-cmp]")
    boxes.nth(0).check()
    boxes.nth(1).check()
    expect(page.locator("#cmp-tab")).to_contain_text("2")
    page.click("#cmp-tab")
    page.wait_for_selector(".cmp-col", timeout=60000)
    expect(page.locator(".cmp-col")).to_have_count(2)
    assert "cmp=" in page.url and "tab=compare" in page.url
    p.shot("compare")
    # P8.3s: Positions is a view of the Library: one passage per author on the passage
    page.click("[data-pos-link]")
    expect(page).to_have_url(re.compile(r"#/search\?.*group=author"))
    page.fill("#q", "Mc 4,26-29 the seed grows by itself")
    page.press("#q", "Enter")
    page.wait_for_selector("#results .hit", timeout=90000)
    assert page.locator("#results .hit").count() >= 3
    expect(page.locator("#rcount")).to_contain_text(re.compile("authors|tác giả"))


# ---------------------------------------------------------------- Biblica AI panel

def need_fake(server):
    if not server["fake_chat"]:
        pytest.skip("the chat tests need the fake CLI (no E2E_BASE)")


def ask(page, text):
    page.fill("#chat-input", text)
    page.press("#chat-input", "Enter")


def test_assets_versioned(open_page):
    """Cloudflare keeps .js and .css a year: every asset and module import carries ?v=, the same
    version everywhere (one instance of each module)."""
    p = open_page()
    page = p.go()
    urls = page.evaluate("performance.getEntriesByType('resource').map(e => e.name)"
                         ".filter(u => /\\.(js|css)(\\?|$)/.test(u) && u.startsWith(location.origin))")
    mods = [u for u in urls if u.endswith(".js") or ".js?" in u]
    assert len(mods) >= 20, urls
    bad = [u for u in urls if "?v=" not in u]
    assert not bad, bad
    assert len({u.split("?v=")[1] for u in urls}) == 1, urls
    assert len({u.split("?")[0] for u in mods}) == len(mods), "a module loaded twice"


def test_chat_panel_show_hide_persist(open_page):
    p = open_page()
    page = p.go()
    expect(page.locator("#chat-root")).to_be_visible()
    expect(page.locator("#shell")).to_have_class(re.compile(r"\bchat-on\b"))
    rail = page.locator(".rail-chat")                    # P8.3t: the folded pane's rail
    expect(rail).to_be_hidden()
    expect(page.locator("#panes")).to_be_hidden()
    page.click("#chat-hide")
    expect(page.locator("#shell")).not_to_have_class(re.compile(r"\bchat-on\b"))
    expect(rail).to_be_visible()
    page.reload()
    ready(page, p)
    expect(page.locator("#shell")).not_to_have_class(re.compile(r"\bchat-on\b"))
    rail.click()                                         # P8.3t: the rail brings it back
    expect(page.locator("#chat-root")).to_be_visible()
    # the same panel on the verse page
    page.fill("#chat-input", "draft kept")
    page.click("[data-nav=verse]")
    page.wait_for_selector("#vf")
    expect(page.locator("#chat-input")).to_have_value("draft kept")


def test_chat_turn_and_citation_opens_pdf(open_page, server):
    need_fake(server)
    need_library(server)
    p = open_page()
    page = p.go()
    ask(page, "What is the secret of the kingdom in Mk 4,13?")
    expect(page.locator(".msg.asst .cite-chip")).to_have_count(1, timeout=30000)
    expect(page.locator(".msg.asst .md")).to_contain_text("segreto")
    expect(page.locator(".msg.asst [data-copy]")).to_be_visible(timeout=15000)
    expect(page.locator(".msg.asst .msg-steps")).to_contain_text("1")
    p.shot("chat-answer")
    page.click(".cite-chip")
    page.wait_for_url(re.compile(rf"book={BOOK}"))
    page.wait_for_selector("#strip .pg[data-state=on] img", timeout=60000)
    expect(page.locator("#jp")).to_have_value("98")
    # the conversation stays across a reload
    page.reload()
    ready(page, p)
    expect(page.locator(".msg.asst .cite-chip")).to_have_count(1)
    # P8.3q, P8.3s: on the Verse workspace a chip opens the page in the Reader beside the verse
    # (the one reader of every page); the panel has no preview of its own and stays open
    page.click("[data-nav=verse]")
    page.wait_for_selector("#vf")
    page.click(".cite-chip")
    page.wait_for_url(re.compile(rf"#/verse\?.*book={BOOK}"))
    page.wait_for_selector("#strip .pg[data-state=on] img", timeout=60000)
    expect(page.locator("#rd .rd-title")).to_contain_text("Geddert")
    expect(page.locator("#chat-root")).to_be_visible()
    expect(page.locator("#chat-preview")).to_have_count(0)


def test_chat_answer_after_a_long_lock(open_page, server):
    """P8.48: the phone was locked for longer than the page used to wait, then the stream was dead."""
    need_fake(server)
    p = open_page()
    page = p.go()

    def cut(route):
        resp = route.fetch()
        page.evaluate("() => { const n = Date.now; Date.now = () => n() + 3600e3; }")     # an hour later
        route.fulfill(response=resp, body=b"\n\n".join(resp.body().split(b"\n\n")[:3]) + b"\n\n")
        page.unroute("**/api/chat", cut)
    page.route("**/api/chat", cut)
    ask(page, "slow question one")
    expect(page.locator(".msg.asst [data-copy]")).to_be_visible(timeout=60000)
    expect(page.locator(".msg.asst .msg-err")).to_have_count(0)
    # an answer an older page gave up on: fetched from the server at the next visit
    page.evaluate("""() => { const k = 'biblica.chat.v1', s = JSON.parse(localStorage.getItem(k)), a = s.messages.at(-1);
        Object.assign(a, { error: 'Fetch is aborted', done: false, text: '' }); localStorage.setItem(k, JSON.stringify(s)); }""")
    page.reload()
    expect(page.locator(".msg.asst .md")).to_contain_text("segreto del regno", timeout=15000)
    expect(page.locator(".msg.asst .msg-err")).to_have_count(0)


def test_chat_reconnect_after_dropped_stream(open_page, server):
    need_fake(server)
    p = open_page()
    page = p.go()
    streams = []
    page.on("request", lambda r: "/api/chat/stream" in r.url and streams.append(r.url))

    def cut(route):
        # the first answer's stream ends after its first events, as if the connection dropped
        resp = route.fetch()
        body = resp.body().split(b"\n\n")
        route.fulfill(response=resp, body=b"\n\n".join(body[:3]) + b"\n\n")
        page.unroute("**/api/chat", cut)
    page.route("**/api/chat", cut)
    ask(page, "slow question one")
    expect(page.locator(".msg.asst [data-copy]")).to_be_visible(timeout=60000)
    expect(page.locator(".msg.asst .md")).to_contain_text("segreto del regno")
    expect(page.locator(".msg.asst .msg-err")).to_have_count(0)
    assert streams, "no reconnect to /api/chat/stream"
    assert page.locator(".msg.asst .md").inner_text().count("segreto") == 1   # each event once
    # a reload while the answer is still coming picks it up again
    ask(page, "slow question two")
    expect(page.locator(".msg.asst").nth(1).locator(".msg-status")).to_be_visible(timeout=15000)
    page.wait_for_timeout(1500)
    page.reload()
    expect(page.locator(".msg.asst").nth(1).locator("[data-copy]")).to_be_visible(timeout=60000)
    expect(page.locator(".msg.asst").nth(1).locator(".md")).to_contain_text("fine.")
    # a question sent while an answer runs waits under it, then goes out
    ask(page, "slow question three")
    expect(page.locator(".msg.asst").nth(2).locator(".msg-status")).to_be_visible(timeout=15000)
    ask(page, "quick question four")
    expect(page.locator(".msg.user.queued")).to_have_count(1)
    expect(page.locator(".msg.asst")).to_have_count(4, timeout=60000)
    expect(page.locator(".msg.asst").nth(3).locator("[data-copy]")).to_be_visible(timeout=60000)


# ---------------------------------------------------------------- language, theme

def test_language_toggle(open_page):
    p = open_page()
    page = p.go()
    menu(page, "[data-uilang=vi]")
    expect(page.locator("html")).to_have_attribute("lang", "vi")
    expect(page.locator("[data-nav=search] .nl")).to_have_text("Thư viện")
    expect(page.locator("#chat-root h2")).to_have_text("Biblica AI")
    expect(page.locator("#qgo")).to_have_text("Tìm kiếm")             # P8.3k: without a reload
    page.reload()
    ready(page, p)
    expect(page.locator("[data-nav=search] .nl")).to_have_text("Thư viện")
    expect(page.locator("#qgo")).to_have_text("Tìm kiếm")
    p.shot("search-vi")
    menu(page, "[data-uilang=en]")
    expect(page.locator("[data-nav=search] .nl")).to_have_text("Library")
    expect(page.locator("#chat-root h2")).to_have_text("Biblica AI")


def test_language_switch_relabels_open_workspace(open_page, server):
    """P8.3k: VI/EN while results and a book are on screen relabels the whole workspace at once,
    without a reload and without searching again; the results keep their scroll, the book its
    page, and an unsent query stays in the box."""
    need_library(server)
    p = open_page()
    page = p.go()
    calls = []
    page.on("request", lambda r: "/api/search" in r.url and calls.append(r.url))
    page.goto(p.base + "/#/search?q=" + quote("regno di Dio") + "&k=50")
    page.wait_for_selector("#results .hit", timeout=60000)
    n = page.locator("#results .hit").count()
    page.locator("#results .hit .hit-s").nth(2).click()
    page.wait_for_url(re.compile(r"book="))
    page.wait_for_selector("#strip .pg[data-state=on] img", timeout=60000)
    page.click("#next")
    page.wait_for_url(re.compile(r"at="))
    url, pdf = page.url, page.input_value("#jpdf")
    page.fill("#q", "draft not sent")
    page.evaluate("document.getElementById('res-sc').scrollTop = 900")
    page.wait_for_timeout(300)
    y0 = page.evaluate("document.getElementById('res-sc').scrollTop")
    assert y0 > 500
    expect(page.locator("#qgo")).to_have_text("Search")
    # hits on the open page are marked; how many depends on the index (P4.38: 3 after the fold-in)
    on0 = page.locator("#results .hit.on").count()
    assert on0 >= 1
    menu(page, "[data-uilang=vi]")
    expect(page.locator("#qgo")).to_have_text("Tìm kiếm")
    expect(page.locator("#fbtn .fl")).to_have_text("Bộ lọc")
    expect(page.locator("[data-wtab=res]")).to_have_text("Kết quả")
    expect(page.locator("#grp option").first).to_have_text("Danh sách")
    expect(page.locator("[data-mode=text]")).to_have_text("Bản văn", timeout=30000)
    expect(page.locator("#results .hit .xmenu summary").first).to_have_attribute("aria-label", "Thêm thao tác")
    assert page.locator("#results .hit").count() == n
    assert page.input_value("#q") == "draft not sent"
    assert page.url == url
    expect(page.locator("#jpdf")).to_have_value(pdf, timeout=30000)
    assert abs(page.evaluate("document.getElementById('res-sc').scrollTop") - y0) < 40
    expect(page.locator("#results .hit.on")).to_have_count(on0)
    menu(page, "[data-uilang=en]")
    expect(page.locator("#qgo")).to_have_text("Search")
    expect(page.locator("[data-mode=text]")).to_have_text("Text", timeout=30000)
    assert len([c for c in calls if "after=" not in c]) == 1, calls


def test_language_switch_phone_keeps_tab(open_page, server):
    """P8.3k on a phone: the workspace tab on screen stays (Results, though a book is open)."""
    need_library(server)
    p = open_page(PHONE)
    page = p.go()
    search(page, "mc 4,13")
    page.locator("#results .hit .hit-s").first.click()
    expect(page.locator("#ws")).to_have_attribute("data-tab", "book")
    page.click("#tabbar [data-bt=res]")                   # P8.3m: the tab bar, VI/EN in the menu
    expect(page.locator("#ws")).to_have_attribute("data-tab", "res")
    menu(page, "[data-uilang=vi]")
    expect(page.locator("#tabbar [data-bt=res] .tl")).to_have_text("Kết quả")   # P8.3s: the names of the top bar's switches
    expect(page.locator("#tabbar [data-bt=ask] .tl")).to_have_text("Biblica AI")
    expect(page.locator("#ws")).to_have_attribute("data-tab", "res")
    no_hscroll(page)


def test_vietnamese_reference_labels(open_page, server):
    """P8.6, decision 0140: references are printed with the UBKT abbreviations (Mc 4,26-29) in
    every interface language; the Gospel filter says Marcô and Matthêu."""
    need_library(server)
    p = open_page()
    page = p.go("#/verse?ref=" + quote("Mc 4,26-29"))
    expect(page.locator("#vtitle")).to_have_text("Mc 4,26-29", timeout=60000)
    menu(page, "[data-uilang=vi]")
    page.reload()
    expect(page.locator("#vtitle")).to_have_text("Mc 4,26-29", timeout=60000)
    page.goto(p.base + "/#/search?q=" + quote("mc 4,13"))
    page.wait_for_selector("#results .hit", timeout=60000)
    expect(page.locator("#detect")).to_contain_text("Mc 4,13")
    page.click("#fbtn")
    expect(page.locator("select[name=gospel] option[value=Mark]")).to_have_text("Marcô")
    expect(page.locator("select[name=gospel] option[value=Matt]")).to_have_text("Matthêu")
    p.shot("verse-vi")


def test_theme_light_dark_system(open_page):
    p = open_page(color_scheme="dark")
    page = p.go()
    html = page.locator("html")
    expect(html).to_have_attribute("data-theme", "light")          # light by default, even on a dark device
    menu(page, "#side-theme")
    expect(html).to_have_attribute("data-theme", "dark")
    expect(html).to_have_attribute("data-theme-pref", "dark")
    p.shot("search-dark")
    menu(page, "#side-theme")
    expect(html).to_have_attribute("data-theme-pref", "system")
    expect(html).to_have_attribute("data-theme", "dark")
    page.emulate_media(color_scheme="light")
    expect(html).to_have_attribute("data-theme", "light")
    page.reload()
    expect(html).to_have_attribute("data-theme-pref", "system")
    menu(page, "#side-theme")
    expect(html).to_have_attribute("data-theme-pref", "light")
    expect(page.locator("#side-theme .nl")).to_have_text("Light")


# ---------------------------------------------------------------- viewports

def test_phone_375(open_page, server):
    need_library(server)
    p = open_page(PHONE)
    page = p.go()
    no_hscroll(page)
    search(page, "mc 4,13")
    # P8.3m: one navigation on a phone, the tab bar (the panes' tabs are gone)
    expect(page.locator("#tabbar")).to_be_visible()
    expect(page.locator(".ws-tabs")).to_be_hidden()
    expect(page.locator("#ws")).to_have_attribute("data-tab", "res")
    no_hscroll(page)
    p.shot("phone-results")
    page.locator("#results .hit .hit-s").first.click()
    expect(page.locator("#ws")).to_have_attribute("data-tab", "book")
    expect(page.locator("#tabbar [data-bt=book]")).to_have_attribute("aria-current", "page")
    page.wait_for_selector("#strip .pg[data-state=on] img", timeout=60000)
    no_hscroll(page)
    p.shot("phone-book")
    page.click("#tabbar [data-bt=res]")
    expect(page.locator("#ws")).to_have_attribute("data-tab", "res")
    page.click("#tabbar [data-bt=ask]")                   # P8.3r: a pane of the same workspace
    expect(page.locator("#ws")).to_have_attribute("data-tab", "ask")
    expect(page.locator("#chat-input")).to_be_visible()
    expect(page.locator("#tabbar")).to_be_visible()
    no_hscroll(page)
    p.shot("phone-chat")
    page.click("#tabbar [data-bt=res]")                   # P8.3q: Ask's results pane: the last search
    expect(page.locator("#ws")).to_have_attribute("data-tab", "res")
    expect(page.locator("#results .hit").first).to_be_visible()
    # filters as a bottom sheet
    page.click("#fbtn")
    expect(page.locator("#fpop")).to_be_visible()
    no_hscroll(page)
    page.click("#fcancel")
    page.goto(p.base + "/#/verse?ref=" + quote("Mc 4,26-29"))
    page.wait_for_selector(".bt-grid", timeout=60000)
    no_hscroll(page)


def test_reader_hides_and_ask_shares_it(open_page, server):
    """P8.3q, P8.3r: three independent panes, each folding into a rail (P8.3t). The Reader hides
    (the results take its place) and comes back; hiding Search and Book leaves Biblica AI full
    width; the last pane cannot be hidden; #/ask keeps the book in the same Reader."""
    need_library(server)
    p = open_page(DESKTOP)
    page = p.go()
    search(page, "mc 4,13")
    page.locator("#results .hit .hit-s").first.click()
    page.wait_for_selector("#strip .pg[data-state=on] img", timeout=60000)
    sh = page.locator("#shell")
    page.click(".rd-head .rd-hide")
    expect(sh).to_have_class(re.compile(r"\brd-off\b"))
    expect(page.locator("#rd")).to_be_hidden()
    expect(page.locator("#ws-res")).to_be_visible()
    expect(page.locator(".rail-rd")).to_be_visible()
    page.click(".rail-rd")
    expect(sh).not_to_have_class(re.compile(r"\brd-off\b"))
    page.evaluate("window.__strip = document.querySelector('#strip')")
    # only Biblica AI: it fills the page; its hide button goes (one pane always stays)
    page.click("#ws-res [data-hide=res]")
    page.click(".rd-head .rd-hide")
    expect(sh).to_have_class(re.compile(r"\bask-full\b"))
    boxes = [page.locator(s).bounding_box() for s in (".rail-res", ".rail-rd", "#dock")]
    assert boxes[0]["x"] < boxes[1]["x"] < boxes[2]["x"] and len({b["y"] for b in boxes}) == 1, boxes
    expect(page.locator("#view")).to_be_hidden()
    expect(page.locator("#chat-hide")).to_be_hidden()
    page.keyboard.press("Alt+Digit3")
    expect(sh).to_have_class(re.compile(r"\bask-full\b"))
    expect(page.locator("#toast")).to_contain_text("At least one pane")
    page.click(".rail-rd")
    expect(page.locator("#rd")).to_be_visible()
    assert page.evaluate("document.querySelector('#strip') === window.__strip"), "the Reader was rebuilt"
    # #/ask keeps the book in the same Reader
    page.click(".rail-res")
    page.evaluate("location.hash = '#/ask?' + new URLSearchParams([...new URLSearchParams(location.hash.split('?')[1])].filter(([k]) => ['book', 'pdf', 'hl', 'line', 'printed'].includes(k)))")
    page.wait_for_url(re.compile(r"#/ask\?book="))
    expect(page.locator("#rd")).to_be_visible()
    expect(page.locator("#chat-root")).to_be_visible()
    assert page.evaluate("document.querySelector('#strip') === window.__strip"), "the Reader was rebuilt"
    p.shot("ask-with-book")
    page.go_back()
    page.wait_for_url(re.compile(r"#/search\?.*q=mc.*book="))
    expect(page.locator("#results .hit").first).to_be_visible()
    no_hscroll(page)


def test_leave_out_book_and_author(open_page, server):
    """P8.3q: the ⊘ menu of a result leaves its book or an author out; one chip each, removed
    on its own; the Filters popup lists them."""
    need_library(server)
    p = open_page(DESKTOP)
    page = p.go()
    search(page, "parable of the sower")
    first = page.locator("#results .hit").first
    book = first.get_attribute("data-book")
    first.locator(".xmenu summary").click()
    first.locator("[data-xbook]").click()
    page.wait_for_url(re.compile(rf"xbook={book}"))
    expect(page.locator(f'#results .hit[data-book="{book}"]')).to_have_count(0, timeout=30000)
    expect(page.locator(".fchip-x")).to_have_count(1)
    hit = page.locator("#results .hit").first
    hit.locator(".xmenu summary").click()
    au = hit.locator("[data-xauthor]").first.get_attribute("data-xauthor")
    hit.locator("[data-xauthor]").first.click()
    page.wait_for_url(re.compile(r"xauthor="))
    expect(page.locator(".fchip-x")).to_have_count(2, timeout=30000)
    expect(page.locator("#results .hit .hit-t", has_text=au + ",")).to_have_count(0)
    expect(page.locator("#fbtn .badge")).to_have_text("2")
    page.click("#fbtn")
    expect(page.locator("#fpop input[name=xauthor]")).to_have_value(au)
    expect(page.locator("#fpop input[name=xbook]")).to_be_checked()
    page.click("#fcancel")
    page.locator(f'.fchip-x [data-unv="{book}"]').click()
    expect(page.locator(".fchip-x")).to_have_count(1)
    assert "xbook" not in page.url and "xauthor" in page.url


def test_desktop_1440_layout(open_page, server):
    need_library(server)
    p = open_page(DESKTOP)
    page = p.go()
    search(page, "mc 4,13")
    for sel in ("nav.side", "#ws-res", "#rd", "#chat-root"):
        expect(page.locator(sel)).to_be_visible()
    expect(page.locator(".ws-tabs")).to_be_hidden()
    no_hscroll(page)
    # P8.3t: all three panes on: no rail, and no switches in the top bar
    expect(page.locator("[data-nav=search]")).to_have_class(re.compile(r"\bon\b"))
    for k in ("res", "rd", "chat"):
        expect(page.locator(f".rail-{k}")).to_be_hidden()
    expect(page.locator("#panes")).to_be_hidden()
    # fold the results with their chevron, bring them back with Alt+1
    page.click("#ws-res [data-hide=res]")
    expect(page.locator("#shell")).to_have_class(re.compile(r"\bres-off\b"))
    page.keyboard.press("Alt+Digit1")
    expect(page.locator("#shell")).not_to_have_class(re.compile(r"\bres-off\b"))
    p.shot("desktop-1440")


# ---------------------------------------------------------------- P8.3l: feedback, history opt-out, admin

def test_chat_thumbs_feedback_reaches_admin(open_page, server):
    need_fake(server)
    p = open_page()
    page = p.go()
    ask(page, "Feedback journey: who is Marcus?")
    fb = page.locator(".msg.asst .msg-fb").last
    expect(fb).to_be_visible(timeout=30000)
    fb.locator("[data-r='-1']").click()
    expect(fb.locator(".fb-text")).to_be_visible()
    fb.locator(".fb-text").fill("thiếu trích dẫn trang")
    fb.locator("[data-fbsend]").click()
    expect(page.locator(".msg.asst .msg-fb").last).to_contain_text(re.compile("sent|Đã gửi"))
    with urllib.request.urlopen(p.base + "/api/admin/history?rating=down") as r:
        rows = json.load(r)["rows"]
    assert any("Feedback journey" in (x["question"] or "") and x["down"] == 1 for x in rows), rows


def test_chat_history_opt_out(open_page, server):
    need_fake(server)
    p = open_page()
    page = p.go("#/settings")
    expect(page.locator("#st-hist-note")).to_contain_text(re.compile("saved|lưu"))
    page.check("#st-nosave")                                   # P8.3s: the opt-out is in Settings
    expect(page.locator("#st-hist-note")).to_contain_text(re.compile("off|tắt"))
    page.goto(p.base + "/#/search")
    ready(page, p)
    ask(page, "Opt-out journey: private question")
    expect(page.locator(".msg.asst [data-copy]").last).to_be_visible(timeout=30000)
    expect(page.locator(".msg.asst .msg-fb")).to_have_count(0)
    with urllib.request.urlopen(p.base + "/api/admin/history?q=Opt-out") as r:
        assert json.load(r)["rows"] == []
    page.goto(p.base + "/#/settings")
    expect(page.locator("#st-nosave")).to_be_checked()        # kept per browser


def test_admin_page_on_localhost(open_page, server):
    p = open_page()
    page = p.page
    page.goto(p.base + "/#/admin/ai")
    expect(page.locator("#adm-back")).to_be_visible(timeout=15000)
    expect(page.locator("#who")).to_have_text("local")
    expect(page.locator("#order li")).to_have_count(5)          # P8.3p: + openai, gemini, openai_compat
    key = "sk-ant-api03-" + "e2eTEST" * 8 + "wxyz"
    row = page.locator("[data-kp=anthropic]")
    row.locator("input.key").fill(key)
    row.locator("[data-ksave]").click()
    expect(page.locator("[data-kp=anthropic] code")).to_have_text("sk-ant-…wxyz")
    assert key not in page.content()
    page.fill("#cap", "2.5")
    page.click("#save-limits")
    expect(page.locator("#cap")).to_have_value("2.5")
    p.shot("admin-ai")
    page.click("[data-tab=logs]")                               # P8.16: usage and history are sub-tabs of Logs
    expect(page.locator("#lrows")).to_be_visible()
    page.click("[data-sub=usage]")
    expect(page.locator(".stats .stat")).to_have_count(4)
    page.click("[data-sub=hist]")
    expect(page.locator("#hstats")).to_be_visible()
    page.click("[data-tab=ai]")
    page.on("dialog", lambda d: d.accept())
    page.locator("[data-kp=anthropic] [data-kdel]").click()
    expect(page.locator("[data-kp=anthropic] code")).to_have_count(0)
    expect(page.locator("[data-kp=anthropic]")).to_contain_text(re.compile("chưa có khóa|no key"))


# ---------------------------------------------------------------- P8.3p: Settings > AI, setup help

def _post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def test_settings_ai_key_test_and_answer(open_page, server):
    """Settings > AI: a refused key shows the reason, a good key is shown masked and never sent
    back, Test passes, /login gets the setup help, and the next question is answered by OpenAI
    (the fake vendor of conftest; no external call)."""
    need_fake(server)
    p = open_page()
    page = p.go("#/settings?s=ai")
    box = page.locator("#st-ai")
    expect(box.locator(".ai-card[data-p=openai]")).to_be_visible(timeout=15000)
    expect(box.locator("#ai-order li")).to_have_count(5)
    bad, good = "sk-proj-" + "e2eBAD" * 6 + "nope", "sk-proj-" + "e2eOK" * 7 + "good"
    if page.locator("#ai-key-openai").is_hidden():          # P8.3s: a provider's key and model open on demand
        page.click("[data-open=openai]")
    try:
        page.fill("#ai-key-openai", bad)
        page.click("[data-savekey=openai]")
        expect(page.locator("#ai-out-openai")).to_contain_text(re.compile("refused|từ chối"), timeout=15000)
        page.fill("#ai-key-openai", good)
        page.press("#ai-key-openai", "Enter")
        expect(page.locator("#ai-out-openai")).to_contain_text(re.compile("Works|Dùng được"), timeout=15000)
        expect(page.locator(".ai-card[data-p=openai]")).to_contain_text("sk-proj…good")
        expect(page.locator("#ai-key-openai")).to_have_value("")
        assert good not in page.content() and bad not in page.content()
        expect(page.locator("#ai-active")).to_contain_text("OpenAI")
        p.shot("settings-ai")
        page.goto(p.base + "/#/ask")
        ready(page, p)
        ask(page, "/login")
        err = page.locator(".msg.asst .msg-err").last
        expect(err).to_contain_text(re.compile("Settings > AI|Cài đặt > AI"))
        expect(err.locator("a.msg-setup")).to_have_attribute("href", "#/settings?s=ai")
        ask(page, "Who wrote about the messianic secret?")
        expect(page.locator(".msg.asst .md").last).to_contain_text("Risposta di prova", timeout=30000)
    finally:
        _post(p.base, "/api/admin/key/delete", {"provider": "openai"})   # later tests use the fake CLI


def test_library_sources_tree_and_filter(open_page, server):
    """P5.11 Library sources: the menu link opens the OneDrive folder tree; a folder drills down,
    a status chip filters the files and is pressed. Without a map (CI) the page says so."""
    p = open_page()
    page = p.go("#/sources")
    expect(page.locator("h1.page-h")).to_be_visible(timeout=15000)
    expect(page.locator(".card.src, #src-map .card.empty:not(:has(.spinner))").first).to_be_visible(timeout=15000)
    if page.locator(".card.src").count() == 0:
        return
    first = page.locator(".sr-dir a.sr-name").first
    name = first.inner_text().strip()
    first.click()
    expect(page.locator(".src-crumbs")).to_contain_text(name)
    page = p.go("#/sources?path=" + quote("04. Commentari - Vangeli"))
    chip = page.locator(".src-f[data-st=done]")
    chip.click()
    expect(page.locator(".src-f[data-st=done]")).to_have_attribute("aria-pressed", "true")
    assert "status=done" in page.url


# ---------------------------------------------------------------- the Bible page (P8.36)

def test_bible_parallel_chapter(open_page, server):
    need_library(server)
    p = open_page()
    page = p.go("#/bible?book=Ps&ch=51&v=wlc,vulgate_clementine,kjv")
    page.wait_for_selector(".bb-row[data-v='3']", timeout=60000)
    expect(page.locator(".bb-h")).to_have_text("Thánh Vịnh 51")
    row = page.locator(".bb-row[data-v='3']")
    expect(row.locator(".bb-la")).to_contain_text("Miserere mei")       # Vulgate 50,3
    expect(row.locator(".bb-la .bb-own")).to_have_text("50,3")
    expect(row.locator(".bb-en")).to_contain_text("Have mercy upon me")  # KJV 51,1
    p.shot("bible-psalm")
    # the Vulgate first: the same psalm under its own number
    page.locator("[data-rm='0']").click()
    expect(page.locator(".bb-h")).to_have_text("Thánh Vịnh 50")
    page.select_option("#bb-book", "Mark")
    expect(page.locator(".bb-h")).to_have_text("Marcô 1")
    page.locator(".bb-next").first.click()
    expect(page.locator(".bb-h")).to_have_text("Marcô 2")
    p.shot("bible-mark")
    page.locator(".bb-row[data-v='1'] a.bb-n").click()
    page.wait_for_selector(".bt-grid", timeout=60000)
    expect(page.locator("#vtitle")).to_have_text(re.compile(r"Mc 2,1"))


def test_update_banner_is_a_line_above_the_page(open_page, server):
    """P8.36b: the notice of an update was a column as tall as the window, with the page beside it."""
    need_library(server)
    for w, h in ((1280, 800), (390, 800)):
        p = open_page({"width": w, "height": h})

        def status(route):
            r = route.fetch()
            at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            route.fulfill(response=r, json={**r.json(), "public": False, "update": {
                "state": "idle", "last": {"at": at, "result": "applied", "message_vi": "Đã cập nhật ứng dụng."}}})
        p.page.route("**/api/status*", status)
        page = p.go("#/bible?book=Mark&ch=1")
        page.wait_for_selector("#update-banner")
        page.wait_for_selector(".bb-row[data-v='1']", timeout=60000)
        banner, view = page.locator("#update-banner").bounding_box(), page.locator("#view").bounding_box()
        assert banner["height"] < 80 and view["x"] == 0 and view["y"] >= banner["y"] + banner["height"]
        if w > 900:                                      # a folded pane's rail stays beside the page
            page.click("#chat-hide")
            rail, view = page.locator(".rail-chat").bounding_box(), page.locator("#view").bounding_box()
            assert rail["y"] == view["y"] and view["y"] < 150
            page.set_viewport_size({"width": 1024, "height": 768})
            page.goto(page.url.split("#")[0] + "#/search")
            page.click(".rail-chat")                     # the search results fold to a rail on the left
            page.wait_for_selector(".rail-res", state="visible")
            assert page.locator("#view").bounding_box()["y"] < 150
