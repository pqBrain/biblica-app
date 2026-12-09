"""Responsive journeys of the web UI (P8.3m): every view on phones and tablets.

Each view of views.py is opened on emulated devices (responsive.DEVICES: WebKit iPhones with
their notch insets, Pixel 7 on Chromium, iPad portrait and landscape, a phone in landscape)
and audited: no sideways scroll, nothing outside the viewport, header and controls out of the
safe areas, 40 px tap targets, 14 px text. Screenshots go to build/e2e/responsive/<E2E_LABEL>/
for review.

The full matrix (every view on every device) runs with E2E_RESPONSIVE=full; the default runs
every view on the smallest and the most common iPhone, and the main views on the other devices.
"""
from __future__ import annotations

import os
import re

import pytest
from conftest import ROOT
from playwright.sync_api import expect
from responsive import DEVICES, audit, assert_clean, fake_keyboard, open_device
from views import STABLE, VIEWS

SHOTS = ROOT / "build" / "e2e" / "responsive" / os.environ.get("E2E_LABEL", "run")
NO_LIBRARY = {"search_empty", "ask_empty", "ask_long", "ask_focus", "settings"}
MAIN = ["results", "filters", "book", "page_tools", "citations", "ask_long", "settings", "menu"]
FULL = os.environ.get("E2E_RESPONSIVE") == "full"
CASES = [(d, v) for d in DEVICES for v in VIEWS
         if FULL or d in ("iphone-se", "iphone-15") or v in MAIN]


@pytest.fixture(scope="module")
def browsers(pw):
    made = {}
    yield made
    for b in made.values():
        b.close()


def _open(pw, browsers, dev, server, **kw):
    try:
        ctx, page = open_device(pw, dev, browsers=browsers, **kw)
    except Exception as e:  # noqa: BLE001  a Linux runner without the WebKit system libraries
        pytest.skip(f"{DEVICES[dev][1]} does not start here: {str(e)[:200]}")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    return ctx, page, errors


@pytest.mark.parametrize("dev,view", CASES, ids=[f"{d}-{v}" for d, v in CASES])
def test_view_fits(pw, browsers, server, dev, view):
    if view not in NO_LIBRARY and not server["library"]:
        pytest.skip("needs the library and index")
    ctx, page, errors = _open(pw, browsers, dev, server)
    try:
        VIEWS[view](page, server["base"])
        page.wait_for_timeout(250)
        res = audit(page)
        (SHOTS / dev).mkdir(parents=True, exist_ok=True)
        page.add_style_tag(content=STABLE)
        page.screenshot(path=str(SHOTS / dev / f"{view}.png"))
        assert_clean(res, f"{dev} {view}")
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.parametrize("dev", ["iphone-se", "iphone-15", "pixel-7"])
def test_dark_fits(pw, browsers, server, dev):
    if not server["library"]:
        pytest.skip("needs the library and index")
    ctx, page, errors = _open(pw, browsers, dev, server, color_scheme="dark")
    try:
        page.add_init_script("localStorage.setItem('biblica.theme', 'dark')")
        VIEWS["book"](page, server["base"])
        assert page.evaluate("document.documentElement.dataset.theme") == "dark"
        assert_clean(audit(page), f"{dev} book dark")
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.parametrize("dev,view", [("iphone-15", "ask_empty"), ("iphone-se", "dock"), ("ipad", "dock")])
def test_keyboard_keeps_input_visible(pw, browsers, server, dev, view):
    """With the keyboard open (the visual viewport 300 px shorter, as on iOS) the chat input and
    the head of Biblica AI stay inside what is visible; closing it restores the layout."""
    if view == "dock" and not server["library"]:
        pytest.skip("needs the library and index")
    ctx, page, errors = _open(pw, browsers, dev, server, keyboard=True)
    try:
        VIEWS[view](page, server["base"])
        page.focus("#chat-input")
        h0 = page.evaluate("innerHeight")
        fake_keyboard(page, 300)
        expect(page.locator("html")).to_have_class(re.compile(r"\bkb\b"))
        vis = h0 - 300
        box = page.locator("#chat-input").bounding_box()
        head = page.locator("#chat-root .chat-head").bounding_box()
        assert box["y"] + box["height"] <= vis + 1, (box, vis)
        assert head["y"] >= -1, head
        fake_keyboard(page, None)
        expect(page.locator("html")).not_to_have_class(re.compile(r"\bkb\b"))
        box = page.locator("#chat-input").bounding_box()
        assert box["y"] + box["height"] <= h0 + 1
        assert_clean(audit(page, checks=("hscroll", "outside", "unsafe")), f"{dev} {view} after keyboard")
        assert not errors, errors
    finally:
        ctx.close()


