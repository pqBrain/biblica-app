"""Refresh on release (owner, 2026-12-20: "Khi ship force refresh site"): a page left open reloads
itself once when /api/version reports a newer app release than the one it was served with
(static/update.js), keeps its #/ route, reloads only once per release (two machines mid-rollout
must not make it loop), waits while someone types, and never reloads for the same or an older
release. The page's release is set by rewriting the served index.html's <meta name="biblica-app">,
and /api/version is answered by the test, so the server's own version does not matter.
"""
from __future__ import annotations

import json
import re


def _setup(p, page_version: str, live_version: str):
    page = p.page
    loads = []
    page.on("framenavigated", lambda f: f.parent_frame is None and loads.append(f.url))

    def index(route):
        r = route.fetch()
        body = re.sub(r'<meta name="biblica-app" content="[^"]*">',
                      f'<meta name="biblica-app" content="{page_version}">', r.text())
        route.fulfill(response=r, body=body)

    def version(route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"app_version": live_version, "os": "test"}))
    page.route(re.compile(r"^https?://[^/]+/(\?.*)?$"), index)
    page.route(re.compile(r"/api/version(\?.*)?$"), version)
    return loads


def test_reloads_once_for_a_newer_release(open_page):
    p = open_page()
    loads = _setup(p, "0.0.1", "v9.9.9")
    page = p.go("#/bible")
    page.wait_for_function("sessionStorage.getItem('biblica.reloadedFor') === '9.9.9'", timeout=15000)
    page.wait_for_load_state("load")
    page.wait_for_timeout(1500)
    # the first load and one reload, then it stays: the "server" still answers 9.9.9 to a 0.0.1 page
    assert len(loads) == 2, loads
    assert page.url.endswith("#/bible")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(1000)
    assert len(loads) == 2, loads


def test_no_reload_for_the_same_or_an_older_release(open_page):
    for live in ("0.1.47", "0.1.46", "dev"):
        p = open_page()
        loads = _setup(p, "0.1.47", live)
        page = p.go()
        page.wait_for_timeout(1500)
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(800)
        assert len(loads) == 1, (live, loads)


def test_waits_while_typing(open_page):
    p = open_page()
    page = p.page
    # the live release equals the page's until the field has text and focus
    loads = _setup(p, "0.0.1", "0.0.1")
    page = p.go()
    page.evaluate("""() => { const t = document.createElement('textarea'); t.id = 'tw'; document.body.append(t); }""")
    page.fill("#tw", "half a question")
    page.focus("#tw")
    page.unroute(re.compile(r"/api/version(\?.*)?$"))
    page.route(re.compile(r"/api/version(\?.*)?$"), lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps({"app_version": "9.9.9"})))
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(1500)
    assert len(loads) == 1, loads              # typing: not now
    page.evaluate("document.getElementById('tw').blur()")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_function("sessionStorage.getItem('biblica.reloadedFor') === '9.9.9'", timeout=15000)
    page.wait_for_load_state("load")
    assert len(loads) == 2, loads
