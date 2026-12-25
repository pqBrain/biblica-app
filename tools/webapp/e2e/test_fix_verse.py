"""The Verse workspace and the Bible page: late answers, verse order, errors and dead ends.

Every API these views call is answered here, so no library or Bible texts are needed. A `hold`
keeps a request open until the test answers it, to make an older answer arrive after a newer one.
"""
from __future__ import annotations

import json
from urllib.parse import parse_qs, quote, urlparse

from playwright.sync_api import expect


def bible_text(ref, texts=None):
    """{version: [(osis, text), ...]} as /api/bible_text answers it."""
    texts = texts or {"sblgnt": [("Mark.4.26", "λόγος σπόρος")]}
    return {"ref": ref, "osis": ref, "available_versions": ["sblgnt", "web_c"], "texts": [
        {"version": v, "name": v, "lang": "grc" if v == "sblgnt" else "en", "licence": "",
         "verses": [{"osis": o, "text": t} for o, t in rows]} for v, rows in texts.items()]}


def passage_map(osis, books=()):
    return {"osis": osis, "n_books": len(books), "books": list(books), "truncated": False}


BOOKS = [{"book_id": b, "author": a, "title": "Mark", "year": "2000", "lang": "en", "ref_hits": 1, "genre": [],
          "pages": []} for b, a in (("aaaa00000001", "Rossi"), ("cccc00000003", "Smith"))]


def q(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def answer(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body, ensure_ascii=False))


def fake(page, name, make, hold=lambda _: False):
    """Answer /api/<name> with make(params); the requests `hold` picks wait in the returned list."""
    held = []

    def handle(route):
        p = q(route.request.url)
        if hold(p):
            held.append((route, p))
        else:
            answer(route, make(p))
    page.route(f"**/api/{name}?*", handle)
    return held


def release(page, held, make):
    for route, p in held:
        answer(route, make(p))
    page.wait_for_timeout(300)


def test_a_late_answer_does_not_replace_the_newer_passage(open_page):
    p = open_page()
    old = lambda x: x["ref"] == "Mark.4.26"
    bt = lambda x: bible_text(x["ref"], {"web_c": [(x["ref"], "text of " + x["ref"])]})
    held_bt = fake(p.page, "bible_text", bt, old)
    held_pm = fake(p.page, "passage_map", lambda x: passage_map(x["ref"]), old)
    page = p.go("#/verse?ref=Mark.4.26")
    page.wait_for_timeout(300)
    page.evaluate("location.hash = '#/verse?ref=Mark.5.1'")
    expect(page.locator("#vbody .bt")).to_contain_text("text of Mark.5.1")
    release(page, held_bt, bt)
    release(page, held_pm, lambda x: passage_map(x["ref"]))
    expect(page.locator("#vtitle")).to_have_text("Mc 5,1")
    expect(page.locator("#vbody .bt")).to_contain_text("text of Mark.5.1")


def test_a_late_word_study_does_not_replace_the_newer_word(open_page):
    p = open_page()
    fake(p.page, "bible_text", lambda x: bible_text(x["ref"]))
    fake(p.page, "passage_map", lambda x: passage_map(x["ref"]))
    study = lambda x: {"word": x["w"], "lemmas": [], "forms": [], "passages": [], "elapsed_s": 0}
    held = fake(p.page, "word", study, lambda x: x["w"] == "λόγος")
    page = p.go("#/verse?ref=Mark.4.26")
    page.locator("#vbody .w", has_text="λόγος").click()
    page.locator("#vbody .w", has_text="σπόρος").click()
    expect(page.locator("#wstudy .ws-word")).to_have_text("σπόρος")
    release(page, held, study)
    expect(page.locator("#wstudy .ws-word")).to_have_text("σπόρος")


def test_a_late_compare_does_not_replace_the_list_of_books(open_page):
    p = open_page()
    fake(p.page, "bible_text", lambda x: bible_text(x["ref"]))
    fake(p.page, "passage_map", lambda x: passage_map(x["ref"], BOOKS))
    cmp = lambda x: {"books": [{**b, "n_citing_chunks": 0, "passages": []} for b in BOOKS]}
    held = fake(p.page, "compare", cmp, lambda x: True)
    page = p.go("#/verse?ref=Mark.4.26&tab=compare&cmp=aaaa00000001,cccc00000003")
    expect(page.locator("#vlist .spinner")).to_be_visible()
    page.click("[data-t='genre']")
    expect(page.locator("#vlist .vbook")).to_have_count(2)
    release(page, held, cmp)
    expect(page.locator("#vlist .vbook")).to_have_count(2)
    expect(page.locator("#vlist .cmp-col")).to_have_count(0)


def test_a_verse_only_a_later_text_has_stays_in_order(open_page):
    p = open_page()
    rows = lambda *vs: [(f"Matt.17.{v}", f"v{v}") for v in vs]
    fake(p.page, "bible_text", lambda x: bible_text(x["ref"], {"sblgnt": rows(20, 22), "web_c": rows(20, 21, 22)}))
    fake(p.page, "passage_map", lambda x: passage_map(x["ref"]))
    page = p.go("#/verse?ref=Matt.17.20-Matt.17.22")
    expect(page.locator("#vbody .bt-grid .vn:not(.h)")).to_have_text(["20", "21", "22"])


