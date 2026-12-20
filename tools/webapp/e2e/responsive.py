"""Responsive layout checks for the web UI (P8.3m), reusable by any Playwright test.

    from responsive import DEVICES, open_device, audit, assert_clean, fake_keyboard

    ctx, page = open_device(pw, "iphone-se", base)   # WebKit iPhone SE, notch insets emulated
    page.goto(base + "/#/search")
    assert_clean(audit(page), "search")               # fails with a readable list of problems

`audit(page)` measures the page as it is on screen and returns a dict of problems:

- `hscroll`: the page scrolls sideways (`scrollWidth > clientWidth`);
- `clipped`: a box that hides or scrolls its overflow is wider inside than outside (content cut
  off or a hidden sideways scroll), except the boxes meant to scroll sideways (`SIDE_SCROLL`), `overflow: clip` and ellipsis text;
- `outside`: visible elements whose visible part (after clipping by scrolling ancestors) lies
  outside the viewport, sideways for every element, up and down for fixed and sticky ones;
- `unsafe`: text or controls of a fixed or sticky element inside the emulated safe-area insets
  (status bar and notch, home indicator, landscape side insets);
- `small_tap`: buttons, links and inputs smaller than 40 x 40 px (`TAP`), counting an absolute
  `::before` that reaches past the box as tap area; links inside running
  text (`display: inline`) are exempt, as in WCAG 2.5.8;
- `small_text`: visible text set in less than 14 px (`MIN_TEXT`), page images excluded.

Safe areas cannot be emulated by the browsers, so the app reads them through CSS variables
(`--sa-t`, `--sa-r`, `--sa-b`, `--sa-l`, set from `env(safe-area-inset-*)` in app.css); a test
context overrides those variables with the insets of the device (`DEVICES[...]["insets"]`).

The on-screen keyboard cannot be opened either. `fake_keyboard(page, height)` replaces
`window.visualViewport` (before the app loads, see `open_device(..., keyboard=True)`) and then
shrinks it, the way iOS Safari does when the keyboard opens; layout.js follows visualViewport.
"""
from __future__ import annotations

import os

TAP = 40
# boxes meant to scroll sideways: the page toolbar, the Bible text table, the compare columns,
# the zoomed page strip, the search examples, code blocks and form fields
SIDE_SCROLL = ".rbar2, .bt, .cmp, .strip, .rd-text, .examples, .pl-tw, pre, code, input, select, textarea"
MIN_TEXT = 14

# name: Playwright descriptor, browser, safe-area insets (top, right, bottom, left) in CSS px
DEVICES = {
    "iphone-se":       ("iPhone SE", "webkit", (20, 0, 0, 0)),
    "iphone-se3":      ("iPhone SE (3rd gen)", "webkit", (20, 0, 0, 0)),
    "iphone-15":       ("iPhone 15", "webkit", (59, 0, 34, 0)),
    "iphone-15-max":   ("iPhone 15 Pro Max", "webkit", (59, 0, 34, 0)),
    "iphone-15-land":  ("iPhone 15 landscape", "webkit", (0, 59, 21, 59)),
    "pixel-7":         ("Pixel 7", "chromium", (24, 0, 0, 0)),
    "ipad":            ("iPad (gen 7)", "webkit", (24, 0, 20, 0)),
    "ipad-land":       ("iPad (gen 7) landscape", "webkit", (24, 0, 20, 0)),
}
# desktop widths: not audited (mouse pointer), screenshots must stay identical across P8.3m
DESKTOPS = {
    "desktop-1280": ({"viewport": {"width": 1280, "height": 800}}, "chromium", (0, 0, 0, 0)),
    "desktop-1440": ({"viewport": {"width": 1440, "height": 900}}, "chromium", (0, 0, 0, 0)),
}

_FAKE_VV = """
(() => {
  const t = new EventTarget();
  const st = { height: null, offsetTop: 0 };
  const vv = {
    get width() { return document.documentElement.clientWidth },
    get height() { return st.height == null ? window.innerHeight : st.height },
    get offsetTop() { return st.offsetTop }, get offsetLeft() { return 0 },
    get pageTop() { return window.scrollY + st.offsetTop }, get pageLeft() { return window.scrollX },
    get scale() { return 1 },
    addEventListener: t.addEventListener.bind(t), removeEventListener: t.removeEventListener.bind(t),
    dispatchEvent: t.dispatchEvent.bind(t), onresize: null, onscroll: null,
  };
  Object.defineProperty(window, 'visualViewport', { configurable: true, get: () => vv });
  window.__e2eKeyboard = (h, off) => {
    st.height = h == null ? null : window.innerHeight - h; st.offsetTop = off || 0;
    t.dispatchEvent(new Event('resize')); t.dispatchEvent(new Event('scroll'));
  };
})();
"""


