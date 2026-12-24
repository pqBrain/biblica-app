"""P8.20, P8.48: the admin area of the app (static/manage.js) and the always-on Worker's emergency page
(tools/admin-worker/src/nav.ts, src/ui/format.ts) are two code bases; these checks keep what the owner sees
identical: the items and their order, the legend words of the Nguồn sách tree, and the script tags Cloudflare's
Rocket Loader must leave alone. Also: no file of the app sits under /admin (the Worker's paths), and the admin
module is never loaded for a reader. Standard library only (no browser): the e2e tests look at the pages themselves.
"""
from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
WORKER = HERE.parent / "admin-worker" / "src"

ORDER = ["servers", "sources", "ai", "logs", "settings", "users"]
LABELS = ["Máy chủ", "Nguồn sách", "AI", "Nhật ký", "Cài đặt", "Người dùng"]


def test_the_items_and_their_order_are_the_same():
    nav_ts = (WORKER / "nav.ts").read_text(encoding="utf-8")
    worker = re.findall(r"\{ key: '(\w+)', label: '([^']+)'", nav_ts)
    assert worker == list(zip(ORDER, LABELS))
    js = (STATIC / "manage.js").read_text(encoding="utf-8")
    assert re.findall(r"'(\w+)'", re.search(r"export const TABS = \[([^\]]*)\]", js).group(1)) == ORDER
    vi = re.search(r"tabs: \{([^}]*)\}", js).group(1)
    assert re.findall(r"(\w+): '([^']+)'", vi) == list(zip(ORDER, LABELS))


def test_no_file_of_the_app_is_under_the_workers_paths():
    """On the site every path that starts with /admin goes to the Worker, which answers administrators only: a module
    or a stylesheet of the app with such a name would break the app for every reader."""
    assert [f.name for f in STATIC.rglob("*") if f.name.startswith("admin") and f.name != "admin.html"] == []


def test_the_admin_module_is_loaded_on_demand_only():
    for f in STATIC.rglob("*.js"):
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"^import[^;]*from '\./(manage|servers)\.js'", text, re.M) or f.name == "manage.js", f.name
    router = (STATIC / "router.js").read_text(encoding="utf-8")
    assert router.index("if (adm && ME.role !== 'admin')") < router.index("await import('./manage.js')")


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


def test_the_menu_opens_admin_in_the_same_tab():
    chrome = (STATIC / "chrome.js").read_text(encoding="utf-8")
    tag = re.search(r'<a href="#/admin" id="nav-admin"[^>]*>', chrome).group(0)
    # data-nav gives it the size of its neighbours (the icon had none and filled the menu)
    assert 'data-nav="admin"' in tag and "target=" not in tag
