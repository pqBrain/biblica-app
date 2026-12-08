# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Front-end hardening A (P8.15): one door for markup, enforced by the CSP.

1. No module under static/ writes HTML except static/html.js: `innerHTML`, `outerHTML`,
   `insertAdjacentHTML`, `document.write`, `createContextualFragment`, `srcdoc`, `eval`, `new Function`
   and a string given to setTimeout/setInterval are all refused outside it (comments are ignored).
2. The pages carry no inline script and no inline event handler attribute.
3. Every response of the server (and the admin page) says `require-trusted-types-for 'script'` and
   `trusted-types biblica`, and `biblica` is the policy html.js creates.
4. The escape: one function (dom.js re-exports html.js's), and a Python mirror of its table.

The browser side (a hostile string comes out as text, no Trusted Types violation on any view) is
tools/webapp/e2e/test_xss_p815.py.

Run: uv run --with pytest pytest tools/webapp/test_html_sinks.py
"""
from __future__ import annotations

import http.client
import re
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
sys.path.insert(0, str(HERE))
import server as W  # noqa: E402

SINKS = re.compile(
    r"\b(innerHTML|outerHTML|insertAdjacentHTML|createContextualFragment|srcdoc|"
    r"parseFromString|execScript)\b|document\s*\.\s*write(ln)?\s*\(|\beval\s*\(|\bnew\s+Function\s*\(|"
    r"\b(setTimeout|setInterval)\s*\(\s*['\"`]|\.(setAttribute)\s*\(\s*['\"]on[a-z]+['\"]|"
    r"\b(Worker|SharedWorker)\s*\(|\bimportScripts\s*\(")


def strip_comments(src: str) -> str:
    """The JS source with comments blanked (strings, template literals and regular expressions are kept)."""
    n, spans = len(src), []

    def string(i):
        q = src[i]
        i += 1
        while src[i] != q:
            i += 2 if src[i] == "\\" else 1
        return i + 1

    def template(i):                                # i at the opening backtick
        i += 1
        while src[i] != "`":
            if src[i] == "\\":
                i += 2
            elif src.startswith("${", i):
                i = code(i + 2, True) + 1
            else:
                i += 1
        return i + 1

    def regex(i):
        i += 1
        cls = False
        while src[i] != "/" or cls:
            if src[i] == "\\":
                i += 1
            elif src[i] == "[":
                cls = True
            elif src[i] == "]":
                cls = False
            i += 1
        return i + 1

    def code(i, in_tpl=False):
        depth, prev = 0, "("
        while i < n:
            c = src[i]
            if c in "'\"":
                i, prev = string(i), "x"
            elif c == "`":
                i, prev = template(i), "x"
            elif src.startswith("//", i):
                j = src.find("\n", i)
                j = n if j < 0 else j
                spans.append((i, j)); i = j
            elif src.startswith("/*", i):
                j = src.index("*/", i) + 2
                spans.append((i, j)); i = j
            elif c == "/" and prev in "(,=:[!&|?{};+":
                i, prev = regex(i), "x"
            else:
                if c == "{":
                    depth += 1
                elif c == "}":
                    if in_tpl and depth == 0:
                        return i
                    depth -= 1
                if not c.isspace():
                    prev = c
                i += 1
        return i

    code(0)
    out = list(src)
    for a, b in spans:
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "
    return "".join(out)


def modules():
    return sorted(p for p in STATIC.rglob("*.js") if p.name != "html.js")


def test_there_are_modules_to_check():
    assert len(modules()) >= 25
    assert (STATIC / "html.js").exists()


@pytest.mark.parametrize("path", modules(), ids=lambda p: str(p.relative_to(STATIC)))
def test_no_direct_html_sink_outside_html_js(path):
    code = strip_comments(path.read_text(encoding="utf-8"))
    found = [(code[:m.start()].count("\n") + 1, m.group(0)) for m in SINKS.finditer(code)]
    assert not found, f"{path.relative_to(STATIC)}: use setHTML/appendHTML/insertHTML/replaceHTML/readHTML from html.js: {found}"


def test_the_sink_scan_sees_what_it_should():
    """The checker itself: it flags real sinks and ignores comments and strings that mention them."""
    bad = "el.innerHTML = x; a.insertAdjacentHTML('beforeend', y); eval('1'); setTimeout('f()', 1); document.write(x); new Function('x');"
    assert len({m.group(0) for m in SINKS.finditer(strip_comments(bad))}) >= 6
    ok = "// el.innerHTML = x\n/* outerHTML */ const s = 'text'; const r = /a\\/b/g; const u = 'http://x'; // innerHTML after a string with slashes\n setTimeout(() => 1, 5); const t = `a ${b}`;"
    assert not SINKS.search(strip_comments(ok))
    assert not SINKS.search(strip_comments("// innerHTML in a comment\n/* outerHTML */ x = 1;"))


def test_only_html_js_creates_the_policy():
    users = [str(p.relative_to(STATIC)) for p in STATIC.rglob("*.js") if "createPolicy" in strip_comments(p.read_text(encoding="utf-8"))]
    assert users == ["html.js"]


@pytest.mark.parametrize("page", ["index.html", "admin.html"])
def test_pages_have_no_inline_script_or_handler(page):
    src = (STATIC / page).read_text(encoding="utf-8")
    for m in re.finditer(r"<script\b([^>]*)>", src, re.I):
        assert re.search(r"\bsrc=", m.group(1)), f"{page}: inline script {m.group(0)}"
    assert not re.search(r"<[a-z][^>]*\son[a-z]+\s*=", src, re.I), f"{page}: inline event handler"
    assert not re.search(r"javascript:", src, re.I)


def test_dom_esc_is_the_html_js_escape():
    dom = (STATIC / "dom.js").read_text(encoding="utf-8")
    assert re.search(r"import \{ escapeHtml \} from './html\.js'", dom) and "export const esc = escapeHtml;" in dom
    assert "'&#39;'" not in strip_comments(dom)           # no second copy of the table
    for p in modules():
        code = strip_comments(p.read_text(encoding="utf-8"))
        assert not re.search(r"""\{\s*'&':\s*'&amp;'""", code), f"{p.name}: its own escape table; import esc from dom.js"
    html_js = (STATIC / "html.js").read_text(encoding="utf-8")
    assert len(re.findall(r"'&amp;'", html_js)) == 1


# ------------------------------------------------------------------ the CSP on the wire

def policy_name() -> str:
    m = re.search(r"export const POLICY_NAME = '([^']+)'", (STATIC / "html.js").read_text(encoding="utf-8"))
    assert m
    return m.group(1)


def test_csp_constant_names_the_policy_html_js_creates():
    name = policy_name()
    assert W.TT_POLICY == name
    assert "require-trusted-types-for 'script'" in W.CSP
    assert f"trusted-types {name}" in W.CSP and "allow-duplicates" not in W.CSP
    assert "script-src 'self'" in W.CSP and "unsafe-inline'" not in W.CSP.split("style-src")[0]
    assert "unsafe-eval" not in W.CSP


@pytest.fixture
def port(monkeypatch, tmp_path):
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path / "lib"))
    monkeypatch.setenv("BIBLICA_REPORTS", str(tmp_path / "r.jsonl"))
    monkeypatch.setenv("BIBLICA_WEB_CONFIG", str(tmp_path / "web.json"))
    monkeypatch.setenv("BIBLICA_ADMIN_CONFIG", str(tmp_path / "admin.json"))
    monkeypatch.setenv("BIBLICA_LOG_DIR", str(tmp_path / "logs"))
    W.M.reset()
    app = W.App(preload=False)
    s = ThreadingHTTPServer(("127.0.0.1", 0), W.make_handler(app, None))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()
    W.M.reset()


@pytest.mark.parametrize("path", ["/", "/index.html", "/main.js", "/html.js", "/app.css", "/api/status", "/admin", "/nope"])
def test_every_response_requires_trusted_types(port, path):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
    r = c.getresponse()
    r.read()
    csp = r.getheader("Content-Security-Policy") or ""
    assert "require-trusted-types-for 'script'" in csp, (path, r.status, csp)
    assert f"trusted-types {policy_name()}" in csp, (path, csp)
    assert "'unsafe-inline'" not in csp.split("style-src")[0] and "unsafe-eval" not in csp, csp


def test_admin_page_csp_is_defined_in_admin_py():
    src = (HERE / "admin.py").read_text(encoding="utf-8")
    assert "require-trusted-types-for 'script'; trusted-types " + policy_name() in src.replace('"\n                    "', "")
