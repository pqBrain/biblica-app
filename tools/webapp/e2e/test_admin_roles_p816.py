"""P8.16, P8.20: /admin gathers its six tabs (the one admin menu), the old #/sources and #/pipeline links go there, the Users
tab, the access log, and what a reader does not see, on the local test server.

The roles switch lives in the test server's web.json (conftest.py: BIBLICA_WEB_CONFIG, read again
at each request): each test writes it and the fixture puts the file back. The local computer is
the principal (no tunnel here), as an administrator (`localhost_role` "admin") or as a reader.
Skipped against an already running server (E2E_BASE): it cannot be reconfigured.
"""
from __future__ import annotations

import json
import re
import urllib.request

import pytest
from playwright.sync_api import expect

TABS = ["servers", "sources", "ai", "logs", "settings", "users"]          # P8.20: the one admin menu
ADMIN_MAIL = "owner@example.org"


@pytest.fixture
def roles(server):
    """roles(enforce=True, localhost_role="admin", beta=[...]) writes the switch; restored after."""
    if "tmp" not in server:
        pytest.skip("needs the test server's own web.json (not E2E_BASE)")
    web, admin = server["tmp"] / "web.json", server["tmp"] / "admin.json"
    saved = {p: (p.read_text() if p.exists() else None) for p in (web, admin)}
    admin.write_text(json.dumps({"access": {"emails": [ADMIN_MAIL]}}))

    def set_(enforce=True, localhost_role="admin", beta=()):
        web.write_text(json.dumps({"access": {"enforce": enforce, "team_domain": "biblica-test", "aud": "x",
                                              "localhost_role": localhost_role}, "beta": list(beta)}))
    yield set_
    for p, v in saved.items():
        if v is None:
            p.unlink(missing_ok=True)
        else:
            p.write_text(v)
    for p in (server["tmp"] / "users.json",):
        p.unlink(missing_ok=True)


def get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_admin_has_six_tabs_and_each_one_draws(open_page, roles):
    roles(enforce=False)
    p = open_page()
    page = p.page
    page.goto(p.base + "/admin#ai")
    expect(page.locator("#tabs a[data-tab]")).to_have_count(6)
    assert page.evaluate("[...document.querySelectorAll('#tabs [data-tab]')].map(b => b.dataset.tab)") == TABS
    # Máy chủ is the Worker's page: here (no Worker in front) it keeps its place but opens nothing
    expect(page.locator('#tabs [data-tab="servers"]')).to_have_attribute("aria-disabled", "true")
    assert page.locator('#tabs [data-tab="servers"]').get_attribute("href") is None
    for tab in TABS[1:]:
        page.click(f'#tabs [data-tab="{tab}"]')
        expect(page.locator(f'#tabs [data-tab="{tab}"]')).to_have_attribute("aria-selected", "true")
        if tab in ("sources", "settings"):                   # the main app's views, mounted in #view
            expect(page.locator("#view")).to_be_visible()
            expect(page.locator("#main")).to_be_hidden()
            expect(page.locator("#view h1, #view .card").first).to_be_visible(timeout=15000)
        else:
            expect(page.locator("#main")).to_be_visible()
            expect(page.locator("#view")).to_be_hidden()
    expect(page.locator("#u-email")).to_be_visible()          # the last tab was Users
    page.click('#tabs [data-tab="logs"]')
    for sub in ("chat", "events", "access", "usage", "hist"):
        page.click(f'[data-sub="{sub}"]')
        expect(page.locator(f'[data-sub="{sub}"]')).to_have_attribute("aria-selected", "true")
    page.goto(p.base + "/admin#hist")                          # the old links of the P8.3l tabs still open
    expect(page.locator('[data-sub="hist"]')).to_have_attribute("aria-selected", "true")
    page.goto(p.base + "/admin#/settings")
    expect(page.locator("#view .settings").first).to_be_visible(timeout=15000)


def test_old_links_go_to_admin(open_page, roles):
    roles()
    p = open_page()
    page = p.page
    page.goto(p.base + "/#/sources?path=00.%20MATTEO")
    page.wait_for_url(re.compile(r"/admin#/sources\?path="), timeout=15000)
    expect(page.locator('#tabs [data-tab="sources"]')).to_have_attribute("aria-selected", "true")
    page.goto(p.base + "/#/pipeline")                    # P8.20: folded into Library sources, its detail open
    page.wait_for_url(re.compile(r"/admin#/sources\?pipeline=1$"), timeout=15000)
    expect(page.locator('#tabs [data-tab="sources"]')).to_have_attribute("aria-selected", "true")
    expect(page.locator("#pl-det")).to_have_attribute("open", "")
    for old in ("#/queue", "#/progress"):                  # the Worker's old tabs, typed on this page
        page.goto(p.base + "/admin" + old)
        page.wait_for_url(re.compile(r"/admin#/sources$"), timeout=15000)
    page.goto(p.base + "/#/settings")
    page.wait_for_url(re.compile(r"/admin#/settings$"), timeout=15000)
    expect(page.locator("#view .settings").first).to_be_visible(timeout=15000)


