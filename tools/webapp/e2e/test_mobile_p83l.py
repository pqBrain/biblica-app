"""Phone journeys of the P8.3l UI: thumbs feedback, the history opt-out and every /admin tab, on
WebKit iPhone 320 / 375 / 430 px and a Pixel (Chromium), with the P8.3m checks
(responsive.py): no sideways scroll, nothing outside the viewport, content clear of the
safe-area insets, tap targets of 40 px, text of 14 px, and the comment box above the keyboard.

The chat page is audited only on the P8.3l elements (feedback row, history note); the rest of
the chat layout belongs to P8.3m's own journeys. /admin is audited whole. Screenshots go to
build/e2e/<label>/mobile-*.png.
"""
from __future__ import annotations

import re

import pytest
from conftest import SHOTS
from playwright.sync_api import expect

R = pytest.importorskip("responsive", reason="tools/webapp/e2e/responsive.py (P8.3m) not present")

PHONES = ["iphone-se", "iphone-se3", "iphone-15-max", "pixel-7"]   # 320, 375, 430, 412 px
MINE = re.compile(r"msg-fb|fb-|data-fb|chat-save|chat-nosave|chat-save-note")
KEYBOARD = 300


@pytest.fixture(scope="module")
def p83l_browsers(pw):
    made: dict = {}
    yield made
    for b in made.values():
        b.close()


def _open(pw, browsers, dev):
    """A device page (conftest's `pw` driver); console errors recorded; skip if WebKit cannot start."""
    try:
        ctx, page = R.open_device(pw, dev, keyboard=True, browsers=browsers)
    except Exception as e:  # noqa: BLE001  a runner without the WebKit system libraries
        pytest.skip(f"{R.DEVICES[dev][1]} does not start here: {str(e)[:200]}")
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    return ctx, page, errors


def mine(res: dict) -> dict:
    """Keep only the problems on the P8.3l elements."""
    out = {k: v for k, v in res.items() if k in ("vw", "vh")}
    for k, v in res.items():
        if k in ("vw", "vh"):
            continue
        if k == "hscroll":
            out[k] = v
        else:
            out[k] = [x for x in v if MINE.search(x)]
    return out


def shot(page, name):
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.add_style_tag(content=".msg-tools .small, .msg-status .el { visibility: hidden !important }"
                               " * { caret-color: transparent !important; transition: none !important; animation: none !important }")
    page.screenshot(path=str(SHOTS / f"mobile-{name}.png"), full_page=False)


def need_fake(server):
    if not server["fake_chat"]:
        pytest.skip("the chat tests need the fake CLI (no E2E_BASE)")


@pytest.mark.parametrize("dev", PHONES)
def test_phone_feedback_and_opt_out(pw, p83l_browsers, server, dev):
    need_fake(server)
    ctx, page, errors = _open(pw, p83l_browsers, dev)
    try:
        page.goto(server["base"] + "/#/ask")
        page.wait_for_selector("#chat-input")
        expect(page.locator("#chat-save")).to_be_visible()
        page.locator("#chat-save").scroll_into_view_if_needed()
        R.assert_clean(mine(R.audit(page)), f"{dev} chat note")
        page.fill("#chat-input", f"Mobile journey {dev}: who is Marcus?")
        page.press("#chat-input", "Enter")
        fb = page.locator(".msg.asst .msg-fb").last
        expect(fb).to_be_visible(timeout=30000)
        fb.scroll_into_view_if_needed()
        R.assert_clean(mine(R.audit(page)), f"{dev} thumbs")
        fb.locator("[data-r='1']").tap()
        box = page.locator(".msg.asst .fb-text").last
        expect(box).to_be_visible()
        box.tap()
        R.fake_keyboard(page, KEYBOARD)
        box.scroll_into_view_if_needed()
        bb = box.bounding_box()
        vv = page.evaluate("({h: visualViewport.height, t: visualViewport.offsetTop})")
        assert bb and bb["y"] >= vv["t"] - 1 and bb["y"] + bb["height"] <= vv["t"] + vv["h"] + 1, (bb, vv)
        # and not under the input form or the list's edges (the whole box can be read)
        lim = page.evaluate("""(() => { const l = document.querySelector('#chat-list').getBoundingClientRect(),
            fe = document.querySelector('#chat-form'), f = fe.getBoundingClientRect(), shown = f.height > 0 && getComputedStyle(fe).display !== 'none'; return {top: l.top, bottom: shown ? Math.min(l.bottom, f.top) : l.bottom} })()""")
        assert bb["y"] >= lim["top"] - 1 and bb["y"] + bb["height"] <= lim["bottom"] + 1, (bb, lim)
        assert page.evaluate("parseFloat(getComputedStyle(document.querySelector('.fb-text')).fontSize)") >= 16
        R.assert_clean(mine(R.audit(page)), f"{dev} comment with keyboard")
        shot(page, f"{dev}-feedback-keyboard")
        R.fake_keyboard(page, None)
        box.fill("ngắn gọn")
        page.locator(".msg.asst [data-fbsend]").last.tap()
        expect(page.locator(".msg.asst .msg-fb").last).to_contain_text(re.compile("sent|Đã gửi"))
        # the opt-out: checked, then a new answer has no feedback row
        page.locator("#chat-nosave").check()
        expect(page.locator("#chat-save-note")).to_contain_text(re.compile("off|tắt"))
        page.locator("#chat-save").scroll_into_view_if_needed()
        R.assert_clean(mine(R.audit(page)), f"{dev} opt-out")
        shot(page, f"{dev}-optout")
        assert not errors, errors
    finally:
        ctx.close()


TABS = ["ai", "usage", "logs", "hist"]


@pytest.mark.parametrize("dev", PHONES + ["iphone-15-land"])
def test_phone_admin_every_tab(pw, p83l_browsers, server, dev):
    ctx, page, errors = _open(pw, p83l_browsers, dev)
    try:
        page.goto(server["base"] + "/admin")
        expect(page.locator("#who")).to_have_text("local")
        for tab in TABS:
            page.locator(f"[data-tab={tab}]").tap()
            expect(page.locator(f"[data-tab={tab}][aria-selected=true]")).to_be_visible()
            page.wait_for_timeout(300)
            R.assert_clean(R.audit(page), f"{dev} /admin {tab} top")
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(150)
            R.assert_clean(R.audit(page), f"{dev} /admin {tab} bottom")
            page.evaluate("window.scrollTo(0, 0)")
            shot(page, f"{dev}-admin-{tab}")
        # the key field stays visible with the keyboard open, and is 16 px (no iOS zoom)
        page.locator("[data-tab=ai]").tap()
        key = page.locator("[data-kp=anthropic] input.key")
        key.wait_for()
        page.evaluate("document.querySelector('input.key').scrollIntoView({block: 'end'})")   # low on screen
        key.tap()
        R.fake_keyboard(page, KEYBOARD)
        bb = key.bounding_box()
        vv = page.evaluate("({h: visualViewport.height, t: visualViewport.offsetTop})")
        assert bb and bb["y"] + bb["height"] <= vv["t"] + vv["h"] + 1, (bb, vv)
        assert page.evaluate("parseFloat(getComputedStyle(document.querySelector('input.key')).fontSize)") >= 16
        shot(page, f"{dev}-admin-key-keyboard")
        assert not errors, errors
    finally:
        ctx.close()
