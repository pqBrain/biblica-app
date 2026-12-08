# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "playwright>=1.49"]
# ///
"""XSS and Trusted Types checks of the web UI (P8.15, front-end hardening A).

Hostile strings (an <img onerror>, a <script>, an <svg onload>) are served to the page by the
API (intercepted in the browser, so no library is needed) and must come out as text. The CSP
requires Trusted Types ('biblica' is the one policy, static/html.js), so a direct `innerHTML`
write throws and any such write the code still had would log a `securitypolicyviolation`.

    E2E_NO_LIBRARY=1 tools/webapp/e2e/run.sh -k xss
"""
from __future__ import annotations

import json

import pytest
from conftest import DESKTOP

HOSTILE = ('<img src=x onerror="window.__xss=1"><script>window.__xss=2</script>'
           '"\'><svg onload="window.__xss=3"><a href="javascript:window.__xss=4">x</a>')
# what must show on the page as text
SHOWN = '<img src=x onerror="window.__xss=1">'

# the views of the app and the pages of the library, for the violation sweep
VIEWS = ["#/search", "#/search?q=zzz", "#/verse?ref=Mk+4,13", "#/read", "#/ask", "#/settings",
         "#/sources", "#/pipeline"]


def watch(page):
    """Record every CSP violation (Trusted Types ones included)."""
    page.add_init_script("""
      window.__csp = [];
      document.addEventListener('securitypolicyviolation', e => window.__csp.push(e.effectiveDirective + ': ' + e.blockedURI + ' ' + (e.sample || '')));
    """)


def violations(page):
    return page.evaluate("window.__csp || []")


def assert_inert(page, root="body"):
    """No script ran, and the markup under `root` has no script, handler, javascript: link or <img src=x>."""
    assert page.evaluate("window.__xss") is None, "hostile code ran"
    bad = page.evaluate("""(root) => {
      const out = [];
      for (const el of document.querySelectorAll(root + ' *')) {
        if (el.tagName === 'SCRIPT' && !el.src) out.push('inline script');
        for (const a of el.attributes) {
          if (/^on/i.test(a.name)) out.push(el.tagName + '@' + a.name);
          if (/^(href|src|action|formaction)$/i.test(a.name) && /^\\s*javascript:/i.test(a.value)) out.push(el.tagName + '@' + a.name + '=js');
        }
        if (el.tagName === 'IMG' && el.getAttribute('src') === 'x') out.push('img src=x');
      }
      return out;
    }""", root)
    assert not bad, bad


def mod(page, name):
    """The versioned URL of one of the app's modules (one instance of each: ?v= everywhere)."""
    return page.evaluate("""(name) => {
      const u = performance.getEntriesByType('resource').map(e => e.name).find(n => new URL(n).pathname.endsWith('/' + name));
      return u || '/' + name;
    }""", name)


@pytest.fixture
def pg(open_page):
    p = open_page(DESKTOP)
    watch(p.page)
    return p


def test_csp_requires_trusted_types(pg):
    """The page enforces Trusted Types: a raw string into innerHTML throws, a foreign policy is refused."""
    page = pg.go()
    r = page.evaluate("""() => {
      const out = {};
      try { document.createElement('div').innerHTML = '<b>x</b>'; out.raw = 'allowed'; } catch (e) { out.raw = e.name; }
      try { document.createElement('div').insertAdjacentHTML('beforeend', '<b>x</b>'); out.adj = 'allowed'; } catch (e) { out.adj = e.name; }
      try { window.trustedTypes.createPolicy('evil', { createHTML: s => s }); out.policy = 'allowed'; } catch (e) { out.policy = e.name; }
      try { window.trustedTypes.createPolicy('biblica', { createHTML: s => s }); out.dup = 'allowed'; } catch (e) { out.dup = e.name; }
      return out;
    }""")
    assert r["raw"] == "TypeError", r
    assert r["adj"] == "TypeError", r
    assert r["policy"] == "TypeError", r
    assert r["dup"] == "TypeError", r        # 'biblica' exists once and duplicates are not allowed
    assert len([e for e in pg.errors if "Trusted" in e]) == 4, pg.errors      # the browser logged each refusal ...
    pg.errors.clear()                                                         # ... which is what this test provokes


