"""P8.20, P8.26: Nguồn sách, the one page for the books: ONE folder tree, the OneDrive library, with the
OCR queue of the always-on Worker folded in: one legend, per folder the OCR line and a priority picker,
per book its OCR state, progress, last change, ETA and priority.

The local test server has no Worker in front of it, so the Worker's two calls are answered by the
browser (page.route) and `localStorage['biblica.workerApi'] = '1'` turns them on, as the site's
`/admin/server` path does. Without that switch the page must not call them at all (a 404 is a console
error) and says the OCR status is not available here.
"""
from __future__ import annotations

import json

from playwright.sync_api import expect

H = "<img src=x onerror=window.__xss=1>"


def view(books_prio=None, folder_prio=None):
    """A small BooksView (tools/admin-worker/src/shared.ts) with two folders and five books."""
    counts = {"waiting": 0, "ocr": 0, "assembling": 0, "published": 0, "held": 0, "skipped": 0}
    eta = {"pages_ahead": 400, "ocr_hours": 3, "site_hours": 4, "ocr_at": 1765400000, "site_at": 1765403600}
    books = [
        {"id": "b1", "title": "Mark " + H, "author": "Smith", "year": 2001, "folder": "Commentari - Marco", "pages": 400, "pages_done": 120,
         "state": "ocr", "own_priority": None, "priority": "normal", "batch": "b009", "lane": 1, "eta": eta, "updated_at": 1765389000},
        {"id": "b2", "title": "Mark II", "author": None, "year": None, "folder": "Commentari - Marco", "pages": 300, "pages_done": 0,
         "state": "waiting", "own_priority": books_prio, "priority": books_prio or "normal", "batch": None, "lane": None, "eta": eta},
        {"id": "b3", "title": "Mark III", "author": "Lee", "year": 1999, "folder": "Commentari - Marco", "pages": 200, "pages_done": 200,
         "state": "published", "own_priority": None, "priority": "normal", "batch": None, "lane": None, "eta": None},
        {"id": "b4", "title": "Matthew", "author": "Ray", "year": 1990, "folder": "02.Matteo-Saggi", "pages": 500, "pages_done": 0,
         "state": "waiting", "own_priority": folder_prio, "priority": folder_prio or "skip", "batch": None, "lane": None, "eta": None},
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



# the OneDrive map (tools/webapp/sources.py): BIBLICA / 04 / Commentari - Marco holds b1..b3 (b3 as a map file
# already done), 00. MATTEO / Saggi holds b4 and b5; one plain file at the root
FILE = lambda name, st, bid=None: {"name": name, "size": 2_000_000, "mtime": "2026-12-01", "status": st, "cloud": False, **({"id": bid} if bid else {})}
NODE = lambda name, n, st: {"name": name, "size": n * 2_000_000, "count": n, "status": st, "dirs": 0, "files": n}
LEVELS = {
    "": {"crumbs": ["BIBLICA"], "node": NODE("BIBLICA", 7, {"triage": 4, "done": 1, "not_started": 2}),
         "dirs": [NODE("00. MATTEO", 2, {"triage": 2}), NODE("04. Vangeli", 4, {"triage": 2, "done": 1, "not_started": 1})],
         "files": [FILE("readme " + H + ".txt", "not_started")]},
    "04. Vangeli": {"crumbs": ["BIBLICA", "04. Vangeli"], "node": NODE("04. Vangeli", 4, {"triage": 2, "done": 1, "not_started": 1}),
                    "dirs": [NODE("Commentari - Marco", 4, {"triage": 2, "done": 1, "not_started": 1})], "files": []},
    "04. Vangeli/Commentari - Marco": {"crumbs": ["BIBLICA", "04. Vangeli", "Commentari - Marco"],
        "node": NODE("Commentari - Marco", 4, {"triage": 2, "done": 1, "not_started": 1}), "dirs": [],
        "files": [FILE("Smith, Mark (2001).pdf", "triage", "b1"), FILE("Mark II.pdf", "triage", "b2"),
                  FILE("Lee, Mark III (1999).pdf", "done", "b3"), FILE("notes.doc", "not_started")]},
}
INDEX = {"available": True, "survey_date": "2026-12-07", "linked": {"02.Matteo-Saggi": "00. MATTEO/Saggi"},
         "books": {"b1": ["04. Vangeli/Commentari - Marco", "triage"], "b2": ["04. Vangeli/Commentari - Marco", "triage"],
                   "b3": ["04. Vangeli/Commentari - Marco", "done"]}}


def routes(page, posted):
    state = {"view": {**view(), "requests": []}, "prio": {}, "req": {}}

    def sources(route):
        from urllib.parse import parse_qs, urlparse
        q = {k: v[0] for k, v in parse_qs(urlparse(route.request.url).query).items()}
        if q.get("index"):
            body = INDEX
        else:
            lv = LEVELS[q.get("path", "")]
            body = {"available": True, "survey_date": "2026-12-07", "path": q.get("path", ""), **lv,
                    "files_total": len(lv["files"]), "files_truncated": False}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    def books(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(state["view"]))

    def priority(route):
        body = json.loads(route.request.post_data or "{}")
        posted.append(body)
        if body["scope"] == "path":                     # P8.26: an ask for a path not in the queue yet
            if body["priority"] == "inherit":
                state["req"].pop(body["path"], None)
            else:
                state["req"][body["path"]] = body["priority"]
        else:
            ids = [body["id"]] if body["scope"] == "book" else body["ids"]
            for i in ids:                               # b2 is the Marco waiting book, b4 the Saggi one
                state["prio"][i] = body["priority"]
        state["view"] = {**view(books_prio=state["prio"].get("b2"), folder_prio=state["prio"].get("b4")),
                         "requests": [{"path": k, "priority": v, "updated_at": 1765390000} for k, v in sorted(state["req"].items())]}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(state["view"]))
    page.route("**/api/sources*", sources)
    page.route("**/admin/api/books", books)
    page.route("**/admin/api/priority", priority)