def test_inputs_do_not_zoom_on_focus(pw, browsers, server):
    """iOS zooms the page in when an input under 16 px gets focus; every input is 16 px or more."""
    ctx, page, errors = _open(pw, browsers, "iphone-se", server)
    try:
        page.goto(server["base"] + "/#/search")
        page.wait_for_selector("#q")
        for view in ("#/search", "#/ask", "#/settings", "#/verse"):
            page.goto(server["base"] + "/" + view)
            page.wait_for_timeout(600)
            small = page.evaluate("""[...document.querySelectorAll('input:not([type=checkbox]):not([type=radio]):not([type=hidden]), select, textarea')]
              .filter(e => e.getClientRects().length && parseFloat(getComputedStyle(e).fontSize) < 16)
              .map(e => (e.id || e.name || e.tagName) + ' ' + getComputedStyle(e).fontSize)""")
            assert not small, (view, small)
    finally:
        ctx.close()


NAVS = "#tabbar, .ws-tabs, #panes, .rail"   # the panes' controls (the two pages are not panes, P8.3s)


def _visible_navs(page):
    """the navigation controls on screen: the tab bar, the workspace tabs, the sidebar links"""
    return page.evaluate("""(sel) => [...document.querySelectorAll(sel)].filter(e => e.checkVisibility
        ? e.checkVisibility({ checkVisibilityCSS: true }) : e.getClientRects().length).map(e => e.id || e.className || e.dataset.nav)""", NAVS)


@pytest.mark.parametrize("dev", ["iphone-se3", "iphone-15-max"])
def test_one_navigation_on_phone(pw, browsers, server, dev):
    """P8.3m, owner report: one navigation on a phone, the tab bar, on every tab (Search, Book,
    Ask); from Ask, Search and Book come back to the search and the book; Back works."""
    if not server["library"]:
        pytest.skip("needs the library and index")
    ctx, page, errors = _open(pw, browsers, dev, server)
    try:
        VIEWS["book"](page, server["base"])
        assert _visible_navs(page) == ["tabbar"], _visible_navs(page)
        expect(page.locator("#tabbar [data-bt=book]")).to_have_attribute("aria-current", "page")
        book_url = page.url
        page.click("#tabbar [data-bt=ask]")                # P8.3r: a pane of the same workspace
        expect(page.locator("#ws")).to_have_attribute("data-tab", "ask")
        expect(page.locator("#chat-input")).to_be_visible()
        assert _visible_navs(page) == ["tabbar"], _visible_navs(page)
        expect(page.locator("#tabbar [data-bt=ask]")).to_have_attribute("aria-current", "page")
        expect(page.locator("nav.side .brand")).to_be_in_viewport()   # P8.24: icon alone below 420 px
        expect(page.locator("#chat-hide")).to_be_hidden()
        page.click("#tabbar [data-bt=book]")            # P8.3q: Ask keeps the book in its Reader
        expect(page.locator("#ws")).to_have_attribute("data-tab", "book")
        assert "book=" in page.url, page.url
        page.click("#tabbar [data-bt=res]")
        expect(page.locator("#ws")).to_have_attribute("data-tab", "res")
        expect(page.locator("#results .hit").first).to_be_visible()
        assert page.url == book_url, page.url            # the tabs keep the URL of the search and book
        assert not errors, errors
    finally:
        ctx.close()