def test_helper_escapes_and_writes(pg):
    """html.js: the tagged template escapes, markup nests, setHTML writes through the policy."""
    page = pg.go()
    url = mod(page, "html.js")
    r = page.evaluate("""async ([url, hostile]) => {
      const H = await import(url);
      const box = document.createElement('div');
      document.body.appendChild(box);
      const inner = H.html`<i>${hostile}</i>`;
      H.setHTML(box, H.html`<p title="${hostile}">${hostile}</p>${inner}${[H.html`<b>1</b>`, '<u>2</u>']}${null}${false}${undefined}`);
      const out = {
        parsed: box.querySelectorAll('img, script, svg, a').length,
        text: box.textContent,
        title: box.querySelector('p').getAttribute('title'),
        bold: box.querySelectorAll('b').length, under: box.querySelectorAll('u').length,
        plain: H.escapeHtml('<a href="x">&\\'</a>'),
        nul: H.escapeHtml(null) + '|' + H.escapeHtml(undefined) + '|' + H.escapeHtml(0),
        urls: ['javascript:alert(1)', ' JaVaScript:alert(1)', 'java\\nscript:alert(1)', 'data:text/html,x', 'vbscript:x',
               '#/read?book=1', '/api/x', 'https://a.b/c', 'mailto:a@b.c'].map(H.safeUrl),
      };
      H.appendHTML(box, H.html`<s>${hostile}</s>`); out.afterAppend = box.querySelectorAll('s').length + ':' + box.querySelectorAll('img').length;
      H.insertHTML(box, 'afterbegin', '<em>first</em>'); out.first = box.firstElementChild.tagName;
      const el = document.createElement('span'); box.appendChild(el); H.replaceHTML(el, '<mark>m</mark>'); out.replaced = box.querySelectorAll('mark').length;
      out.read = H.readHTML(box).includes('&lt;img') && H.readOuterHTML(box).startsWith('<div');
      box.remove();
      return out;
    }""", [url, HOSTILE])
    assert r["parsed"] == 0, r                # nothing parsed out of the hostile string
    assert r["text"].count(HOSTILE) == 2, r   # shown as text, in the <p> and in the <i>
    assert r["title"] == HOSTILE, r
    assert r["bold"] == 1 and r["under"] == 0, r        # SafeHtml nests, a plain string in an array is escaped
    assert r["plain"] == "&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;", r
    assert r["nul"] == "||0", r
    assert r["urls"] == ["#", "#", "#", "#", "#", "#/read?book=1", "/api/x", "https://a.b/c", "mailto:a@b.c"], r
    assert r["afterAppend"] == "1:0", r
    assert r["first"] == "EM" and r["replaced"] == 1 and r["read"], r
    assert violations(pg.page) == []
    assert_inert(pg.page)


def test_dom_esc_is_the_one_escape(pg):
    """dom.js's esc is html.js's escapeHtml (one escape, not two)."""
    page = pg.go()
    same = page.evaluate("""async ([d, h]) => (await import(d)).esc === (await import(h)).escapeHtml""",
                         [mod(page, "dom.js"), mod(page, "html.js")])
    assert same


def hit(**kw):
    h = {"chunk_id": 1, "book_id": "book1", "path": "x/y.pdf", "author": HOSTILE, "title": HOSTILE, "year": HOSTILE,
         "genre": [HOSTILE], "lang": "en", "kind": HOSTILE, "snippet": "before " + HOSTILE + " after",
         "pdf_page": 5, "printed_page": HOSTILE, "line": None, "refs": [HOSTILE, "Mk.4.13"]}
    h.update(kw)
    return h


