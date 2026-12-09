"""P8.20: the one admin menu, the same on the Worker's pages and on the server's own /admin.

The server's page (static/admin.html, admin.js, admin.css) and the always-on Worker
(tools/admin-worker/src/nav.ts, src/ui/admin.css, src/ui/format.ts) are two code bases; these checks
keep what the owner sees identical: the items and their order, the CSS block of the header, the legend
words of the Nguồn sách tree, and the script tags Cloudflare's Rocket Loader must leave alone.
Standard library only (no browser): the e2e tests look at the pages themselves.
"""
from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
WORKER = HERE.parent / "admin-worker" / "src"

ORDER = ["servers", "sources", "ai", "logs", "settings", "users"]
LABELS = ["Máy chủ", "Nguồn sách", "AI", "Nhật ký", "Cài đặt", "Người dùng"]


def _block(text: str) -> str:
    m = re.search(r"/\* admin-nav: begin.*?/\* admin-nav: end \*/", text, re.S)
    assert m, "admin-nav block missing"
    return m.group(0)


def test_the_header_css_is_the_same_block_in_both_pages():
    server = (STATIC / "admin.css").read_text(encoding="utf-8")
    worker = (WORKER / "ui" / "admin.css").read_text(encoding="utf-8")
    assert _block(server) == _block(worker)
    # the block comes last in both files, so no earlier rule of the page can change the header
    assert server.rstrip().endswith("/* admin-nav: end */") and worker.rstrip().endswith("/* admin-nav: end */")


def test_the_items_and_their_order_are_the_same():
    nav_ts = (WORKER / "nav.ts").read_text(encoding="utf-8")
    worker = re.findall(r"\{ key: '(\w+)', label: '([^']+)'", nav_ts)
    assert worker == list(zip(ORDER, LABELS))
    html = (STATIC / "admin.html").read_text(encoding="utf-8")
    server = re.findall(r'<a role="tab" data-tab="(\w+)"[^>]*>([^<]+)</a>', html)
    assert server == list(zip(ORDER, LABELS))
    # the labels admin.js writes (VI) are the same, in the same order
    js = (STATIC / "admin.js").read_text(encoding="utf-8")
    vi = re.search(r"vi: \{\s*tabs: \{([^}]*)\}", js).group(1)
    assert re.findall(r"(\w+): '([^']+)'", vi) == list(zip(ORDER, LABELS))
    # the old tabs are gone from both menus
    for gone in ("pipeline", "queue", "progress"):
        assert f'data-tab="{gone}"' not in html and f"key: '{gone}'" not in nav_ts


def test_the_tree_legend_uses_the_same_words_on_both_sides():
    fmt = (WORKER / "ui" / "format.ts").read_text(encoding="utf-8")
    worker = dict(re.findall(r"^\s+(\w+): '([^']+)',$", fmt[fmt.index("TREE_LABEL"):fmt.index("};", fmt.index("TREE_LABEL"))], re.M))
    tree = (STATIC / "ocrtree.js").read_text(encoding="utf-8")
    en = dict(re.findall(r"(\w+): '([^']+)'", re.search(r"export const TREE_LABEL = \{([^}]*)\}", tree).group(1)))
    i18n = (STATIC / "i18n.js").read_text(encoding="utf-8")
    vi = {k: re.search(r"'" + re.escape(v) + r"': '([^']+)'", i18n).group(1) for k, v in en.items()}
    assert vi == worker and list(worker) == ["published", "ocr", "assembling", "waiting", "held", "skipped"]


def test_module_scripts_keep_rocket_loader_off():
    """Cloudflare Rocket Loader leaves a script alone only when data-cfasync="false" is its FIRST attribute
    (feedback/cases/rocket-loader-breaks-module-scripts.md)."""
    for text in ((STATIC / "admin.html").read_text(encoding="utf-8"), (WORKER / "pages.ts").read_text(encoding="utf-8")):
        tags = re.findall(r"<script\b[^>]*>", text)
        assert tags and all(t.startswith('<script data-cfasync="false"') for t in tags), tags


def test_the_reader_menu_opens_admin_in_a_new_tab():
    chrome = (STATIC / "chrome.js").read_text(encoding="utf-8")
    tag = re.search(r'<a href="/admin[^"]*" id="nav-admin"[^>]*>', chrome).group(0)
    # data-nav gives it the size of its neighbours (the icon had none and filled the menu)
    assert 'data-nav="admin"' in tag and 'target="_blank"' in tag and 'rel="noopener"' in tag
