"""The views of the web UI for the responsive tests (P8.3m): each one brings a fresh page to a
state worth checking on a small screen. Used by test_responsive.py and by `probe` below.

    uv run --with playwright==1.57.0 python tools/webapp/e2e/views.py http://127.0.0.1:8795 before
    # writes build/e2e/responsive/<label>/<device>/<view>.png and audit.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[3]
# hide what changes from run to run (timings, carets, animations) so screenshots compare
STABLE = ("#rcount .rtime, .msg-tools .small, .msg-status .el { visibility: hidden !important }"
          " * { caret-color: transparent !important; transition: none !important; animation: none !important }")


def _ready(page, library=True):
    page.wait_for_selector("#side-status .dot.ok" if library else "#side-status .dot", state="attached", timeout=60000)


def _results(page, base, q="mc 4,13"):
    page.goto(base + "/#/search?q=" + quote(q))
    _ready(page)
    page.wait_for_selector("#results .hit", timeout=60000)


def _book(page, base):
    _results(page, base)
    page.locator("#results .hit .hit-s").first.click()
    page.wait_for_url(re.compile(r"book="))
    page.wait_for_selector("#strip .pg[data-state=on] img", timeout=60000)
    if page.locator("[data-wtab=book]").is_visible():
        page.click("[data-wtab=book]")


def v_search_empty(page, base):
    page.goto(base + "/#/search")
    _ready(page)


def v_results(page, base):
    _results(page, base)


def v_filters(page, base):
    _results(page, base)
    page.click("#fbtn")
    page.wait_for_selector("#fpop", state="visible")


def v_book(page, base):
    _book(page, base)


def v_book_spread(page, base):
    _book(page, base)
    if page.locator("#b-spread").is_visible():
        page.click("#b-spread")
        page.wait_for_selector("#strip.spread")


def v_book_zoom(page, base):
    _book(page, base)
    for _ in range(3):
        if page.locator("#zin").is_visible():
            page.click("#zin")
        else:                                       # P8.3s: a narrow Book pane: zoom is in the ⋯ menu
            page.click(".rd-more summary")
            page.click("[data-act=zin]")
    page.wait_for_timeout(300)


def v_page_tools(page, base):
    _book(page, base)
    page.click(".rd-more summary")                  # P8.3s: the toolbar's ⋯ menu
    page.click("[data-sec-open=cite]")
    page.wait_for_selector("#raside.open")
    page.wait_for_timeout(300)


def v_citations(page, base):
    """P7.1: the Book section of the page tools, with the citation lists loaded."""
    _book(page, base)
    page.click(".rd-more summary")
    page.click("[data-sec-open=info]")
    page.wait_for_selector("#raside.open")
    page.wait_for_selector("#citebox[data-done] .label", timeout=30000)
    page.wait_for_selector("#citebox .spinner", state="detached", timeout=30000)
    page.wait_for_timeout(300)


def v_ask_empty(page, base):
    page.goto(base + "/#/ask")
    _ready(page)
    page.wait_for_selector("#chat-input")


def v_ask_long(page, base):
    v_ask_empty(page, base)
    page.fill("#chat-input", "long answer please")
    page.press("#chat-input", "Enter")
    page.wait_for_selector(".msg.asst [data-copy]", timeout=60000)


def v_ask_cite(page, base):
    v_ask_long(page, base)
    page.locator(".msg.asst .cite-chip").first.click()
    page.wait_for_selector("#rd .rd-title", state="visible")      # P8.3q: the workspace Reader
    page.wait_for_timeout(500)


def v_ask_focus(page, base):
    v_ask_long(page, base)
    page.focus("#chat-input")


def v_settings(page, base):
    page.goto(base + "/#/settings")
    _ready(page)
    page.wait_for_selector(".settings")


def v_verse(page, base):
    page.goto(base + "/#/verse?ref=" + quote("Mk 4,26-29"))
    _ready(page)
    page.wait_for_selector("#vtitle")
    page.wait_for_timeout(800)


def v_bible(page, base):
    """P8.36: the parallel chapter."""
    page.goto(base + "/#/bible?book=Ps&ch=51&v=wlc,web_c,kjv")
    _ready(page)
    page.wait_for_selector("#bb-ch")
    page.wait_for_timeout(300)


def v_dock(page, base):
    """Biblica AI beside the results, or its tab on a narrow screen."""
    _results(page, base)
    for sel in (".ws-tabs [data-wtab=ask]", "#tabbar [data-bt=ask]", "#panes [data-pane=chat][aria-pressed=false]", ".rail-chat"):
        if page.locator(sel).is_visible():
            page.click(sel)
            break
    page.wait_for_selector("#chat-input")


def open_menu(page):
    """On a phone VI/EN, the theme, Verse workspace and Settings are in the header's menu."""
    if page.locator("#side-more").is_visible():
        page.click("#side-more")
        page.wait_for_selector("#side-pan [data-uilang=vi]", state="visible")


def v_vi(page, base):
    _results(page, base)
    open_menu(page)
    page.click("[data-uilang=vi]")
    page.wait_for_timeout(300)


def v_menu(page, base):
    """The header's menu open (on wider screens: the sidebar as it is)."""
    _results(page, base)
    open_menu(page)


VIEWS = {n[2:]: f for n, f in globals().items() if n.startswith("v_")}


def probe(base, label, devices=None, views=None, dark=False):
    from playwright.sync_api import sync_playwright
    from responsive import DESKTOPS, DEVICES, audit, open_device, problems
    out = ROOT / "build" / "e2e" / "responsive" / label
    report = {}
    with sync_playwright() as pw:
        browsers = {}
        for dev in devices or DEVICES:
            for view in views or VIEWS:
                ctx, page = open_device(pw, dev, "dark" if dark else "light", browsers=browsers)
                if dark:                     # the app is light unless dark is chosen (theme.js)
                    ctx.add_init_script("try { localStorage.setItem('biblica.theme', 'dark') } catch (e) {}")
                errs = []
                page.on("pageerror", lambda e: errs.append(str(e)))
                try:
                    VIEWS[view](page, base)
                    page.wait_for_timeout(250)
                    res = audit(page)
                    (out / dev).mkdir(parents=True, exist_ok=True)
                    page.add_style_tag(content=STABLE)
                    page.screenshot(path=str(out / dev / f"{view}.png"))
                    report[f"{dev}/{view}"] = {"problems": problems(res), "errors": errs}
                    print(dev, view, {k: (len(v) if isinstance(v, list) else v) for k, v in problems(res).items()}, errs or "", flush=True)
                except Exception as e:  # noqa: BLE001  a probe: record and go on
                    report[f"{dev}/{view}"] = {"fail": str(e)[:300]}
                    print(dev, view, "FAIL", str(e)[:200], flush=True)
                finally:
                    ctx.close()
        for b in browsers.values():
            b.close()
    (out / "audit.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return report


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    from responsive import DESKTOPS as DESKTOPS_
    a = sys.argv[1:]
    devs = None if len(a) < 3 or a[2] == "all" else list(DESKTOPS_) if a[2] == "desktop" else a[2].split(",")
    probe(a[0], a[1], devices=devs,
          views=a[3].split(",") if len(a) > 3 else None, dark=len(a) > 4 and a[4] == "dark")
