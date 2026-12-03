"""Desktop layout guard (P8.3o): the phone tab bar never shows beside the desktop sidebar.

Field bug (Windows 11 PC, Edge, app 0.1.9, ~1850 px window, Settings with Ask docked): the
Search / Book / Ask bar of the phone layout showed unstyled at the bottom left. touch.css, the
last stylesheet and the only one that hides the bar, had failed to load: the 0.1.9 server kept
socketserver's listen backlog of 5, and a busy Windows machine resets the overflow of a page
load's burst of connections. P8.5m raised the backlog to 128; P8.3o makes the page itself safe:
an inline rule in index.html hides the bar and the phone menu button at 768 px and up whatever
stylesheet loads, and main.js fetches a failed stylesheet again (up to three times).

Cases: 1920x1080 and 1366x768, device scale 1 / 1.25 / 1.5, EN and VI, Settings with Ask docked:
the bar and the menu button are hidden, sidebar, page and dock do not overlap, no sideways
scroll. Then touch.css (and app.css) refused once (healed by the re-fetch) and touch.css refused
every time (the inline rule alone), and a phone still gets its bar.
"""
from __future__ import annotations

import json

import pytest
from conftest import SHOTS

SIZES = [(1920, 1080), (1366, 768)]
SCALES = [1, 1.25, 1.5]
LANGS = ["en", "vi"]
CASES = [(w, h, s, lang) for (w, h) in SIZES for s in SCALES for lang in LANGS]

MEASURE = """() => {
  const box = sel => { const e = document.querySelector(sel); if (!e) return null;
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return { x: r.x, y: r.y, w: r.width, h: r.height, display: cs.display, visibility: cs.visibility }; };
  return { tabbar: box('#tabbar'), more: box('#side-more'), side: box('nav.side'), view: box('#view'),
           dock: box('#dock'), chatOn: document.querySelector('#shell').classList.contains('chat-on'),
           sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth,
           sh: document.documentElement.scrollHeight, ch: document.documentElement.clientHeight };
}"""


def _context(browser, w, h, scale, lang):
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale)
    ctx.add_init_script(
        "try { localStorage.setItem('biblica.ui', %s); localStorage.setItem('biblica.chat.lang', %s) } catch (e) {}"
        % (json.dumps(json.dumps({"chat": True})), json.dumps(json.dumps(lang))))
    return ctx


def _open_settings(ctx, base, errors, failed_ok=False):
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("console", lambda m: m.type == "error" and not (failed_ok and "Failed to load resource" in m.text)
            and errors.append(f"console: {m.text}"))
    return page


def _go(page, base):
    page.goto(base + "/#/settings", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector("#side-status .dot", state="attached", timeout=30000)
    page.wait_for_selector("#view .settings, #view h1", timeout=30000)
    page.wait_for_timeout(300)


def _overlap(a, b) -> float:
    dx = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    dy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return max(dx, 0) * max(dy, 0)


def _assert_desktop(m, w):
    assert m["tabbar"]["display"] == "none" and m["tabbar"]["h"] == 0, f"phone tab bar shown: {m['tabbar']}"
    assert m["more"]["display"] != "none", f"the top bar's menu button is missing: {m['more']}"   # P8.3s: on every width
    assert m["side"]["display"] != "none" and m["side"]["w"] > 40, f"sidebar missing: {m['side']}"
    assert m["chatOn"] and m["dock"]["w"] > 200, f"Ask not docked: {m['dock']}"
    for a, b in (("side", "view"), ("view", "dock"), ("side", "dock")):
        assert _overlap(m[a], m[b]) < 1, f"{a} overlaps {b}: {m[a]} / {m[b]}"
    assert m["dock"]["x"] + m["dock"]["w"] <= w + 1, f"dock past the right edge: {m['dock']}"
    assert m["sw"] <= m["cw"], f"sideways scroll: {m['sw']} > {m['cw']}"


@pytest.mark.parametrize("w,h,scale,lang", CASES, ids=[f"{w}x{h}-dpr{s}-{lg}" for w, h, s, lg in CASES])
def test_desktop_settings_no_tabbar(browser, server, w, h, scale, lang):
    errors: list[str] = []
    ctx = _context(browser, w, h, scale, lang)
    try:
        page = _open_settings(ctx, server["base"], errors)
        _go(page, server["base"])
        assert page.evaluate("document.documentElement.lang || ''") in ("", lang, "en", "vi")
        assert page.locator("[data-uilang=%s]" % lang).get_attribute("aria-pressed") == "true"
        _assert_desktop(page.evaluate(MEASURE), w)
        if scale == 1.25 and lang == "en":
            SHOTS.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(SHOTS / f"p83o-settings-{w}x{h}.png"), full_page=True)
    finally:
        ctx.close()
    assert not errors, "\n".join(errors)


