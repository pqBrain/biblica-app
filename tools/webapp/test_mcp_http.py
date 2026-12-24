# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "jsonschema>=4"]
# ///
"""Tests for tools/webapp/mcp_http.py: token, read-only tool list, calls."""
from __future__ import annotations

import concurrent.futures as cf
import http.client
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_http as H  # noqa: E402

TOKEN = "t" * 40


@pytest.fixture
def server(tmp_path):
    f = tmp_path / "token"
    f.write_text(TOKEN + "\n")
    seen = []

    def run(name, args):
        seen.append((name, args))
        return {"hits": []}

    srv = H.start(run, {"BIBLICA_MCP_HTTP_PORT": "0", "BIBLICA_MCP_TOKEN_FILE": str(f)},
                  log=lambda _m: None)
    yield srv.server_address[1], seen
    srv.shutdown()
    srv.server_close()


def call(port, body=None, token=TOKEN, method="POST", path="/mcp", **headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    c.request(method, path, json.dumps(body) if body is not None else None, headers)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, json.loads(data) if data else None


def rpc(method, params=None, mid=1):
    return {"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}


def test_token_origin_and_method(server):
    port, seen = server
    assert call(port, rpc("tools/list"), token=None)[0] == 401
    assert call(port, rpc("tools/list"), token="x" * 40)[0] == 401
    assert call(port, rpc("tools/list"), Origin="https://example.org")[0] == 403
    assert call(port, rpc("tools/list"), path="/api/chat")[0] == 404
    assert call(port, method="GET")[0] == 405
    assert not seen


def test_only_listed_tools(server):
    port, seen = server
    assert call(port, rpc("initialize"))[1]["result"]["serverInfo"]["name"] == "biblica"
    assert call(port, {"jsonrpc": "2.0", "method": "notifications/initialized"})[0] == 202
    names = [t["name"] for t in call(port, rpc("tools/list"))[1]["result"]["tools"]]
    assert names == [t["name"] for t in H.T.tools(web=False) if t["name"] in H.T.NAMES] + [
        "names", "citations", "find_books", "compare", "show_page", "page_image"]      # no chat service: no web, no files
    for bad in ("make_file", "web_read", "catholic_search"):
        res = call(port, rpc("tools/call", {"name": bad, "arguments": {}}))[1]["result"]
        assert res["isError"]
    assert not seen
    res = call(port, rpc("tools/call", {"name": "search", "arguments": {"query": "regno"}}))[1]
    assert not res["result"]["isError"] and seen == [("search", {"query": "regno"})]


def test_off_without_a_good_token(tmp_path):
    f = tmp_path / "token"
    f.write_text("short")
    said = []
    assert H.start(None, {}, log=said.append) is None and not said
    env = {"BIBLICA_MCP_HTTP_PORT": "0", "BIBLICA_MCP_TOKEN_FILE": str(f)}
    assert H.start(None, env, log=said.append) is None
    assert H.start(None, {"BIBLICA_MCP_HTTP_PORT": "0"}, log=said.append) is None
    f.write_text(TOKEN)
    assert H.start(None, {**env, "BIBLICA_MCP_HTTP_PORT": "70000"}, log=said.append) is None
    assert len(said) == 3


class Book:
    def __init__(self, source):
        self.meta = {"source": source}


def test_links_on_passages():
    books = {"a1": Book("x/A.pdf"), "e1": Book("x/E.zip")}
    base = H.link_base(("*.example.org", "lib.example.org"), {})
    assert base == "https://lib.example.org"
    out = H.add_links({"hits": [{"book_id": "a1", "pdf_page": 7}, {"book_id": "e1", "line": 3},
                                {"book_id": "zz", "pdf_page": 1}]}, base, books)["hits"]
    assert out[0]["page_link"] == "https://lib.example.org/open?book=a1&pdf=7"
    assert out[0]["pdf_link"] == "https://lib.example.org/open?book=a1&pdf=7&as=pdf"
    assert H.pdf_link(base, "a1", None) == "https://lib.example.org/api/pdf?book=a1"
    assert out[1]["page_link"].endswith("book=e1&line=3") and "pdf_link" not in out[1]
    assert "page_link" not in out[2]
    read = H.add_links({"book": {"book_id": "a1"}, "pages": [{"pdf_page": 2}]}, base, books)
    assert read["pages"][0]["page_link"].endswith("book=a1&pdf=2")
    chunk = H.add_links({"book": {"book_id": "a1"}, "chunks": [{"pdf_pages": "4-5"}]}, base, books)
    assert chunk["chunks"][0]["page_link"].endswith("book=a1&pdf=4")
    assert H.add_links({"book_id": "a1"}, None, books) == {"book_id": "a1"}


def test_extra_tools_are_checked():
    seen = []

    def run(name, args):
        seen.append(name)
        return {"ok": True}

    def call_(name, args, service=True):
        msg = rpc("tools/call", {"name": name, "arguments": args})
        return H.handle(msg, run, H.X.specs(service))["result"]

    assert call_("compare", {"ref": "Mk 1,1"})["isError"]
    assert call_("find_books", {"nope": 1})["isError"]
    assert call_("web_read", {"url": "https://www.vatican.va/x"}, service=False)["isError"]
    assert not seen
    assert not call_("find_books", {"author": "marcus"})["isError"]
    assert not call_("make_file", {"format": "pdf", "title": "t", "content": "c"})["isError"]
    assert seen == ["find_books", "make_file"]
    listed = H.handle(rpc("tools/list"), run, H.X.specs(True))["result"]["tools"]
    assert {t["name"] for t in listed} >= set(H.X.CHAT_TOOLS)
    assert [t["name"] for t in listed if not t["annotations"]["readOnlyHint"]] == ["make_file"]


class Meta(Book):
    def __init__(self, bid, author, **meta):
        self.meta, self.authors, self.book_id = {"source": "x/a.pdf", **meta}, [author], bid

    def brief(self):
        return {"book_id": self.book_id, "author": self.authors[0], "title": self.meta.get("title"),
                "path": "library/x.md", "source": self.meta["source"]}


def test_find_books_and_file_link():
    books = [Meta("a", "Marcus, Joel", title="Mark 1-8", year=2000, lang="en", gospel=["Mark"]),
             Meta("b", "Légasse, Simon", title="Marco", year="1997", lang="it", gospel=["Mark"]),
             Meta("t", "KJV", title="Bible", genre=["bible text"])]

    class M:
        @staticmethod
        def books():
            return {b.book_id: b for b in books}

    skip = lambda m: "bible text" in (m.get("genre") or [])      # noqa: E731
    out = H.X.find_books(M, {}, skip)
    assert out["total"] == 2 and out["langs"] == {"it": 1, "en": 1} and "path" not in out["books"][0]
    assert [b["book_id"] for b in H.X.find_books(M, {"author": "legasse"}, skip)["books"]] == ["b"]
    assert H.X.find_books(M, {"year_from": 1999, "gospel": "mark"}, skip)["total"] == 1

    class Files:
        def used(self, via):
            return 0

        def make(self, args, via=None):
            return {"url": "/api/chat/file?id=" + "a" * 22, "name": "x.pdf"}

    class Service:
        files = Files()

    out = H.X.run("make_file", {}, M, None, Service(), None, "https://lib.example.org", skip)
    assert out["url"].startswith("https://lib.example.org/api/chat/file?id=")


def test_instructions_fit_the_host():
    text = H.handle(rpc("initialize"), None)["result"]["instructions"]
    assert len(text) <= 4096, len(text)
    assert all(len(t["description"]) <= 16384
               for t in H.handle(rpc("tools/list"), None, H.X.specs(True))["result"]["tools"])


def test_page_view(monkeypatch):
    tools = {t["name"]: t for t in H.handle(rpc("tools/list"), None)["result"]["tools"]}
    assert tools["show_page"]["_meta"]["ui"]["resourceUri"] == H.A.URI
    assert tools["page_image"]["_meta"]["ui"]["visibility"] == ["app"]
    listed = H.handle(rpc("resources/list"), None)["result"]["resources"]
    assert [r["mimeType"] for r in listed] == ["text/html;profile=mcp-app"]
    got = H.handle(rpc("resources/read", {"uri": H.A.URI}), None)["result"]["contents"][0]
    assert "ui/initialize" in got["text"] and "innerHTML" not in got["text"]
    assert "error" in H.handle(rpc("resources/read", {"uri": "file:///etc/passwd"}), None)

    def call_(run):
        msg = rpc("tools/call", {"name": "page_image", "arguments": {"book": "a", "pdf_page": 1}})
        return H.handle(msg, run)["result"]

    res = call_(lambda n, a: {"image": "data:image/jpeg;base64,AAAA"})
    assert res["content"][0]["text"] == "page image" and res["structuredContent"]["image"]
    monkeypatch.setenv("BIBLICA_MCP_PAGE_VIEW", "0")       # switched off on its own
    assert H.handle(rpc("resources/list"), None)["result"]["resources"] == []
    assert call_(lambda n, a: {})["isError"]
    assert "find_books" in [t["name"] for t in H.handle(rpc("tools/list"), None)["result"]["tools"]]


def test_file_limits_and_switch(monkeypatch):
    class Files:
        size, made = 0, 0

        def used(self, via):
            return self.size

        def make(self, args, via=None):
            assert via == "mcp"
            self.made += 1
            return {"url": "/x"}

    files = Files()
    monkeypatch.setattr(H.X, "FILES", H.X.Limit(1, 3, 100))
    for _ in range(3):
        assert "url" in H.X.make_file(files, {})
    assert "too many" in H.X.make_file(files, {})["error"] and files.made == 3
    monkeypatch.setattr(H.X, "FILES", H.X.Limit(1, 3, 100))
    files.size = H.X.FILES_MAX_BYTES
    assert "full" in H.X.make_file(files, {})["error"]
    busy = H.X.Limit(1, 3, 100)
    busy.running.acquire = lambda timeout=None: False
    assert "at once" in busy.run("files", dict)["error"]
    monkeypatch.setenv("BIBLICA_MCP_FILES", "0")
    names = [t["name"] for t in H.X.specs(True)]
    assert "make_file" not in names and "file_content" not in names and "web_read" in names

    assert [t for t in H.handle(rpc("tools/list"), None)["result"]["tools"]
            if t["name"] == "show_page"][0]["title"] == "Trang sách"


def test_web_tools_are_limited(monkeypatch):
    class Service:
        calls = 0

        def tool(self, body):
            self.calls += 1
            return {"text": "ok"}

    svc = Service()
    monkeypatch.setattr(H.X, "WEB", H.X.Limit(4, 2, 100))
    out = [H.X.run("web_read", {"url": "https://vatican.va/"}, None, None, svc, None, None, None) for _ in range(3)]
    assert svc.calls == 2 and "too many" in out[2]["error"]


def test_many_requests_at_once(server):
    port, _ = server
    with cf.ThreadPoolExecutor(75) as pool:
        codes = list(pool.map(lambda _i: call(port, rpc("ping"))[0], range(150)))
    assert codes == [200] * 150


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_page_view_script_parses(tmp_path):
    js = H.A.HTML.read_text(encoding="utf-8").split("<script>")[1].split("</script>")[0]
    (tmp_path / "view.js").write_text(js, encoding="utf-8")
    done = subprocess.run(["node", "--check", str(tmp_path / "view.js")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_a_full_server_answers_busy(monkeypatch):
    monkeypatch.setattr(H, "CALL_WAIT_S", 0.05)
    release, running = threading.Event(), threading.Semaphore(0)

    def slow(name, args):
        running.release()
        release.wait(5)
        return {"hits": []}

    srv = H.Listener(("127.0.0.1", 0), H.make_handler(TOKEN, slow))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        msg = rpc("tools/call", {"name": "search", "arguments": {"query": "x"}})
        with cf.ThreadPoolExecutor(3) as pool:
            held = [pool.submit(call, port, msg) for _ in range(H.MAX_CALLS)]
            for _ in held:
                assert running.acquire(timeout=5)
            res = call(port, msg)[1]["result"]
            release.set()
        assert res["isError"] and "thử lại" in res["content"][0]["text"]
    finally:
        release.set()
        srv.shutdown()
        srv.server_close()


def test_a_call_nobody_awaits_is_dropped_and_waits_are_logged(monkeypatch):
    import socket
    a, b = socket.socketpair()
    assert not H.hung_up(a)
    b.send(b"x")
    assert not H.hung_up(a)                    # more to read is not a hang-up
    b.close()
    a.recv(1)
    assert H.hung_up(a)
    a.close()
    logged, ran = [], []
    monkeypatch.setattr(H.applog, "write", lambda kind, rec: logged.append((kind, rec)))
    monkeypatch.setattr(H, "hung_up", lambda _s: True)
    srv = H.Listener(("127.0.0.1", 0), H.make_handler(TOKEN, lambda n, a_: ran.append(n)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        call(srv.server_address[1], rpc("tools/call", {"name": "search", "arguments": {"query": "x"}}))
    finally:
        srv.shutdown()
        srv.server_close()
    assert not ran and logged[0][0] == "mcp" and logged[0][1]["end"] == "gone"
    assert set(logged[0][1]) >= {"tool", "slot_s", "lock_s", "total_s"}


def test_queue_time_is_shared_and_a_late_hang_up_is_seen():
    import chat as C
    seen = []

    class Lock:
        def acquire(self, timeout):
            seen.append(timeout)
            return True

        def release(self):
            seen.append("released")

    class Caller:
        def left(self):
            return 7.0

        def gone(self):
            return True

        def waited(self, s):
            pass

    class M:
        @staticmethod
        def tool_search():
            raise AssertionError("nobody awaits this")

    run = C.make_tool_runner(M, Lock(), None, busy_s=20, caller=Caller())
    assert "gave up" in run("tool_search", [], {})["error"] and seen == [7.0, "released"]
