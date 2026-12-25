"""Phone and tablet layout fixes, on Chromium with touch (`has_touch`, `is_mobile`).

Runs without the real library: a module server with three small books made here (one PDF needs
fpdf2; without it the tests that open a book skip). The Bible texts, the server status and the
app version are answered by the test where a case needs them. A long press cannot be made in a
headless browser, so the selection test sets the selection the way a long press leaves it: the
selection changes and no mouse event follows.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

import pytest
from conftest import HERE, ROOT, _free_port, _status
from playwright.sync_api import expect

EXE = os.environ.get("E2E_CHROMIUM", "/opt/pw-browsers/chromium")
TEXT = "Il seme cresce da sé, hạt giống, seed (Mc 4,{v}). Page {i} of {t}."


def _front(**kw) -> str:
    return "---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in kw.items()) + "---\n\n"


def _library(d) -> bool:
    """Three books of Mark; True when the PDFs could be written too."""
    try:
        from fpdf import FPDF
    except ImportError:
        FPDF = None
    d.mkdir(parents=True)
    for bid, au, title, year, lang in [("aaaa00000001", "Rossi, A.", "Marco", "2001", "it"),
                                       ("cccc00000003", "Smith, J.", "Mark", "1998", "en")]:
        name = f"{au}, {title} ({year}).pdf"
        if FPDF:
            p = FPDF()
            p.set_font("Helvetica", size=14)
            for i in range(1, 9):
                p.add_page()
                p.multi_cell(0, 8, f"Page {i}. " + "Il seme cresce da se (Mc 4,28). " * 8)
            p.output(str(d / name))
        md = _front(book_id=bid, author=[au], title=title, year=year, lang=lang, gospel=["Mark"], source=f"Commentari - Marco/{name}")
        for i in range(1, 9):
            md += f"<!-- p. {i + 8} | pdf {i} -->\n## Mc 4,28\n\n{TEXT.format(v=28, i=i, t=title)}\n\n"
        (d / (name + ".md")).write_text(md, encoding="utf-8")
    body = "\n\n".join(f"Đoạn {i}: Chúa Giêsu nói về hạt giống (Mc 4,{i % 30 + 1})." for i in range(1, 300))
    (d / "Nguyen, B., Mark (2022) VIET.docx.md").write_text(
        _front(book_id="bbbb00000002", author=["Nguyen, B."], title="Mark", year="2022", lang="vi", gospel=["Mark"],
               kind="docx", source="Commentari - Marco/Nguyen, B., Mark (2022) VIET.docx") + body + "\n", encoding="utf-8")
    return FPDF is not None


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("phone")
    pdf = _library(tmp / "lib" / "Commentari - Marco")
    port = _free_port()
    fake = HERE / "fake_claude.py"
    fake.chmod(0o755)
    env = {**os.environ, "BIBLICA_LIBRARY": str(tmp / "lib"), "BIBLICA_PDF_ROOTS": str(tmp / "lib"),
           "BIBLICA_CATALOG": str(tmp / "no-catalog.sqlite"), "BIBLICA_INDEX": str(tmp / "idx.sqlite"),
           "BIBLICA_REF_INDEX_FILE": str(tmp / "idx.refs.sqlite"), "BIBLICA_LOG_DIR": str(tmp / "logs"),
           "BIBLICA_ADMIN_CONFIG": str(tmp / "admin.json"), "BIBLICA_KEYSTORE": "file:" + str(tmp / "keys"),
           "BIBLICA_CHAT_STATE": str(tmp / "chat"), "BIBLICA_CHAT_LOG": str(tmp / "chat.jsonl"),
           "BIBLICA_WEB_CONFIG": str(tmp / "web.json"), "BIBLICA_UPDATE_DIR": str(tmp / "update"),
           "BIBLICA_REPORTS": str(tmp / "reports.jsonl"), "BIBLICA_CHAT_CLAUDE": str(fake),
           "BIBLICA_WEB_PARENT_PID": str(os.getpid())}
    log = open(tmp / "server.log", "w")
    proc = subprocess.Popen([sys.executable, str(ROOT / "tools/webapp/server.py"), "--port", str(port), "--no-preload"],
                            env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(150):
        if _status(base):
            break
        if proc.poll() is not None:
            pytest.fail((tmp / "server.log").read_text()[-2000:])
        time.sleep(0.2)
    yield {"base": base, "pdf": pdf}
    proc.terminate()
    proc.wait(10)
    log.close()


@pytest.fixture(scope="module")
def chromium(pw):
    try:
        b = pw.chromium.launch()
    except Exception:  # noqa: BLE001  the preinstalled Chromium is another build than Playwright's
        b = pw.chromium.launch(executable_path=EXE)
    yield b
    b.close()


@pytest.fixture
def phone(chromium, site):
    """A touch page of the given size, Vietnamese interface; page errors fail the test."""
    made, errors = [], []

    def make(w=375, h=812):
        ctx = chromium.new_context(viewport={"width": w, "height": h}, has_touch=True, is_mobile=True, service_workers="block")
        ctx.add_init_script("if (!localStorage.getItem('biblica.chat.lang')) localStorage.setItem('biblica.chat.lang', '\"vi\"')")
        made.append(ctx)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        return page
    yield make
    for c in made:
        c.close()
    assert not errors, errors


def go(page, site, hash_="#/search", wait=None):
    page.goto(site["base"] + "/" + hash_)
    page.wait_for_selector("#side-status .dot", state="attached", timeout=30000)
    if wait:
        page.wait_for_selector(wait, timeout=30000)
    return page


def book(page, site):
    if not site["pdf"]:
        pytest.skip("fpdf2 not installed: no PDF to open")
    return go(page, site, "#/read?book=aaaa00000001&pdf=5", "#strip .pg[data-state=on] img")


def fits(page, sel):
    """The words of this control are inside it."""
    w = page.eval_on_selector(sel, "e => [e.scrollWidth, e.clientWidth]")
    assert w[0] <= w[1] + 1, (sel, w)


def height(page, sel):
    return page.locator(sel).first.bounding_box()["height"]


def font(page, sel):
    return page.eval_on_selector(sel, "e => parseFloat(getComputedStyle(e).fontSize)")


def test_menu_names_library_sources_in_vietnamese(phone, site):
    page = go(phone(), site)
    page.click("#side-more")
    expect(page.locator("#side-pan a[data-nav=sources] .nl")).to_have_text("Nguồn sách")


def test_pinch_zoom_is_not_the_keyboard(phone, site):
    page = go(phone(), site, wait="#q")
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 1.6})
    page.wait_for_function("visualViewport.scale > 1.5")
    page.wait_for_timeout(300)
    assert not page.evaluate("document.documentElement.classList.contains('kb')")
    expect(page.locator("#tabbar")).to_be_visible()


def test_menu_scrolls_on_a_short_landscape_screen(phone, site):
    page = phone(812, 375)                               # an iPhone on its side

    def status(route):
        r = route.fetch()
        route.fulfill(response=r, json={**r.json(), "signed_in": True, "data_version": "index-20261220T0101", "app_version": "0.1.61"})
    page.route("**/api/status", status)
    book(page, site)                                     # a book open: the menu has "report" too
    page.click("#side-more")
    out = page.locator("#side-pan .st-out")
    out.scroll_into_view_if_needed()
    bb = out.bounding_box()
    assert bb["y"] + bb["height"] <= 375, bb


@pytest.mark.parametrize("w,h", [(932, 430), (1024, 768)])
def test_search_button_keeps_its_words_on_a_tablet(phone, site, w, h):
    page = go(phone(w, h), site, wait="#qgo")
    fits(page, "#qgo")


def test_settings_test_button_fits_a_narrow_phone(phone, site):
    page = go(phone(320, 568), site, "#/settings", "#st-test")
    fits(page, "#st-test")


def test_citation_box_fits_a_narrow_phone(phone, site):
    page = book(phone(320, 568), site)
    page.click(".rd-more summary")
    page.click(".xm-pop [data-sec-open=cite]")
    page.wait_for_selector("#c-style")
    card = page.locator("#cite").bounding_box()
    sel = page.locator("#c-style").bounding_box()
    assert sel["x"] + sel["width"] <= card["x"] + card["width"] + 1, (sel, card)
    fits(page, "#cp-full")
    fits(page, "#cp-short")


TEXTS = {"sblgnt": ("SBLGNT", "grc"), "vulg": ("Vulgata Clementina", "la")}


def fake_bible(route):
    av = [{"version": k, "name": n, "lang": lang, "title": n, "books": ["Mark"], "attribution": n, "licence": "CC"}
          for k, (n, lang) in TEXTS.items()]
    rows = [{"cells": {k: [{"osis": f"Mark.4.{n}", "book": "Mark", "chapter": 4, "verse": n, "text": "Et dicebat"}] for k in TEXTS}}
            for n in range(1, 4)]
    route.fulfill(json={"book": "Mark", "chapter": 4, "rows": rows, "anchor": "sblgnt", "missing": [], "versions": av, "available": av,
                        "books": [{"book": "Mark", "name": "Công Vụ Tông Đồ", "part": "nt", "chapters": list(range(1, 17))}],
                        "prev": ["Mark", 3], "next": ["Mark", 5]})


def bible(page, site):
    page.route("**/api/bible_chapter*", fake_bible)
    return go(page, site, "#/bible?book=Mark&ch=4", ".bb-row")


@pytest.mark.parametrize("w", [320, 375])
def test_bible_book_name_takes_the_room_on_a_phone(phone, site, w):
    page = bible(phone(w, 700), site)
    bar = page.locator(".bb-bar").first.bounding_box()
    nxt = page.locator(".bb-bar .bb-next").first.bounding_box()
    assert bar["x"] + bar["width"] - (nxt["x"] + nxt["width"]) <= 2, (nxt, bar)


def test_bible_remove_and_credits_on_a_tablet(phone, site):
    page = bible(phone(768, 1024), site)
    bb = page.locator(".bb-x").first.bounding_box()
    assert bb["width"] >= 40 and bb["height"] >= 40, bb
    assert font(page, ".bb-foot") >= 14


def test_verse_book_titles_are_not_squeezed_beside_the_reader(phone, site):
    page = go(phone(932, 430), site, "#/verse?ref=Mc+4%2C28", ".vbook")
    page.locator(".vbook .pp a").first.click()
    page.wait_for_url(re.compile("book="))
    expect(page.locator("#rd")).to_be_visible()
    page.wait_for_timeout(300)
    widths = page.eval_on_selector_all(".vbook .t", "es => es.map(e => Math.round(e.getBoundingClientRect().width))")
    assert widths and min(widths) >= 150, widths


def test_verse_view_controls_are_touch_sized(phone, site):
    page = go(phone(768, 1024), site, "#/verse?ref=Mc+4%2C28", ".vbook")
    assert height(page, ".vview .vseg button") >= 40
    assert height(page, ".vview a.vlink") >= 40
    assert font(page, ".vview .vseg-l") >= 14


def test_chat_history_back_button_text_on_a_tablet(phone, site):
    page = go(phone(768, 1024), site, "#/ask", "#chat-input")
    page.click("#chat-hist")
    page.wait_for_selector(".hist-head .btn")
    assert font(page, ".hist-head .btn") >= 14


def test_a_new_release_waits_for_an_unsent_question(phone, site):
    page = phone()
    live = {"v": "0.1.1"}

    def index(route):
        r = route.fetch()
        route.fulfill(response=r, body=re.sub(r'<meta name="biblica-app" content="[^"]*">',
                                              '<meta name="biblica-app" content="0.1.1">', r.text()))
    page.route(re.compile(r"^https?://[^/]+/(\?.*)?$"), index)
    page.route(re.compile(r"/api/version(\?.*)?$"), lambda r: r.fulfill(json={"app_version": live["v"]}))
    go(page, site, "#/ask", "#chat-input")
    page.fill("#chat-input", "Dụ ngôn hạt giống nghĩa là gì?")
    page.evaluate("window.__stay = 1; document.activeElement.blur()")
    page.click("#tabbar [data-bt=res]")                  # looks something up; the question is not sent
    live["v"] = "9.9.9"
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(1200)
    assert page.evaluate("window.__stay") == 1, "the page reloaded and the question is gone"
    assert page.input_value("#chat-input")
    # the box emptied: the release is taken at the next look
    page.evaluate("document.querySelector('#chat-input').value = ''; document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_function("window.__stay === undefined", timeout=15000)


def test_words_selected_by_long_press_offer_biblica_ai(phone, site):
    page = book(phone(), site)
    page.click(".rd-more summary")
    page.click(".xm-pop [data-act=mode-text]")
    page.wait_for_selector("#text .blk")
    page.evaluate("""() => { const el = [...document.querySelectorAll('#text .blk')].find(p => p.textContent.includes('seme'));
      const r = document.createRange(); r.selectNodeContents(el); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }""")
    expect(page.locator("#rp-float")).to_be_visible(timeout=3000)
    page.locator("#rp-float").tap()
    expect(page.locator("#chat-input")).to_have_value(re.compile("seme"))