def test_without_the_worker_the_tree_shows_the_map_alone(open_page):
    p = open_page()
    page = p.page
    calls = []
    page.on("request", lambda r: "/admin/api/" in r.url and calls.append(r.url))
    routes(page, [])
    page.goto(p.base + "/#/admin/sources")
    expect(page.locator(".card.src")).to_be_visible(timeout=15000)
    expect(page.locator(".ot-note")).to_contain_text("Cloudflare")
    expect(page.locator(".sr-dir")).to_have_count(2)
    assert calls == []


def test_one_tree_with_ocr_state_and_priority(open_page):
    p = open_page()
    page = p.page
    page.add_init_script("localStorage.setItem('biblica.workerApi', '1'); localStorage.setItem('biblica.chat.lang', '\"vi\"')")
    posted = []
    routes(page, posted)
    page.goto(p.base + "/#/admin/sources")
    card = page.locator(".card.src")
    expect(card.locator(".sr-dir")).to_have_count(2, timeout=15000)
    # one card, one legend: no separate OCR queue section any more
    expect(page.locator(".ot-sum, #ot-tree, .ot-card")).to_have_count(0)
    expect(card.locator(".src-legend")).to_contain_text("Đang OCR")
    expect(card.locator(".src-legend")).to_contain_text("Chờ OCR")
    expect(card.locator(".src-legend")).to_contain_text("Chưa xử lý")
    # the root folds the queue in: b1..b3 by the index, b4 and b5 by their linked folder
    vang = card.locator('.sr-dir[data-folder="04. Vangeli"]')
    expect(vang).to_contain_text("2 sách chờ OCR · còn 580 trang")
    matteo = card.locator('.sr-dir[data-folder="00. MATTEO"]')
    expect(matteo).to_contain_text("2 tệp")
    expect(matteo.locator("select[data-prio]")).to_have_value("skip")
    assert page.evaluate("window.__xss") is None
    # a whole OneDrive folder's priority at once
    matteo.locator("select[data-prio]").select_option("high")
    expect(page.locator("#toast")).to_contain_text("Đã lưu")
    expect(card.locator('.sr-dir[data-folder="00. MATTEO"] select[data-prio]')).to_have_value("high")
    # drill down to the books: state, progress, updated time, ETA, priority
    vang.locator("a.sr-name").click()
    card.locator('.sr-dir[data-folder="04. Vangeli/Commentari - Marco"] a.sr-name').click()
    b1 = card.locator('.sr-file[data-book="b1"]')
    expect(b1).to_contain_text("Đang OCR 120/400")
    expect(b1).to_contain_text("cập nhật")
    expect(b1.locator(".sr-prog")).to_have_count(1)
    expect(card.locator('.sr-file[data-book="b3"]')).to_contain_text("Đã có trong thư viện")
    card.locator('.sr-file[data-book="b2"] select[data-prio]').select_option("high")
    expect(card.locator('.sr-file[data-book="b2"] select[data-prio]')).to_have_value("high")
    assert posted[-1] == {"scope": "book", "id": "b2", "priority": "high"}
    assert posted[0] == {"scope": "book", "id": "b4", "priority": "high"}       # one waiting book in that folder
    assert posted[1] == {"scope": "path", "path": "00. MATTEO", "priority": "high"}  # and an ask for the rest of it
    # the legend filters the rows; search finds a book in the folders below
    page.click('.src-legend [data-st="done"]')
    expect(card.locator(".sr-file")).to_have_count(1)
    page.goto(p.base + "/#/admin/sources")
    # wait for the root redraw (a hash change only): typing into the old view's box would be lost
    expect(card.locator(".sr-dir")).to_have_count(2)
    expect(card.locator(".src-f.on")).to_have_count(0)
    page.fill("#src-q", "mark ii")
    expect(card.locator(".sr-hits .sr-file")).to_have_count(2)
    p.shot("admin-sources-one-tree")


def test_a_folder_or_file_not_in_the_queue_can_be_asked_for(open_page):
    """P8.26: every folder and book file has a priority picker; on one with nothing queued it stores an ask
    for the path (the intake brings the books in), shown under it and inherited below it."""
    p = open_page()
    page = p.page
    page.add_init_script("localStorage.setItem('biblica.workerApi', '1'); localStorage.setItem('biblica.chat.lang', '\"vi\"')")
    posted = []
    routes(page, posted)
    page.goto(p.base + "/#/admin/sources")
    card = page.locator(".card.src")
    f = card.locator(".sr-file").first
    sel = f.locator("select[data-prio]")
    expect(sel).to_have_value("inherit", timeout=15000)
    expect(sel).to_contain_text("Chưa yêu cầu OCR")
    sel.select_option("high")
    expect(page.locator("#toast")).to_contain_text("hàng đợi")
    expect(card.locator(".sr-file").first.locator(".sr-ask")).to_contain_text("Đã yêu cầu OCR (Cao)")
    assert posted == [{"scope": "path", "path": "readme " + H + ".txt", "priority": "high"}]
    card.locator(".sr-file").first.locator("select[data-prio]").select_option("inherit")
    expect(card.locator(".sr-file").first.locator(".sr-ask")).to_have_count(0)
    assert page.evaluate("window.__xss") is None