def test_switch_off_the_old_pages_stay(open_page, roles):
    roles(enforce=False)
    p = open_page()
    page = p.go("#/sources")
    assert page.url.endswith("#/sources")
    expect(page.locator('[data-nav="sources"]')).to_have_count(1)
    expect(page.locator("#nav-admin")).to_have_count(0)


def test_admin_sees_the_admin_entry_and_the_beta_flag(open_page, roles):
    roles(beta=["whoami"])
    p = open_page()
    page = p.go()
    page.click("#side-more")
    expect(page.locator("#nav-admin")).to_be_visible()
    expect(page.locator('[data-nav="sources"]')).to_be_hidden()
    expect(page.locator('[data-nav="settings"]')).to_be_hidden()
    expect(page.locator("#whoami")).to_have_text("local · admin")
    # P8.20: one plain item (its icon the size of its neighbours'), opening the admin's Library sources in a new tab
    box = page.locator("#nav-admin svg").bounding_box()
    assert box and box["width"] <= 24 and box["height"] <= 24, box
    with page.context.expect_page() as new:
        page.click("#nav-admin")
    admin = new.value
    admin.wait_for_url(re.compile(r"/admin#/sources$"))
    expect(admin.locator("#who")).to_have_text("local")
    expect(admin.locator('#tabs [data-tab="sources"]')).to_have_attribute("aria-selected", "true")
    assert "/admin" not in page.url                         # the reader page stays where it was


def test_reader_sees_no_admin_entry_and_is_refused(open_page, roles, server):
    roles(localhost_role="reader", beta=["whoami"])
    p = open_page()
    page = p.go("#/sources")
    page.wait_for_url(re.compile(r"#/search"), timeout=15000)       # no Sources for a reader: Library
    page.click("#side-more")
    expect(page.locator("#nav-admin")).to_have_count(0)
    expect(page.locator('[data-nav="sources"]')).to_be_hidden()
    expect(page.locator('[data-nav="settings"]')).to_be_hidden()
    expect(page.locator("#whoami")).to_have_count(0)                # beta is for admins only
    assert get(p.base, "/api/status")[0] == 200
    for path in ("/admin", "/api/admin/state", "/api/sources", "/api/pipeline", "/api/settings"):
        assert get(p.base, path)[0] == 403, path
    me = json.loads(get(p.base, "/api/me")[1])
    assert me["role"] == "reader" and me["beta"] == [] and me["enforce"] is True
    p.shot("reader-library")


def test_users_tab_and_the_access_log(open_page, roles):
    roles()
    p = open_page()
    page = p.page
    page.goto(p.base + "/admin#users")
    expect(page.locator("#u-rows")).to_contain_text(ADMIN_MAIL)
    expect(page.locator("#u-rows [data-email]")).to_have_count(1)         # the admin.json admin, no buttons
    expect(page.locator("#u-rows [data-rm]")).to_have_count(0)
    page.fill("#u-email", "Colleague@Example.org")
    page.click("#u-add")
    row = page.locator('#u-rows [data-email="colleague@example.org"]')
    expect(row).to_be_visible()
    expect(page.locator("#u-hist")).to_contain_text("colleague@example.org")
    row.locator("[data-role]").select_option("admin")
    expect(page.locator("#u-hist tr")).to_have_count(3)                    # header + 2 changes
    page.on("dialog", lambda d: d.accept())
    page.locator('#u-rows [data-email="colleague@example.org"] [data-rm]').click()
    expect(page.locator('#u-rows [data-email="colleague@example.org"]')).to_have_count(0)
    expect(page.locator("#u-hist tr")).to_have_count(4)
    page.fill("#u-email", "not-an-email")
    page.click("#u-add")
    expect(page.locator("#toast")).to_contain_text(re.compile("email"))
    p.errors.clear()                                                      # the 400 of the line above is the point
    p.shot("admin-users")
    page.goto(p.base + "/admin#logs/access")                              # the page loads above are in the log
    expect(page.locator("#lrows table")).to_contain_text("/admin")
    expect(page.locator("#lrows table")).to_contain_text("local")


def test_hostile_emails_and_paths_render_as_text(open_page, roles):
    """The Users tab and the access log draw server text through html.js: a hostile string stays text."""
    roles(enforce=False)
    h = "<img src=x onerror=window.__xss=1><script>window.__xss=2</script>"
    users = {"users": [{"email": h, "role": "reader", "source": "users", "added": h, "by": h}], "me": "local", "enforce": True,
             "history": [{"t": "2026-12-09T10:00:00+07:00", "by": h, "action": "add", "email": h, "role": "reader"}]}
    rows = {"rows": [{"t": "2026-12-09T10:00:00+07:00", "email": h, "role": h, "method": h, "path": h, "ok": False, "why": h, "ip_hash": h}]}
    p = open_page()
    page = p.page
    page.route("**/api/admin/users", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(users)))
    page.route("**/api/admin/logs?*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(rows)))
    page.goto(p.base + "/admin#users")
    expect(page.locator("#u-rows")).to_contain_text("<script>")
    page.goto(p.base + "/admin#logs/access")
    expect(page.locator("#lrows table")).to_contain_text("<script>")
    assert page.evaluate("window.__xss") is None
    assert page.locator("#main img, #main script").count() == 0
