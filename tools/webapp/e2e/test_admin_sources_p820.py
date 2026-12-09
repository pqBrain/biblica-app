"""P8.20: Nguồn sách, the one page for the books: the OCR tree (folders, then books) with its legend,
counts, ETA and the priority chosen on the tree, from the always-on Worker's API.

The local test server has no Worker in front of it, so the Worker's two calls are answered by the
browser (page.route) and `localStorage['biblica.workerApi'] = '1'` turns them on, as the site's
`/admin/server` path does. Without that switch the page must not call them at all (a 404 is a console
error) and says the OCR status is not available here.
"""
from __future__ import annotations

import json

from playwright.sync_api import expect

H = "<img src=x onerror=window.__xss=1>"


def view(books_prio=None):
    """A small BooksView (tools/admin-worker/src/shared.ts) with two folders and five books."""
    counts = {"waiting": 0, "ocr": 0, "assembling": 0, "published": 0, "held": 0, "skipped": 0}
    eta = {"pages_ahead": 400, "ocr_hours": 3, "site_hours": 4, "ocr_at": 1765400000, "site_at": 1765403600}
    books = [
        {"id": "b1", "title": "Mark " + H, "author": "Smith", "year": 2001, "folder": "Commentari - Marco", "pages": 400, "pages_done": 120,
         "state": "ocr", "own_priority": None, "priority": "normal", "batch": "b009", "lane": 1, "eta": eta},
        {"id": "b2", "title": "Mark II", "author": None, "year": None, "folder": "Commentari - Marco", "pages": 300, "pages_done": 0,
         "state": "waiting", "own_priority": books_prio, "priority": books_prio or "normal", "batch": None, "lane": None, "eta": eta},
        {"id": "b3", "title": "Mark III", "author": "Lee", "year": 1999, "folder": "Commentari - Marco", "pages": 200, "pages_done": 200,
         "state": "published", "own_priority": None, "priority": "normal", "batch": None, "lane": None, "eta": None},
        {"id": "b4", "title": "Matthew", "author": "Ray", "year": 1990, "folder": "02.Matteo-Saggi", "pages": 500, "pages_done": 0,
         "state": "waiting", "own_priority": None, "priority": "skip", "batch": None, "lane": None, "eta": None},
        {"id": "b5", "title": "Matthew II", "author": "Ray", "year": 1991, "folder": "02.Matteo-Saggi", "pages": 100, "pages_done": 100,
         "state": "assembling", "own_priority": None, "priority": "normal", "batch": None, "lane": None, "eta": eta},
    ]
    folders = [
        {"folder": "02.Matteo-Saggi", "priority": "skip", "books": 2, "waiting": 1, "pages_left": 500, "pages": 600, "pages_done": 100,
         "counts": {**counts, "skipped": 1, "assembling": 1}, "eta": {k: eta[k] for k in ("ocr_hours", "site_hours", "ocr_at", "site_at")}},
        {"folder": "Commentari - Marco", "priority": None, "books": 3, "waiting": 2, "pages_left": 580, "pages": 900, "pages_done": 320,
         "counts": {**counts, "ocr": 1, "waiting": 1, "published": 1}, "eta": {k: eta[k] for k in ("ocr_hours", "site_hours", "ocr_at", "site_at")}},
    ]
    return {"revision": 3, "now": 1765390000,
            "settings": {"pages_per_hour": 212, "accounts": 2, "throughput": 424, "cron_interval_h": 2, "assembly_h": 1},
            "summary": {"counts": {**counts, "ocr": 1, "waiting": 1, "published": 1, "assembling": 1, "skipped": 1},
                        "pages_left": 1080, "all_ocr_hours": 5, "all_site_hours": 6},
            "folders": folders, "books": books}


def test_without_the_worker_the_page_works_and_says_so(open_page):
    p = open_page()
    page = p.page
    calls = []
    page.on("request", lambda r: "/admin/api/" in r.url and calls.append(r.url))
    page.goto(p.base + "/admin#/sources")
    expect(page.locator("h1.page-h")).to_be_visible(timeout=15000)
    expect(page.locator(".ot-note")).to_contain_text("Cloudflare")
    expect(page.locator("#src-map .card").first).to_be_visible(timeout=15000)   # the OneDrive map (or its note) still draws
    assert calls == []


def test_the_tree_legend_and_priority_on_the_tree(open_page):
    p = open_page()
    page = p.page
    page.add_init_script("localStorage.setItem('biblica.workerApi', '1'); localStorage.setItem('biblica.chat.lang', '\"vi\"')")
    posted = []

    def books(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(view()))

    def priority(route):
        body = json.loads(route.request.post_data or "{}")
        posted.append(body)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(view(books_prio=body["priority"])))
    page.route("**/admin/api/books", books)
    page.route("**/admin/api/priority", priority)
    page.goto(p.base + "/admin#/sources")
    tree = page.locator("#ot-list")
    expect(tree.locator(".ot-node")).to_have_count(2, timeout=15000)
    expect(page.locator(".ot-sum")).to_contain_text("Hàng đợi OCR")
    # the legend: six statuses in the owner's words, each with its count
    expect(page.locator("#ot-leg [data-st]")).to_have_count(6)
    expect(page.locator("#ot-leg")).to_contain_text("Có trên site")
    expect(page.locator("#ot-leg")).to_contain_text("Bỏ qua")
    marco = tree.locator('.ot-node[data-folder="Commentari - Marco"]')
    expect(marco).to_contain_text("3 sách · 1 có trên site · 1 đang OCR · 1 trong hàng đợi")
    marco.locator("[data-tg]").click()
    expect(marco.locator(".ot-brow")).to_have_count(3)
    expect(marco.locator('.ot-brow[data-book="b1"]')).to_contain_text("Đang OCR 120/400")
    expect(marco.locator('.ot-brow[data-book="b1"]')).to_contain_text(H)              # API text stays text
    assert page.evaluate("window.__xss") is None
    # a book's priority, then a whole folder's, straight on the tree
    marco.locator('select[data-bprio="b2"]').select_option("high")
    expect(page.locator("#toast")).to_contain_text("Đã lưu")
    expect(marco.locator('select[data-bprio="b2"]')).to_have_value("high")             # redrawn from the answer, the folder still open
    page.locator('select[data-fprio="02.Matteo-Saggi"]').select_option("normal")
    expect(page.locator('select[data-fprio="02.Matteo-Saggi"]')).to_be_enabled()
    assert posted == [{"scope": "book", "id": "b2", "priority": "high"}, {"scope": "folder", "id": "02.Matteo-Saggi", "priority": "normal"}]
    # the legend filters: only the skipped book is left
    page.click('#ot-leg [data-st="skipped"]')
    expect(page.locator('#ot-leg [data-st="skipped"]')).to_have_attribute("aria-pressed", "true")
    expect(tree.locator(".ot-node")).to_have_count(1)
    page.fill("#ot-q", "zzz")
    expect(tree).to_contain_text("Không có sách nào")
    p.shot("admin-sources-tree")
