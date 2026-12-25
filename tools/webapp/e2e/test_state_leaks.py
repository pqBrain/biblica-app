"""State that must not leak from one page to the next, or from a late answer into the page that
replaced it. The API is mocked, so these run without the library."""
from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

UI = {"side": None, "res": True, "rd": True, "chat": True, "order": ["chat", "res", "rd"], "focus": False}


@pytest.fixture
def app(open_page):
    def make(ui=None):
        p = open_page()
        page = p.page
        page.add_init_script("localStorage.getItem('biblica.ui') || localStorage.setItem('biblica.ui', %s)" % json.dumps(json.dumps({**UI, **(ui or {})})))
        page.route("**/api/bible_text*", lambda r: r.fulfill(json={"status": "not_available", "note": "-"}))
        page.route("**/api/passage_map*", lambda r: r.fulfill(json={
            "osis": r.request.url.split("ref=")[1].split("&")[0], "books": []}))
        return p, page
    return make


def to(page, h):
    page.evaluate("h => { location.hash = h }", h)


def slow(page, path, ms):
    """hold the page's own requests to `path`; the others go through"""
    page.evaluate("""([path, ms]) => { const f = window.fetch; window.fetch = async (u, o) => {
      if (decodeURIComponent(String(u)).includes(path)) await new Promise(r => setTimeout(r, ms)); return f(u, o); }; }""", [path, ms])


def test_focus_mode_does_not_hide_a_page_without_a_book(app):
    p, page = app({"focus": True})
    page.goto(p.base + "/#/verse?ref=Mark.4.26")
    expect(page.locator("#shell.focus")).to_have_count(0)
    expect(page.locator("#vtitle")).to_be_visible()


def test_ask_from_the_verse_workspace_shows_the_chat(app):
    p, page = app({"chat": False})
    page.goto(p.base + "/#/verse?ref=Mark.4.26")
    expect(page.locator("#vtitle")).to_be_visible()
    to(page, "#/ask")
    expect(page.locator("#shell.ask-route")).to_have_count(1)
    expect(page.locator("#dock")).to_be_visible()


def test_a_late_verse_answer_does_not_replace_the_next_verse(app):
    p, page = app()
    page.goto(p.base + "/#/verse")
    expect(page.locator("#vtitle")).to_be_visible()
    slow(page, "ref=Mark.4.26", 800)
    to(page, "#/verse?ref=Mark.4.26")
    page.wait_for_timeout(100)
    to(page, "#/verse?ref=Mark.4.27")
    expect(page.locator("#vtitle")).to_contain_text("4,27")
    page.wait_for_timeout(1100)
    expect(page.locator("#vtitle")).to_contain_text("4,27")


def test_a_late_search_does_not_fill_the_empty_search_page(app):
    p, page = app()
    hit = {"book_id": "b", "title": "T", "author": "A", "pdf_page": 1, "snippet": "s", "path": "x"}
    page.route("**/api/search*", lambda r: r.fulfill(json={"hits": [hit], "end": True, "mode": "rg", "detected": {}}))
    page.goto(p.base + "/#/search")
    expect(page.locator("#q")).to_be_visible()
    slow(page, "/api/search", 600)
    to(page, "#/search?q=seed")
    page.wait_for_timeout(100)
    to(page, "#/search")
    page.wait_for_timeout(900)
    expect(page.locator("#results .hit")).to_have_count(0)


def test_back_to_the_same_verse_shows_the_tab_of_the_url(app):
    p, page = app()
    page.goto(p.base + "/#/verse?ref=Mark.4.26&tab=year")
    expect(page.locator('[data-t="year"]')).to_have_attribute("aria-selected", "true")
    to(page, "#/verse?ref=Mark.4.26")
    expect(page.locator('[data-t="genre"]')).to_have_attribute("aria-selected", "true")
    page.go_back()
    expect(page.locator('[data-t="year"]')).to_have_attribute("aria-selected", "true")