def test_applying_versions_keeps_the_tab_the_chosen_books_and_the_open_book(open_page):
    p = open_page()
    fake(p.page, "bible_text", lambda x: bible_text(x["ref"]))
    fake(p.page, "passage_map", lambda x: passage_map(x["ref"], BOOKS))
    page = p.go("#/verse?ref=Mark.4.26&tab=year&cmp=aaaa00000001&book=aaaa00000001&pdf=3")
    page.click("#vers-b")
    page.check("#vers-pop [value='web_c']")
    page.click("#vers-ok")
    page.wait_for_function("location.hash.includes('versions=')")
    got = q("/?" + page.evaluate("location.hash").split("?")[1])
    assert got == {"ref": "Mark.4.26", "versions": "sblgnt,web_c", "tab": "year", "cmp": "aaaa00000001",
                   "book": "aaaa00000001", "pdf": "3"}
    p.errors.clear()                      # the fake book has no file: the Reader says so


def test_versions_without_this_passage_offer_the_default_texts(open_page):
    p = open_page()
    fake(p.page, "bible_text", lambda x: ({"status": "not_found", "ref": x["ref"], "available_versions": ["sblgnt"]}
                                          if x.get("versions") else bible_text(x["ref"])))
    fake(p.page, "passage_map", lambda x: passage_map(x["ref"]))
    page = p.go("#/verse?ref=Gen.1.1&versions=sblgnt")
    page.click("#vbody [data-defaults]")
    expect(page.locator("#vbody .bt")).to_be_visible()
    assert "versions" not in page.evaluate("location.hash")


def test_the_box_keeps_a_readable_reference(open_page):
    p = open_page()
    fake(p.page, "bible_text", lambda x: bible_text("Mark.4.26"))
    fake(p.page, "passage_map", lambda x: passage_map("Mark.4.26"))
    for typed in ("Mk 4.26", "Mc. 4,26"):
        page = p.go("#/verse?ref=" + quote(typed))
        expect(page.locator("#vbody .bt")).to_be_visible()
        expect(page.locator("#vref")).to_have_value("Mc 4,26")


def test_an_unreadable_reference_is_explained_and_open_tries_again(open_page):
    p = open_page()
    calls = []

    def pm(route):
        calls.append(1)
        if len(calls) == 1:
            answer(route, {"error": "unknown book 'xyz' (see data/bible_abbrev/)"}, 400)
        else:
            answer(route, passage_map("Mark.4.26"))
    p.page.route("**/api/passage_map?*", pm)
    fake(p.page, "bible_text", lambda x: bible_text("Mark.4.26"))
    page = p.go("#/verse?ref=" + quote("xyz 3"))
    err = page.locator("#vbody .err")
    expect(err).to_contain_text("xyz 3")
    expect(err).not_to_contain_text("data/bible_abbrev")
    page.click("#vf button.primary")
    expect(page.locator("#vbody .bt")).to_be_visible()
    p.errors.clear()                      # the 400 is the point of the test


def chapter(found=True, text="עַל־פְּנֵי"):
    t = {"version": "wlc", "name": "WLC", "title": "WLC", "lang": "hbo", "licence": "", "attribution": None,
         "books": ["Gen"]}
    info = {"versions": [t], "available": [t], "missing": []}
    if not found:
        return {"status": "not_found", "book": "Gen", "chapter": 99, **info}
    cell = {"osis": "Gen.1.2", "book": "Gen", "chapter": 1, "verse": "2", "text": text}
    return {"book": "Gen", "chapter": 1, "anchor": "wlc", "rows": [{"cells": {"wlc": [cell]}}], **info,
            "books": [{"book": "Gen", "name": "Sáng Thế", "chapters": [1], "part": "ot"}],
            "prev": None, "next": None, "note": None}


def test_hebrew_words_joined_by_a_maqaf_are_two_words_on_the_bible_page(open_page):
    p = open_page()
    fake(p.page, "bible_chapter", lambda x: chapter())
    fake(p.page, "bible_text", lambda x: bible_text("Gen.1.2"))
    fake(p.page, "passage_map", lambda x: passage_map("Gen.1.2"))
    fake(p.page, "word", lambda x: {"lemmas": [], "forms": [], "passages": [], "elapsed_s": 0})
    page = p.go("#/bible?book=Gen&ch=1")
    words = page.locator("#bible .w")
    expect(words).to_have_count(2)
    words.nth(1).click()
    page.wait_for_function("location.hash.startsWith('#/verse')")
    assert q("/?" + page.evaluate("location.hash").split("?")[1])["w"] == "פְּנֵי"


def test_a_chapter_that_does_not_exist_leads_back_to_chapter_one(open_page):
    p = open_page()
    fake(p.page, "bible_chapter", lambda x: chapter(found=x["ch"] == "1"))
    page = p.go("#/bible?book=Gen&ch=99")
    page.click("#bible .empty a")
    expect(page.locator("#bible .bb-h")).to_have_text("Sáng Thế 1")


def test_a_text_that_numbers_a_verse_otherwise_says_so(open_page):
    p = open_page()
    bt = bible_text("Ps.51.3", {"web_c": [("Ps.51.3", "have mercy")]})
    bt["texts"][0]["verses"][0]["own"] = "51,1"
    fake(p.page, "bible_text", lambda x: bt)
    fake(p.page, "passage_map", lambda x: passage_map("Ps.51.3"))
    page = p.go("#/verse?ref=Ps.51.3")
    expect(page.locator("#vbody .bt-grid .bb-own")).to_have_text("51,1")