def test_hostile_search_hits_render_as_text(pg):
    """A book title, author, snippet, genre and reference full of markup: shown as text, no script ran."""
    resp = {"hits": [hit(), hit(chunk_id=2, book_id="book2")], "query": "zzz", "mode": "hybrid", "end": True, "note": HOSTILE,
            "detected": {"kind": "text", "also": HOSTILE, "ref_text": HOSTILE}}
    pg.page.route("**/api/search?*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(resp)))
    page = pg.go("#/search?q=zzz")
    page.wait_for_selector("#results .hit", timeout=15000)
    assert page.locator("#results .hit").count() == 2
    assert SHOWN in page.locator("#results").inner_text()
    for sort in ("#/search?q=zzz&group=book", "#/search?q=zzz&group=verse"):
        page.goto(pg.base + "/" + sort)
        page.wait_for_selector("#results .hit", timeout=15000)
        assert_inert(page, "#results")
    assert_inert(page)
    assert violations(page) == []


def test_hostile_sources_and_admin_rows_render_as_text(pg):
    """The library map (folder and file names) and the admin log rows."""
    d = {"available": True, "crumbs": ["Library", HOSTILE], "node": {"size": 10, "count": 2, "dirs": 1, "status": {"done": 2}},
         "dirs": [{"name": HOSTILE, "size": 5, "count": 1, "status": {"done": 1}}],
         "files": [{"name": HOSTILE, "size": 5, "mtime": HOSTILE, "status": HOSTILE, "cloud": True}],
         "files_total": 1, "files_truncated": False}
    pg.page.route("**/api/sources*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(d)))
    page = pg.go("#/sources?path=a")
    page.wait_for_selector(".src-t")
    assert SHOWN in page.locator(".src-t").inner_text()
    assert_inert(page)
    assert violations(page) == []
    # the admin page (its own CSP, the same policy name)
    rows = {"rows": [{"t": 1700000000, "provider": HOSTILE, "model_id": HOSTILE, "tools": [HOSTILE], "error": HOSTILE,
                      "lang": HOSTILE, "ip_hash": HOSTILE, "tokens": {"input": 1, "output": 2}, "billed": True, "cost_usd": 0.1,
                      "kind": HOSTILE, "test": True}]}
    page.route("**/api/admin/logs?*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(rows)))
    page.goto(pg.base + "/admin#logs")
    page.wait_for_selector("#lrows table")
    assert SHOWN in page.locator("#lrows").inner_text()
    assert_inert(page)
    assert violations(page) == []


def test_chat_answer_and_question_render_as_text(pg, server):
    """The model's answer (markdown) and the user's question: the markdown renderer escapes first."""
    page = pg.go()
    r = page.evaluate("""async ([md, html, text]) => {
      const M = await import(md), H = await import(html);
      const box = document.createElement('div'); document.body.appendChild(box);
      H.setHTML(box, M.md(text));
      const out = { parsed: box.querySelectorAll('img, script, svg').length, links: [...box.querySelectorAll('a')].map(a => a.getAttribute('href')) };
      box.remove();
      return out;
    }""", [mod(page, "chat/markdown.js"), mod(page, "html.js"),
           HOSTILE + "\n\n- " + HOSTILE + "\n\n| a |\n|---|\n| " + HOSTILE + " |\n\n[x](javascript:window.__xss=5) [y](https://e.x/a) [z](biblica:" + HOSTILE + "@5)\n\n```\n" + HOSTILE + "\n```"])
    assert r["parsed"] == 0, r
    assert not [x for x in r["links"] if (x or "").lower().startswith("javascript:")], r
    assert_inert(page)
    if not server["fake_chat"]:
        pytest.skip("the question round trip needs the fake CLI")
    page.fill("#chat-input", HOSTILE)
    page.press("#chat-input", "Enter")
    page.wait_for_selector(".msg.asst .md", timeout=30000)
    assert SHOWN in page.locator(".msg.user").first.inner_text()
    assert_inert(page, "#chat-root")
    assert violations(page) == []


def test_every_view_loads_without_trusted_types_violations(pg):
    """Click through the main views; none logs a CSP or Trusted Types violation (a console error
    would also fail the test through the open_page fixture)."""
    page = pg.go()
    import json
    import urllib.request
    with urllib.request.urlopen(pg.base + "/api/status", timeout=10) as r:
        has_index = bool(json.load(r).get("index"))
    # without a library (the public CI) a real search answers 400, a console error of its own
    for v in [v for v in VIEWS if has_index or "?q=" not in v]:
        page.goto(pg.base + "/" + v)
        page.wait_for_selector("#side-status .dot", state="attached")
        page.wait_for_timeout(400)
        assert violations(page) == [], (v, violations(page))
    page.goto(pg.base + "/admin")
    page.wait_for_selector("#tabs button")
    for tab in ("sources", "pipeline", "settings", "logs", "users", "ai"):
        page.click(f'#tabs [data-tab="{tab}"]')
        page.wait_for_timeout(300)
    for sub in ("usage", "hist"):
        page.click('#tabs [data-tab="logs"]')
        page.click(f'[data-sub="{sub}"]')
        page.wait_for_timeout(300)
    assert violations(page) == []