def open_device(pw, name, color_scheme="light", keyboard=False, browsers=None):
    """A new context and page emulating device `name` (see DEVICES), with its safe-area insets
    applied through the CSS variables. `browsers` caches launched browsers by type."""
    desc, kind, ins = {**DEVICES, **DESKTOPS}[name]
    # P8.24: WebKit opens visible windows on macOS even headless (the owner saw them pop up while
    # working); BIBLICA_E2E_ENGINE=chromium runs every device in Chromium (the CI mac lane sets it)
    kind = os.environ.get("BIBLICA_E2E_ENGINE") or kind
    browsers = browsers if browsers is not None else {}
    if kind not in browsers:
        browsers[kind] = getattr(pw, kind).launch()
    ctx = browsers[kind].new_context(**(desc if isinstance(desc, dict) else pw.devices[desc]), color_scheme=color_scheme)
    css = ":root{--sa-t:%dpx!important;--sa-r:%dpx!important;--sa-b:%dpx!important;--sa-l:%dpx!important}" % ins
    ctx.add_init_script("""document.addEventListener('DOMContentLoaded', () => {
      const s = document.createElement('style'); s.id = 'e2e-insets'; s.textContent = %r;
      document.head.appendChild(s); });""" % css)
    if keyboard:
        ctx.add_init_script(_FAKE_VV)
    ctx._e2e_insets = ins  # noqa: SLF001  read by audit()
    return ctx, ctx.new_page()


def fake_keyboard(page, height, offset_top=0):
    """Open (height px) or close (None) the emulated keyboard; needs open_device(keyboard=True)."""
    page.evaluate("([h, o]) => window.__e2eKeyboard(h, o)", [height, offset_top])
    page.wait_for_timeout(150)