def _refuse(page, name, times):
    seen = {"n": 0}

    def handler(route, _req):
        seen["n"] += 1
        if times is None or seen["n"] <= times:
            route.abort("connectionreset")
        else:
            route.continue_()
    page.route(f"**/{name}?*", handler)
    return seen


@pytest.mark.parametrize("name", ["touch.css", "app.css"])
def test_failed_stylesheet_is_fetched_again(browser, server, name):
    """One refused stylesheet (the overflowed backlog of 0.1.9 on Windows): main.js fetches it
    again and the page ends as if nothing failed."""
    errors: list[str] = []
    ctx = _context(browser, 1850, 1000, 1.25, "en")
    try:
        page = _open_settings(ctx, server["base"], errors, failed_ok=True)
        seen = _refuse(page, name, 1)
        _go(page, server["base"])
        page.wait_for_function(
            """n => [...document.querySelectorAll('link[rel=stylesheet]')].some(l => (l.getAttribute('href') || '').startsWith(n + '?')
                 && (() => { try { return l.sheet.cssRules.length > 0 } catch (e) { return false } })())""",
            arg=name, timeout=10000)
        assert seen["n"] >= 2, f"{name} was not fetched again ({seen['n']} requests)"
        _assert_desktop(page.evaluate(MEASURE), 1850)
    finally:
        ctx.close()
    assert not errors, "\n".join(errors)


def test_touch_css_never_loads(browser, server):
    """touch.css refused every time: the inline rule of index.html alone keeps the phone bar hidden."""
    errors: list[str] = []
    ctx = _context(browser, 1850, 1000, 1.25, "en")
    try:
        page = _open_settings(ctx, server["base"], errors, failed_ok=True)
        seen = _refuse(page, "touch.css", None)
        _go(page, server["base"])
        page.wait_for_timeout(2500)                         # the three re-fetches (0.4 s, 0.8 s)
        assert seen["n"] == 4, f"expected the load and three re-fetches, got {seen['n']}"
        _assert_desktop(page.evaluate(MEASURE), 1850)
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / "p83o-touch-css-refused.png"), full_page=True)
    finally:
        ctx.close()
    assert not errors, "\n".join(errors)


def test_phone_keeps_its_tabbar(browser, server):
    """The inline guard stops at 768 px: a phone still gets its bottom bar, and no sidebar items."""
    ctx = browser.new_context(viewport={"width": 375, "height": 812}, device_scale_factor=2, is_mobile=True, has_touch=True)
    try:
        page = ctx.new_page()
        _go(page, server["base"])
        m = page.evaluate(MEASURE)
        assert m["tabbar"]["display"] == "grid" and m["tabbar"]["h"] > 40, m["tabbar"]
        assert abs(m["tabbar"]["y"] + m["tabbar"]["h"] - m["ch"]) < 2, f"bar not at the bottom: {m['tabbar']}"
        assert m["more"]["display"] != "none", m["more"]
    finally:
        ctx.close()
