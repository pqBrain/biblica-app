"""Fixtures of the web UI end-to-end tests (P8.3j).

A test server is started from this checkout (tools/webapp/server.py, so the static files under
test are the ones next to it) on a free port, with the real local index and the fake chat CLI
(fake_claude.py). `E2E_BASE=http://127.0.0.1:8771` tests an already running server instead (its
chat then uses whatever CLI it was started with, so the chat tests are skipped unless
E2E_FAKE_CHAT=1 says that server runs with BIBLICA_CHAT_CLAUDE=fake_claude.py).

Without the library and index (CI: a fresh checkout has no build/ and no books), the server is
started with --no-preload and the tests that need them skip themselves (`need_library`); the
shell, theme, language and chat tests still run.

Every page records console errors and uncaught exceptions; a test fails if there is any.
Screenshots go to build/e2e/<E2E_LABEL>/ (default label "run"), for before/after comparison
(compare_shots.py).
"""
from __future__ import annotations

import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import oscompat as OSC  # noqa: E402  (P8.5o: process group of the test server)

SHOTS = ROOT / "build" / "e2e" / os.environ.get("E2E_LABEL", "run")
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 375, "height": 812}
# the free picture services of the Visuals page (decision 0188): the tests answer for them
PICTURES = re.compile(r"^https://(tiles\.maps\.eox\.at|upload\.wikimedia\.org)/")
PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _status(base: str) -> dict | None:
    try:
        with urllib.request.urlopen(base + "/api/status", timeout=5) as r:
            return json.load(r)
    except Exception:  # noqa: BLE001  not up yet
        return None


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    """The base URL of the server under test; `fake_chat` says whether its chat is the fake."""
    if os.environ.get("E2E_BASE"):
        base = os.environ["E2E_BASE"].rstrip("/")
        assert _status(base), f"no server at {base}"
        yield {"base": base, "fake_chat": os.environ.get("E2E_FAKE_CHAT") == "1",
               "library": bool(_status(base).get("index"))}
        return
    tmp = tmp_path_factory.mktemp("e2e")
    port = _free_port()
    import fake_vendor                       # P8.3p: the OpenAI provider talks to a local fake
    vendor, vendor_url = fake_vendor.start()
    fake = HERE / "fake_claude.py"
    fake.chmod(0o755)
    env = {**os.environ, "BIBLICA_CHAT_CLAUDE": str(fake), "BIBLICA_CHAT_LOG": str(tmp / "chat.jsonl"),
           "BIBLICA_WEB_CONFIG": str(tmp / "web.json"),
           # P8.3l: logs, history, admin config and keys of this run only (never the owner's)
           "BIBLICA_LOG_DIR": str(tmp / "logs"), "BIBLICA_ADMIN_CONFIG": str(tmp / "admin.json"),
           "BIBLICA_KEYSTORE": "file:" + str(tmp / "keys"), "BIBLICA_CHAT_STATE": str(tmp / "chat-state"),
           "BIBLICA_OPENAI_BASE_URL": vendor_url, "BIBLICA_GEMINI_BASE_URL": vendor_url,
           # P8.5o: the server stops itself if this pytest process dies without its teardown
           "BIBLICA_WEB_PARENT_PID": str(os.getpid()),
           # P8.14: the Mac updater writes the real update dir; the test server must not show its banner
           "BIBLICA_UPDATE_DIR": str(tmp / "update"),
           # P8.5r: the PDFs the journeys open, kept by fetch_books.py (the book folders may be
           # absent: decision 0078)
           "BIBLICA_PDF_ROOTS": os.pathsep.join(p for p in (os.environ.get("BIBLICA_PDF_ROOTS"),
                                                             str(ROOT / "experiments" / "e2e-books")) if p)}
    log = open(tmp / "server.log", "w")
    uv = os.environ.get("UV", "uv")
    library = (ROOT / "build").exists() and os.environ.get("E2E_NO_LIBRARY") != "1"
    argv = [uv, "run", "tools/webapp/server.py", "--port", str(port)] + ([] if library else ["--no-preload"])
    # P8.5o: its own process group, so the teardown can stop uv, the server and its workers
    proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                            **OSC.popen_group_kwargs())
    base = f"http://127.0.0.1:{port}"
    try:
        t0 = time.time()
        while time.time() - t0 < 240:
            s = _status(base)
            if s and (s.get("models_ready") or not s.get("index")):
                break
            if proc.poll() is not None:
                raise RuntimeError("server exited: " + (tmp / "server.log").read_text()[-2000:])
            time.sleep(1)
        else:
            raise RuntimeError("server not ready in 240 s")
        yield {"base": base, "fake_chat": True, "library": bool(s.get("index")), "tmp": tmp}
    finally:
        vendor.shutdown()
        OSC.stop_group(proc)
        log.close()


@pytest.fixture(scope="session")
def pw():
    """One Playwright driver for the whole run (two sync drivers cannot run at once)."""
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(pw):
    b = pw.chromium.launch()
    yield b
    b.close()


class Page:
    """A page in a fresh browser context, with console errors recorded."""

    def __init__(self, browser, server, viewport, color_scheme="light"):
        self.base, self.library = server["base"], server["library"]
        self.ctx = browser.new_context(viewport=viewport, color_scheme=color_scheme,
                                       permissions=["clipboard-read", "clipboard-write"])
        self.ctx.route(PICTURES, lambda r: r.fulfill(body=PIXEL, content_type="image/png"))
        self.page = self.ctx.new_page()
        self.errors: list[str] = []
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(f"console: {m.text} @ {m.location}"))
        self.page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))

    def go(self, hash_="#/search"):
        self.page.goto(self.base + "/" + hash_)
        self.page.wait_for_selector("#side-status .dot.ok" if self.library else "#side-status .dot",
                                    state="attached", timeout=30000)
        return self.page

    def shot(self, name):
        SHOTS.mkdir(parents=True, exist_ok=True)
        # hide numbers that change from run to run (timings, chat seconds) so shots compare
        self.page.add_style_tag(content="#rcount .rtime, .msg-tools .small, .msg-status .el { visibility: hidden !important }"
                                        " * { caret-color: transparent !important; transition: none !important; animation: none !important }")
        self.page.screenshot(path=str(SHOTS / f"{name}.png"))


def menu(page, sel):
    """P8.3s: VI / EN, the theme and Settings are in the top bar's menu (the ⋯ button): open it
    when the item is not on screen, then click the item."""
    if not page.locator(sel).first.is_visible():
        page.click("#side-more")
    page.click(sel)


@pytest.fixture
def open_page(browser, server):
    made = []

    def make(viewport=None, color_scheme="light"):
        p = Page(browser, server, viewport or DESKTOP, color_scheme)
        made.append(p)
        return p
    yield make
    errs = [e for p in made for e in p.errors]
    for p in made:
        p.ctx.close()
    assert not errs, "console errors:\n" + "\n".join(errs)


def pytest_configure(config):
    sys.path.insert(0, str(HERE))