_AUDIT = r"""
([ins, TAP, MIN_TEXT, SIDE_SCROLL]) => {
  const [st, sr, sb, sl] = ins;
  const de = document.documentElement, vw = de.clientWidth, vh = window.innerHeight;
  const vvh = window.visualViewport ? window.visualViewport.height : vh;
  const out = { vw, vh, hscroll: de.scrollWidth > vw + 1 ? [de.scrollWidth, vw] : null,
                clipped: [], outside: [], unsafe: [], small_tap: [], small_text: [] };
  const seen = new Set();
  const name = el => {
    let s = el.tagName.toLowerCase();
    if (el.id) return s + '#' + el.id;
    const c = [...el.classList].slice(0, 2).join('.'); if (c) s += '.' + c;
    const p = el.parentElement;
    if (p) s = (p.id ? '#' + p.id : (p.classList[0] ? '.' + p.classList[0] : p.tagName.toLowerCase())) + ' > ' + s;
    return s;
  };
  const shown = el => el.checkVisibility ? el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })
                                         : !!(el.offsetParent || el.getClientRects().length);
  // visible part of el after clipping by ancestors that scroll or hide overflow
  const visible = (el, r) => {
    let l = r.left, ri = r.right, t = r.top, b = r.bottom, fixedSeen = false;
    for (let a = el; a && a !== de; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (a !== el) {
        const ar = a.getBoundingClientRect();
        if (cs.overflowX !== 'visible') { l = Math.max(l, ar.left); ri = Math.min(ri, ar.right) }
        if (cs.overflowY !== 'visible') { t = Math.max(t, ar.top); b = Math.min(b, ar.bottom) }
      }
      if (cs.position === 'fixed') { fixedSeen = true; break }
    }
    return { l, r: ri, t, b, empty: ri - l < 1 || b - t < 1 };
  };
  const pinned = el => { for (let a = el; a && a !== de; a = a.parentElement) {
      const p = getComputedStyle(a).position; if (p === 'fixed' || p === 'sticky') return a } return null };
  const add = (k, el, extra) => { const key = k + name(el); if (seen.has(key)) return; seen.add(key);
      out[k].push(name(el) + (extra ? ' ' + extra : '')) };
  const r1 = x => Math.round(x);

  const all = document.body.querySelectorAll('*');
  for (const el of all) {
    if (el.closest('#e2e-insets, script, style, svg, .pg, .pdfwrap, #toast')) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || !shown(el)) continue;
    const v = visible(el, r);
    if (v.empty) continue;
    // visually hidden text for screen readers (left: -9999px and the like) is not on screen
    if ((r.right < 0 || r.left > vw) && getComputedStyle(el).position === 'absolute') continue;
    const ox = getComputedStyle(el).overflowX;
    // clip is a deliberate cut, an ellipsis a deliberate shortening
    if (ox !== 'visible' && ox !== 'clip' && getComputedStyle(el).textOverflow !== 'ellipsis'
        && el.scrollWidth > el.clientWidth + 2 && !el.closest(SIDE_SCROLL))
      add('clipped', el, `${el.scrollWidth} > ${el.clientWidth}`);
    const pin = pinned(el);
    // sideways: any element; up and down: pinned (fixed or sticky) ones only
    if (v.l < -1 || v.r > vw + 1) add('outside', el, `x ${r1(v.l)}..${r1(v.r)} of ${vw}`);
    else if (pin && getComputedStyle(pin).position === 'fixed' && (v.t < -1 || v.b > vh + 1))
      add('outside', el, `y ${r1(v.t)}..${r1(v.b)} of ${vh}`);
    const interactive = el.matches('a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], [tabindex="0"]');
    const hasText = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    // safe area: content of pinned elements (the backgrounds may extend under the insets)
    if (pin && (interactive || hasText)) {
      if (v.t < st - 1 && v.b > 0) add('unsafe', el, `top ${r1(v.t)} < ${st}`);
      else if (sb && getComputedStyle(pin).position === 'fixed' && v.b > vh - sb + 1 && v.t < vh) add('unsafe', el, `bottom ${r1(v.b)} > ${vh - sb}`);
      else if (sl && v.l < sl - 1 && v.r > 0) add('unsafe', el, `left ${r1(v.l)} < ${sl}`);
      else if (sr && v.r > vw - sr + 1 && v.l < vw) add('unsafe', el, `right ${r1(v.r)} > ${vw - sr}`);
    }
    if (interactive && !el.disabled) {
      const cs = getComputedStyle(el);
      const inlineText = cs.display === 'inline' || el.closest('.md, .hit-s, .text, .cmp-t, .pv-text, p, li');
      const inLabel = el.matches('input[type=checkbox], input[type=radio]') && el.closest('label');
      // an absolutely placed ::before that reaches past the box is part of the tap area (the
      // phone top bar's 24 px pills keep 44 px this way, touch.css)
      let tw = r.width, th = r.height;
      const pb = getComputedStyle(el, '::before');
      if (pb.content !== 'none' && pb.position === 'absolute') {
        const px = v => Math.min(0, parseFloat(v) || 0);
        tw -= px(pb.left) + px(pb.right); th -= px(pb.top) + px(pb.bottom);
      }
      if (!inlineText && !inLabel && (tw < TAP - 0.5 || th < TAP - 0.5))
        add('small_tap', el, `${r1(tw)}x${r1(th)}`);
    }
    if (hasText) {
      const fs = parseFloat(getComputedStyle(el).fontSize);
      if (fs < MIN_TEXT - 0.01) add('small_text', el, fs + 'px');
    }
  }
  return out;
}
"""


def audit(page, insets=None, checks=("hscroll", "clipped", "outside", "unsafe", "small_tap", "small_text")):
    ins = insets or getattr(page.context, "_e2e_insets", (0, 0, 0, 0))
    res = page.evaluate(_AUDIT, [list(ins), TAP, MIN_TEXT, SIDE_SCROLL])
    return {k: res[k] for k in ("vw", "vh", *checks)}


def problems(res):
    return {k: v for k, v in res.items() if k not in ("vw", "vh") and v}


def assert_clean(res, where=""):
    bad = problems(res)
    if bad:
        lines = [f"{where} ({res['vw']}x{res['vh']}):"]
        for k, v in bad.items():
            items = v if isinstance(v, list) else [v]
            lines.append(f"  {k} ({len(items)}): " + "; ".join(map(str, items[:12])) + (" …" if len(items) > 12 else ""))
        raise AssertionError("\n".join(lines))