def test_phone_menu(pw, browsers, server):
    """The header's menu (iPhone SE, 320 px): Verse workspace, Settings, VI/EN and the theme,
    all reachable; it closes on a choice; the header holds only the name and the menu button."""
    ctx, page, errors = _open(pw, browsers, "iphone-se", server)
    try:
        page.goto(server["base"] + "/#/search")
        page.wait_for_selector("#side-status .dot", state="attached")
        expect(page.locator("#side-pan")).to_be_hidden()
        page.click("#side-more")
        expect(page.locator("nav.side [data-nav=verse]")).to_be_in_viewport(ratio=1)   # P8.3s: a page of the top bar
        for sel in ("#side-pan [data-nav=settings]", "[data-uilang=vi]", "[data-uilang=en]", "#side-theme"):
            expect(page.locator(sel)).to_be_in_viewport(ratio=1)
        for sel in ("#panes [data-pane=res]", "#panes [data-pane=rd]", "#panes [data-pane=chat]"):
            expect(page.locator(sel)).to_be_hidden()       # those are tabs of the bar
        assert_clean(audit(page), "iphone-se menu open")
        page.click("#side-pan [data-nav=settings]")
        page.wait_for_url(re.compile(r"#/settings"))
        expect(page.locator("#side-pan")).to_be_hidden()
        page.click("#side-more")
        page.click("[data-uilang=vi]")
        expect(page.locator("#tabbar [data-bt=book] .tl")).to_have_text("Đọc")
        page.keyboard.press("Escape")
        expect(page.locator("#side-pan")).to_be_hidden()
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.parametrize("dev", ["iphone-se3", "iphone-15-max"])
def test_results_summary_no_gap(pw, browsers, server, dev):
    """The results summary (n passages in n books, time, mode) shows between the query chips and
    the List/Relevance controls, with no empty band taller than 24 px around it."""
    if not server["library"]:
        pytest.skip("needs the library and index")
    ctx, page, errors = _open(pw, browsers, dev, server)
    try:
        VIEWS["results"](page, server["base"])
        expect(page.locator("#rcount")).to_contain_text("passages")
        expect(page.locator("#rcount")).to_be_visible()
        g = page.evaluate("""(() => { const b = s => document.querySelector(s).getBoundingClientRect();
            return [b('#detect').bottom, b('#rcount').top, b('#rcount').bottom, b('.rsel').top] })()""")
        assert g[1] - g[0] <= 24 and g[3] - g[2] <= 24, f"empty band: chips end {g[0]}, summary {g[1]}..{g[2]}, controls {g[3]}"
        # the band above the header is the safe-area inset and nothing more
        top = page.evaluate("document.querySelector('nav.side').getBoundingClientRect().top")
        assert abs(top - DEVICES[dev][2][0]) < 0.5, (top, DEVICES[dev][2])
    finally:
        ctx.close()


@pytest.mark.parametrize("width", [375, 430])
def test_search_row_fits(pw, browsers, server, width):
    """The search field takes the row; the Search button is a magnifier below 400 px and keeps
    its word from 400 px; nothing touches the right edge."""
    ctx, page, errors = _open(pw, browsers, "iphone-se3" if width == 375 else "iphone-15-max", server)
    try:
        page.goto(server["base"] + "/#/search")
        page.wait_for_selector("#q")
        q, go = page.locator("#q").bounding_box(), page.locator("#qgo").bounding_box()
        vw = page.evaluate("document.documentElement.clientWidth")
        assert go["x"] + go["width"] <= vw - 8, (go, vw)
        assert q["width"] >= vw * 0.55, (q, vw)
        expect(page.locator("#qgo .ql")).to_be_visible() if width >= 400 else expect(page.locator("#qgo .ql")).to_be_hidden()
        expect(page.locator("#qgo .qi")).to_be_visible()
    finally:
        ctx.close()
