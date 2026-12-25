# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "zstandard>=0.22"]
# ///
"""Tests for tools/webapp/server.py (P8.3a). No model is loaded: the MCP functions the server
calls are replaced by fakes, and the library points at an empty folder.

Run: uv run --with pytest pytest tools/webapp/test_server.py
"""
from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as W  # noqa: E402


class FakeRender:
    class _Pool:
        def submit(self, fn, *a):
            class F:
                def result(self_inner):
                    return fn(*a)
            return F()

    def pool(self):
        return self._Pool()


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    """A preload that takes 1 s and records whether a search ran while it was loading."""
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path))
    W.M.reset()
    state = {"loading": False, "overlap": 0, "searches": 0}
    gate = threading.Event()

    def preload():
        state["loading"] = True
        gate.wait(5)                       # the test decides when loading ends
        state["loading"] = False

    def tool_search(query, mode="hybrid", k=10, ref=None, **kw):
        if state["loading"]:
            state["overlap"] += 1          # the RecursionError bug: a search during the load
        state["searches"] += 1
        return {"mode": mode, "hits": [], "elapsed_s": 0.0}

    monkeypatch.setattr(W.M, "preload", preload)
    monkeypatch.setattr(W.M, "tool_search", tool_search)
    monkeypatch.setattr(W, "RENDER", FakeRender())
    monkeypatch.setattr(W, "LOADING_WAIT_S", 0.2)
    yield state, gate
    gate.set()
    W.M.reset()


def serve(app, token=None):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.make_handler(app, token))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, dict(e.headers), (json.loads(body) if body.startswith(b"{") else body)


def test_search_during_preload_is_503_then_works(fakes):
    state, gate = fakes
    app = W.App(preload=True)
    srv, base = serve(app)
    try:
        # sent right at startup, while the models load: a clean 503, not a crash
        code, hdr, body = get(base + "/api/search?q=regno+di+Dio")
        assert code == 503
        assert body["status"] == "loading" and hdr.get("Retry-After") == "2"
        assert state["overlap"] == 0
        assert get(base + "/api/status")[2]["models_ready"] is False
        gate.set()                                      # loading ends
        assert app.ready.wait(5)
        code, _, body = get(base + "/api/search?q=regno+di+Dio")
        assert code == 200 and body["n"] == 0
        assert state["overlap"] == 0                    # no search ever ran during the load
    finally:
        srv.shutdown()


def test_search_waits_for_a_short_load(fakes, monkeypatch):
    """A load that ends within LOADING_WAIT_S is waited for: the search answers 200."""
    state, gate = fakes
    monkeypatch.setattr(W, "LOADING_WAIT_S", 3)
    app = W.App(preload=True)
    srv, base = serve(app)
    try:
        threading.Timer(0.3, gate.set).start()
        code, _, _ = get(base + "/api/search?q=messianic+secret")
        assert code == 200 and state["overlap"] == 0
    finally:
        srv.shutdown()


def test_concurrent_searches_at_startup_never_overlap_the_load(fakes):
    state, gate = fakes
    app = W.App(preload=True)
    srv, base = serve(app)
    try:
        codes = []
        ts = [threading.Thread(target=lambda: codes.append(get(base + "/api/search?q=x")[0])) for _ in range(6)]
        for t in ts:
            t.start()
        time.sleep(0.05)
        gate.set()
        for t in ts:
            t.join()
        assert set(codes) <= {200, 503} and state["overlap"] == 0
    finally:
        srv.shutdown()


def test_access_rules(fakes):
    state, gate = fakes
    gate.set()
    app = W.App(preload=False)
    srv, base = serve(app, token="t0ken")
    try:
        assert get(base + "/api/status")[0] == 401
        assert get(base + "/api/status", {"X-Biblica-Token": "t0ken"})[0] == 200
        assert get(base + "/api/status", {"X-Biblica-Token": "t0ken", "Host": "evil.example"})[0] == 403
    finally:
        srv.shutdown()
    assert W.loopback("127.0.0.1") and W.loopback("::1") and W.loopback("localhost")
    assert not W.loopback("0.0.0.0") and not W.loopback("192.168.1.5")
    assert W.main(["--host", "0.0.0.0"]) == 2


# ---------------------------------------------------------------- page-less books, lowercase refs

def _front(**kw) -> str:
    return "---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in kw.items()) + "---\n\n"


@pytest.fixture
def lib(monkeypatch, tmp_path):
    """A library with one paged book (PDF markers) and one DOCX translation without markers."""
    d = tmp_path / "Commentari - Marco"
    d.mkdir()
    (d / "Rossi, A., Marco (2001).pdf.md").write_text(
        _front(book_id="aaaa00000001", author=["Rossi, A."], title="Marco", year="2001", lang="it",
               gospel=["Mark"], source="Commentari - Marco/Rossi, A., Marco (2001).pdf")
        + "<!-- p. 10 | pdf 12 -->\nIl seme cresce da sé (Mc 4,28).\n\n<!-- p. 11 | pdf 13 -->\nAltro testo.\n",
        encoding="utf-8")
    body = "\n\n".join(f"Đoạn {i}: Chúa Giêsu nói về hạt giống (Mc 4,{i % 30 + 1})." for i in range(1, 200))
    (d / "Nguyen, B., Mark (2022) VIET.docx.md").write_text(
        _front(book_id="bbbb00000002", author=["Nguyen, B."], title="Mark", year="2022", lang="vi",
               gospel=["Mark"], kind="docx", source="Commentari - Marco/Nguyen, B., Mark (2022) VIET.docx")
        + body + "\n", encoding="utf-8")
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path))
    monkeypatch.setenv("BIBLICA_CATALOG", str(tmp_path / "no-catalog.sqlite"))
    W.M.reset()
    yield tmp_path
    W.M.reset()


def test_read_pageless_book_by_line(lib):
    app = W.App(preload=False)
    r = app.read({"book": "bbbb00000002", "line": "120", "hl": "Đoạn 55"})
    assert "error" not in r, r
    assert r["pageless"] is True and "pages" not in r
    a, z = r["lines"]
    assert a <= 120 <= z and "hạt giống" in r["markdown"]
    assert r["prev_line"] and r["next_line"] and r["n_lines"] > z
    assert r["meta"]["has_pdf"] is False
    # paging forward and back: the windows meet without a gap or an overlap
    nxt = app.read({"book": "bbbb00000002", "line": str(r["next_line"])})
    assert nxt["lines"][0] == z + 1
    prv = app.read({"book": "bbbb00000002", "line": str(r["prev_line"])})
    assert prv["lines"][1] == a - 1
    first = app.read({"book": "bbbb00000002", "line": "1"})
    assert first["prev_line"] is None


def test_reader_shows_long_texts_whole(lib, monkeypatch):
    """The Reader showed the first PAGE_CHARS of a page or window and nothing said so; the next
    window started after the part left out."""
    app = W.App(preload=False)
    monkeypatch.setattr(W.M, "PAGE_CHARS", 200)
    for book in ("bbbb00000002", "aaaa00000001"):
        lines, pages = W.M.load(W.M.resolve(book).path)
        if pages:
            i = max(range(len(pages) - 1), key=lambda j: pages[j + 1].line - pages[j].line)
            got = app.read({"book": book, "pdf": str(pages[i].pdf)})["pages"][0]
            want = "\n".join(lines[pages[i].line:pages[i + 1].line - 1]).strip("\n")
        else:
            got = app.read({"book": book, "line": "60"})
            want = "\n".join(lines[got["lines"][0] - 1:got["lines"][1]]).strip("\n")
        assert got["markdown"] == want and "truncated" not in got
        assert pages or len(want) > 200


def test_read_pageless_through_http_is_200(lib):
    app = W.App(preload=False)
    srv, base = serve(app)
    try:
        code, _, body = get(base + "/api/read?book=bbbb00000002&line=40")
        assert code == 200 and body["pageless"] is True
        code, _, body = get(base + "/api/cite?book=bbbb00000002")
        assert code == 200 and body["pageless"] is True and "no printed page" in body["warning"]
        assert "p." not in body["short"]
        # a paged book still reads by pdf page, with neighbours
        code, _, body = get(base + "/api/read?book=aaaa00000001&pdf=12")
        assert code == 200 and body["pages"][0]["printed_page"] == "10" and body["next"] == 13
        code, _, body = get(base + "/api/cite?book=aaaa00000001&pdf=12")
        assert code == 200 and "pageless" not in body and body["printed_page"] == "10"
        assert body["style"] == "chicago"                     # P8.7: Chicago by default
        code, _, body = get(base + "/api/cite?book=aaaa00000001&pdf=12&style=biblicum&ref=Mc+1,16-20")
        assert code == 200 and body["style"] == "biblicum" and body["ref"] == "Mk 1,16-20"
        code, _, body = get(base + "/api/cite?book=aaaa00000001&pdf=12&style=apa")
        assert "unknown citation style" in body.get("error", "")
    finally:
        srv.shutdown()


def test_pages_lists_the_whole_book(lib):
    """P8.3e: the PDF reader lays out every page from /api/pages (pdf, printed, size)."""
    app = W.App(preload=False)
    srv, base = serve(app)
    try:
        code, _, body = get(base + "/api/pages?book=aaaa00000001")
        assert code == 200 and body["book"] == "aaaa00000001"
        assert [p[:2] for p in body["pages"]] == [[12, "10"], [13, "11"]]
        assert body["pages"][0][2:] == [None, None]          # no book JSON: size unknown
        code, _, body = get(base + "/api/pages?book=bbbb00000002")
        assert code == 200 and body["pages"] == [] and body["has_pdf"] is False
        assert get(base + "/api/pages?book=nosuchbook")[0] in (400, 404)
    finally:
        srv.shutdown()


@pytest.mark.parametrize("q,ref", [
    ("mc 4,13", "Mark.4.13"), ("Mc 4,13", "Mark.4.13"), ("mt 5,3-12", "Matt.5.3-Matt.5.12"),
    ("ga 3,16", "John.3.16"), ("lc 7,46", "Luke.7.46"), ("mk 4:26-29", "Mark.4.26-Mark.4.29"),
    ("mc 4,13 hạt giống", "Mark.4.13"),
])
def test_detect_lowercase_reference(q, ref):
    d = W.detect(q)
    assert d["kind"] == "ref" and d["ref"] == ref


@pytest.mark.parametrize("q", ["le 4,13 ragioni", "regno di Dio", "messianic secret", "come 4,13"])
def test_detect_no_false_reference(q):
    assert W.detect(q)["kind"] != "ref"


def test_search_lowercase_ref_uses_ref_filter(fakes):
    """`q=mc 4,13&lang=vi` reaches tool_search as a ref filter, not as text."""
    state, gate = fakes
    gate.set()
    seen = {}

    def tool_search(query, mode="hybrid", k=10, ref=None, **kw):
        seen.update(query=query, ref=ref, **kw)
        return {"mode": mode, "hits": []}
    W.M.tool_search = tool_search
    app = W.App(preload=False)
    r = app.search({"q": "mc 4,13", "lang": "vi"})
    assert r["detected"]["kind"] == "ref" and r["ref"] == "Mark.4.13"
    assert seen["ref"] == "Mark.4.13" and seen["query"] == "" and seen["lang"] == "vi"


def test_search_leaves_out_authors_and_books(fakes, monkeypatch):
    """P8.3q: `xauthor` and `xbook` (comma-separated) reach tool_search as not_author and
    not_book, and the genre search's filter as well; empty items are dropped."""
    state, gate = fakes
    gate.set()
    seen = {}

    def tool_search(query, mode="hybrid", k=10, ref=None, **kw):
        seen.clear(); seen.update(kw)
        return {"mode": mode, "hits": []}
    monkeypatch.setattr(W.M, "tool_search", tool_search)
    app = W.App(preload=False)
    app.search({"q": "regno di Dio", "xauthor": "Marcus, ,Gundry", "xbook": "abc123def456"})
    assert seen["not_author"] == ["Marcus", "Gundry"] and seen["not_book"] == ["abc123def456"]
    app.search({"q": "regno di Dio"})
    assert "not_author" not in seen and "not_book" not in seen
    flt = {}
    monkeypatch.setattr(W.M, "search_index", lambda text, mode, f, k, allowed, exclude=None: flt.update(f) or [])
    app.search({"q": "regno di Dio", "genre": "patristic", "xauthor": "Marcus"})
    assert flt["not_author"] == ["Marcus"] and flt["not_book"] is None and flt["genre"] == "patristic"


# ---------------------------------------------------------------- error reports (feature 12)

def post(url, body, headers=None, raw=None):
    data = raw if raw is not None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        b = e.read()
        return e.code, (json.loads(b) if b.startswith(b"{") else b)


def test_report_saved_as_one_json_line(lib, monkeypatch):
    out = lib / "reports.jsonl"
    monkeypatch.setenv("BIBLICA_REPORTS", str(out))
    app = W.App(preload=False)
    srv, base = serve(app)
    try:
        long_sel = "parola sbagliata " * 40                       # 680 characters
        code, body = post(base + "/api/report", {
            "book": "aaaa00000001", "pdf_page": 12, "kind": "wrong_word", "selected": long_sel,
            "correction": "parola giusta", "note": "accento perso", "block_id": "p12b3"})
        assert code == 200 and body["ok"] is True
        code, _ = post(base + "/api/report", {"book": "bbbb00000002", "line": 40, "kind": "other"})
        assert code == 200
        lines = out.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2
        rec = json.loads(lines[0])
        assert rec["book_id"] == "aaaa00000001" and rec["pdf_page"] == 12
        assert rec["printed_page"] == "10"                       # filled from the page markers
        assert rec["kind"] == "wrong_word" and rec["block_id"] == "p12b3"
        assert len(rec["selected"]) <= W.REPORT_SPAN            # book text kept short
        assert rec["correction"] == "parola giusta" and rec["ts"]
        rec2 = json.loads(lines[1])
        assert rec2["line"] == 40 and rec2["pdf_page"] is None and rec2["selected"] is None
    finally:
        srv.shutdown()


def test_report_rejects_bad_input_and_cross_site(lib, monkeypatch):
    out = lib / "reports.jsonl"
    monkeypatch.setenv("BIBLICA_REPORTS", str(out))
    app = W.App(preload=False)
    srv, base = serve(app)
    try:
        ok = {"book": "aaaa00000001", "pdf_page": 12, "kind": "other"}
        assert post(base + "/api/report", {**ok, "kind": "spam"})[0] == 400
        assert post(base + "/api/report", {**ok, "book": "../../etc/passwd"})[0] == 400
        assert post(base + "/api/report", None, raw=b"{not json")[0] == 400
        # a form post from another site: wrong content type, or a foreign Origin
        assert post(base + "/api/report", ok, {"Content-Type": "text/plain"})[0] == 415
        assert post(base + "/api/report", ok, {"Origin": "https://evil.example"})[0] == 403
        assert post(base + "/api/report", ok, {"Host": "evil.example"})[0] == 403
        assert post(base + "/api/report", ok, {"Origin": base})[0] == 200
        assert len(out.read_text().splitlines()) == 1
    finally:
        srv.shutdown()


def test_report_needs_token_when_set(lib, monkeypatch):
    monkeypatch.setenv("BIBLICA_REPORTS", str(lib / "r.jsonl"))
    app = W.App(preload=False)
    srv, base = serve(app, token="t0ken")
    try:
        ok = {"book": "aaaa00000001", "pdf_page": 12, "kind": "other"}
        assert post(base + "/api/report", ok)[0] == 401
        assert post(base + "/api/report", ok, {"X-Biblica-Token": "t0ken"})[0] == 200
    finally:
        srv.shutdown()


def test_page_quality():
    b = W.M.Book("x", Path("/x.md"), "library/x.md", {"engines": {"local:tesseract-5.5.4": 3}})
    assert W.page_quality(b, [], {"route": "text_layer"}) == {
        "source": "text_layer", "route": "text_layer", "review": False, "weak": False, "reasons": []}
    q = W.page_quality(b, ["review"], {"route": "local:tesseract-5.5.4"})
    assert q["source"] == "ocr" and q["weak"] and q["review"]
    assert W.page_quality(b, [], {"route": "local:tesseract", "escalated": True})["source"] == "ocr_claude"
    assert W.page_quality(b, [], {"route": "api:claude:sonnet"})["source"] == "ocr_claude"
    assert W.page_quality(b, [], None)["source"] == "ocr"                 # from the book's engines
    d = W.M.Book("d", Path("/d.md"), "library/d.md", {"kind": "docx"})
    assert W.page_quality(d, [], None) == {"source": "digital", "route": None, "review": False,
                                           "weak": False, "reasons": []}


def test_read_carries_quality(lib):
    app = W.App(preload=False)
    assert app.read({"book": "aaaa00000001", "pdf": "12"})["quality"]["source"] in ("unknown", "ocr", "text_layer")
    assert app.read({"book": "bbbb00000002", "line": "10"})["quality"]["source"] == "digital"


# ---------------------------------------------------------------- verse workspace: Compare

@pytest.fixture
def cmp_index(lib, monkeypatch):
    """A tiny chunk index and verse index for the two fixture books."""
    import sqlite3
    idx, refs = lib / "idx.sqlite", lib / "idx.refs.sqlite"
    c = sqlite3.connect(idx)
    c.execute("create table chunks(id integer primary key, path text, line_start int, line_end int, "
              "pdf_start int, printed_start text, text text)")
    rossi = "library/Commentari - Marco/Rossi, A., Marco (2001).pdf.md"
    c.executemany("insert into chunks values (?,?,?,?,?,?,?)", [
        (1, rossi, 9, 9, 12, "10", "Il seme cresce da sé (Mc 4,28)."),
        (2, rossi, 12, 12, 13, "11", "Bianchi A., Il seme, Roma 1990.\nVerdi B., Parabole, Milano 1985.\n"
                                     "Neri C., Marco 4, Torino 2001.\nGialli D., Semi, Bari 1999."),
        (3, "library/Commentari - Marco/Nguyen, B., Mark (2022) VIET.docx.md", 5, 9, None, None,
         "Đoạn: hạt giống (Mc 4,28)."),
    ])
    c.commit()
    c.close()
    r = sqlite3.connect(refs)
    r.execute("create table verses(chunk_id int, book_id text, osis text, k1 int, k2 int, implicit int, "
              "kind text, line int, pdf int, printed text, ref text)")
    import verse_index as VI
    v28, c0, c9 = VI.key("Mark", 4, 28), VI.key("Mark", 4, 0), VI.key("Mark", 4, 999)
    r.executemany("insert into verses values (?,?,?,?,?,?,?,?,?,?,?)", [
        (1, "aaaa00000001", "Mark.4.28", v28, v28, 0, "explicit", 9, 12, "10", "Mc 4,28"),
        (2, "aaaa00000001", "Mark.4", c0, c9, 0, "explicit", 12, 13, "11", "Marco 4"),
        (3, "bbbb00000002", "Mark.4.28", v28, v28, 0, "explicit", 7, None, None, "Mc 4,28"),
    ])
    r.commit()
    r.close()
    monkeypatch.setenv("BIBLICA_INDEX", str(idx))
    monkeypatch.setenv("BIBLICA_REF_INDEX_FILE", str(refs))
    monkeypatch.setattr(W.M, "ref_chunks", lambda bk, a, z: {1: 1.0, 2: 2.0, 3: 1.0})
    for name in ("idx", "refs"):                       # per-thread connections of the server
        if hasattr(W._refs_local, name):
            delattr(W._refs_local, name)
    yield
    for name in ("idx", "refs"):
        if hasattr(W._refs_local, name):
            delattr(W._refs_local, name)


def test_compare_two_books(cmp_index):
    app = W.App(preload=False)
    r = app.compare({"ref": "mc 4,26-29", "books": "aaaa00000001,bbbb00000002"})
    assert "error" not in r, r
    assert r["osis"] == "Mark.4.26-Mark.4.29" and [b["book_id"] for b in r["books"]] == ["aaaa00000001", "bbbb00000002"]
    rossi = r["books"][0]
    # the bibliography-shaped chunk (score 2.0) is left out; the commentary passage stays
    assert [p["chunk_id"] for p in rossi["passages"]] == [1]
    p = rossi["passages"][0]
    assert p["printed_page"] == "10" and p["pdf_page"] == 12 and p["cited"] == ["Mc 4,28"]
    nguyen = r["books"][1]
    assert nguyen["passages"][0]["pdf_page"] is None and nguyen["passages"][0]["line"] == 5


def test_compare_errors(cmp_index):
    app = W.App(preload=False)
    assert "error" in app.compare({"ref": "Mc 4,26", "books": ""})
    assert "error" in app.compare({"ref": "not a reference", "books": "aaaa00000001"})
    r = app.compare({"ref": "Mc 4,26", "books": "aaaa00000001,nope,a,b,c"})
    assert len(r["books"]) == W.MAX_COMPARE and "error" in r["books"][1]


def test_looks_like_bibliography():
    assert W.looks_like_bibliography("Dieterlé C., Le jeu, Genève 1991.\nDillon R.J., Authority, CBQ 1995.\n"
                                     "Di Marco A.-S., Ipsissima, 2001.\nDonahue J.R., Mark, 2002.")
    assert not W.looks_like_bibliography("La parabola del seme (Mc 4,26-29) mostra che il regno cresce.\n"
                                         "Marcus J., invece, legge diversamente.")


def test_looks_like_index():
    """Decision 0104: index pages typed as body leave the default search results."""
    scripture = "\n".join(["25:32 228, 263", "25:34 228, 230, 282, 352", "25:34-40 344", "25:35 502",
                           "25:35-36 229, 450, 502", "25:36 107, 361", "25:37 134, 228, 230, 332"])
    authors = "\n".join(["Lohse, E.", "9, 96, 197, 297, 426,", "438, 444", "Loisy, A. F.", "197",
                         "Luz, U. 12, 45, 301", "Lyonnet, S. 88", "Mann, C. S. 14, 15n3"])
    italian = "\n".join(["13,9: 19, 180, 364, 354", "13,9bc: 9", "13,9-13: 33, 49, 390",
                         "13,10: 57, 115, 132,", "309, 3583, 347", "13,11: 93, 384", "13,20: 25, 66, 85, 269"])
    for t in (scripture, authors, italian):
        assert W.looks_like_index(t), t
    prose = ("Gesù annunzia la pienezza dei tempi (Mc 1,15; cf. Gal 4,4).\nIl regno di Dio è vicino: "
             "cf. Mt 3,2; 4,17; 10,7.\n") * 4
    footnote = ("[^p92-1]: Cf. 1:1, 5, 14–15, 21–22, 28, 32–34, 39, 45; 2:1–2, 13, 15; 3:6, 7–12;\n"
                "    4:1–2, 33–34; 5:21; 6:1, 6b, 7, 12–13, 30–33, 53–56; 7:1–2, 24, 31;\n") * 4
    for t in (prose, footnote, "1:1 2\n3:4 5"):
        assert not W.looks_like_index(t), t


# ---------------------------------------------------------------- verse workspace: Positions

def test_positions_calls_the_mcp_public_signature(lib, fakes, monkeypatch):
    state, gate = fakes
    gate.set()
    seen = {}

    def tool_positions(claim=None, ref=None, k_authors=8, mode="hybrid", gospel=None, lang=None,
                       year_from=None, year_to=None, *, queries=None, exclude_ids=None, pool=150):
        seen.update(claim=claim, ref=ref, k_authors=k_authors, lang=lang)
        return {"claim": claim, "mode": mode, "n_authors": 1, "elapsed_s": 0.1, "note": "rank is relevance",
                "positions": [{"rank": 1, "id": 7, "book_id": "aaaa00000001", "author": "Rossi, A.",
                               "title": "Marco", "year": "2001", "printed_page": "10", "pdf_page": 12,
                               "snippet": "Il seme cresce da sé", "refs": ["Mark.4.28"]}]}
    monkeypatch.setattr(W.M, "tool_positions", tool_positions)
    app = W.App(preload=False)
    srv, base = serve(app)
    try:
        code, _, body = get(base + "/api/positions?claim=il+seme+cresce&ref=mc+4,26-29&k_authors=30")
        assert code == 200, body
        assert seen == {"claim": "il seme cresce", "ref": "mc 4,26-29", "k_authors": 20, "lang": None}
        p = body["positions"][0]
        assert p["genre"] == [] and p["lang"] == "it" and p["full_title"] == "Marco"
        assert get(base + "/api/positions?claim=")[0] == 400
    finally:
        srv.shutdown()


def test_positions_during_preload_is_503(fakes, monkeypatch):
    state, gate = fakes
    monkeypatch.setattr(W.M, "tool_positions", lambda *a, **k: pytest.fail("called during the load"))
    app = W.App(preload=True)
    srv, base = serve(app)
    try:
        code, hdr, body = get(base + "/api/positions?claim=x&ref=Mc+4,26")
        assert code == 503 and body["status"] == "loading"
    finally:
        gate.set()
        srv.shutdown()


def test_compare_pins_the_passage_chosen_in_positions(cmp_index):
    app = W.App(preload=False)
    # chunk 2 (a reading list, normally left out) pinned: it comes first, marked
    r = app.compare({"ref": "Mc 4,26-29", "books": "aaaa00000001,bbbb00000002", "pin": "aaaa00000001:2,x:y"})
    ps = r["books"][0]["passages"]
    assert [p["chunk_id"] for p in ps] == [2, 1] and ps[0]["pinned"] and not ps[1]["pinned"]


def test_load_more_passes_the_shown_ids_and_says_when_the_list_ends(fakes, monkeypatch):
    """P8.3h: `after` (chunk ids already shown) reaches tool_search as exclude_ids; `end` says
    whether the index has more; past MAX_AFTER the search refuses politely."""
    state, gate = fakes
    seen = {}

    def tool_search(query, mode="hybrid", k=10, ref=None, exclude_ids=None, **kw):
        seen["exclude"], seen["k"] = list(exclude_ids or []), k
        n = 3 if exclude_ids else k                     # page 2: fewer than asked, the end
        return {"mode": mode, "hits": [], "elapsed_s": 0.0} if not n else \
            {"mode": mode, "elapsed_s": 0.0,
             "hits": [{"path": "x.md", "line": i, "chunk_id": 100 + i} for i in range(n)]}

    monkeypatch.setattr(W.M, "tool_search", tool_search)
    monkeypatch.setattr(W, "hit_refs", lambda *a: [])
    gate.set()
    app = W.App(preload=True)
    srv, base = serve(app)
    try:
        assert app.ready.wait(5)
        code, _, body = get(base + "/api/search?q=messianic+secret&k=5")
        assert code == 200 and body["n"] == 5 and body["end"] is False and seen["exclude"] == []
        code, _, body = get(base + "/api/search?q=messianic+secret&k=5&after=100,101,c102,x")
        assert code == 200 and seen["exclude"] == [100, 101, 102] and body["end"] is True
        many = ",".join(str(i) for i in range(W.MAX_AFTER))
        code, _, body = get(base + "/api/search?q=messianic+secret&after=" + many)
        assert body["end"] is True and body["hits"] == [] and "at most" in body["error"]
    finally:
        srv.shutdown()


def test_reader_windows_of_a_book_without_pages_meet_exactly(lib):
    """Next, Next, … to the end shows every line once: a window asked for past the last line was
    moved back and showed up to 19 lines again."""
    app = W.App(preload=False)
    f = W.M.resolve("bbbb00000002").path
    head = f.read_text(encoding="utf-8").split("\n---\n")[0] + "\n---\n"
    for n in range(30, 130, 7):
        f.write_text(head + "\n".join(f"line {i}" for i in range(n)), encoding="utf-8")
        W.M.file_pages.cache_clear()
        total, at, line = len(W.M.load(f)[0]), None, 1
        while line:
            r = app.read({"book": "bbbb00000002", "line": str(line)})
            # the first window starts under the front matter
            assert r["lines"][0] == (head.count("\n") + 1 if at is None else at + 1), (total, line, r["lines"])
            at, line = r["lines"][1], r["next_line"]
        assert at == total
    # a chat's shorter window past the end holds the last lines too; far past it, the last line
    r = W.M.tool_read("bbbb00000002", line=total + 5)
    assert r["markdown"].endswith(f"line {n - 1}") and r["lines"][1] == total
    assert W.M.tool_read("bbbb00000002", line=total + 500)["lines"][1] == total


def kinds_search(monkeypatch, kinds: list[str]):
    """An index of len(kinds) passages, ranked in order; `kinds` says what part each is in."""
    calls = []

    def tool_search(query, mode="hybrid", k=10, ref=None, exclude_ids=None, **kw):
        left = [i for i in range(len(kinds)) if i not in set(exclude_ids or [])]
        calls.append(len(left[:k]))
        return {"mode": mode, "elapsed_s": 0.0,
                "hits": [{"path": "x.md", "line": i, "chunk_id": i} for i in left[:k]]}

    class Book:
        path, meta = "x.md", {}
    monkeypatch.setattr(W.M, "tool_search", tool_search)
    monkeypatch.setattr(W.M, "_by_rel", lambda: {"x.md": Book})
    monkeypatch.setattr(W.M, "load", lambda p: ([], []))
    monkeypatch.setattr(W, "block_kind", lambda lines, line: kinds[line])
    monkeypatch.setattr(W, "has_pdf", lambda b: False)
    monkeypatch.setattr(W, "hit_refs", lambda *a: [])
    return calls


def load_all(app, k: int) -> list[int]:
    """Every passage the page shows when the user presses "load more" to the end (search.js:
    it stops at `end`, or when a page brings nothing new)."""
    shown = []
    for _ in range(50):
        r = app.search({"q": "x", "k": str(k), "after": ",".join(map(str, shown))})
        new = [h["chunk_id"] for h in r["hits"]]
        shown += new
        if r["end"] or not new:
            return shown
    raise AssertionError("no end")


def test_load_more_reaches_every_passage_the_filter_lets_through(fakes, monkeypatch):
    """`end` was read off the fetched hits before the cut to k: 8 fetched, 5 shown, "the end".
    And a batch wholly in bibliographies gave an empty page, after which nothing came."""
    app = W.App(preload=False)
    kinds_search(monkeypatch, ["body"] * 8)
    assert load_all(app, 5) == list(range(8))
    calls = kinds_search(monkeypatch, ["back"] * 25 + ["body"] * 12)
    assert load_all(app, 5) == list(range(25, 37))
    assert len(calls) < 20


# ---------------------------------------------------------------- citation graph (P7.1)

def test_citations_api(lib, monkeypatch):
    """GET /api/citations: who cites a scholar, what a book cites; 'not_available' without the
    graph. The graph is built from two invented book JSON files (tools/test_citations.py)."""
    from types import SimpleNamespace
    import citations as CI
    import test_citations as TC
    app = W.App(preload=False)
    monkeypatch.setenv("BIBLICA_CITATIONS", str(lib / "none.sqlite"))
    assert "not_available" in app.citations({"author": "Quillard"})
    books, cat = TC.make_corpus(lib)
    CI.cmd_extract(SimpleNamespace(books=str(books), limit=None, jobs=1, out=str(lib / "layers")))
    CI.cmd_build(SimpleNamespace(layers=str(lib / "layers"), out=str(lib / "cit.sqlite"), catalog=str(cat),
                                 index=str(lib / "x.sqlite"), refs=str(lib / "y.sqlite")))
    monkeypatch.setenv("BIBLICA_CITATIONS", str(lib / "cit.sqlite"))
    srv, base = serve(app)
    try:
        code, _, body = get(base + "/api/citations?author=E.%20Quillard")
        assert code == 200 and body["n_books"] == 2, body
        assert body["citing_books"][0]["in_library"] is False      # not in the markdown library
        code, _, body = get(base + "/api/citations?book=aaaaaaaaaaaa&direction=cites")
        assert code == 200 and any("Hidden Garden" in w["label"] for w in body["works"])
        code, _, body = get(base + "/api/citations")
        assert code == 400 and "error" in body
    finally:
        srv.shutdown()


def test_no_library_no_index_no_citations_is_fast_and_soft(monkeypatch, tmp_path):
    """P7.1 fail-soft (public CI runs the server with no library, no index, no citation graph):
    status answers at once, the citations route says not_available, nothing is built or scanned."""
    empty = tmp_path / "library"
    empty.mkdir()
    monkeypatch.setenv("BIBLICA_LIBRARY", str(empty))
    monkeypatch.setenv("BIBLICA_INDEX", str(tmp_path / "no-index.sqlite"))
    monkeypatch.setenv("BIBLICA_CATALOG", str(tmp_path / "no-catalog.sqlite"))
    monkeypatch.delenv("BIBLICA_CITATIONS", raising=False)
    W.M.reset()
    try:
        app = W.App(preload=False)
        srv, base = serve(app)
        try:
            t0 = time.time()
            code, _, body = get(base + "/api/status")
            assert code == 200 and body["index"] is False
            code, _, body = get(base + "/api/citations?author=Quillard")
            assert code == 200 and "not_available" in body
            code, _, body = get(base + "/api/citations?book=aaaaaaaaaaaa&direction=cites")
            assert code == 200 and "not_available" in body
            assert time.time() - t0 < 5
        finally:
            srv.shutdown()
        assert not (tmp_path / "citations.sqlite").exists()       # nothing was built
    finally:
        W.M.reset()


# ---------------------------------------------------------------- client gone (P8.5l)

class _GoneWriter:
    """A wfile whose every write fails as a closed connection does on Windows (WinError 10053)."""
    def __init__(self, exc=ConnectionAbortedError):
        self.exc, self.writes = exc, 0

    def write(self, b):
        self.writes += 1
        raise self.exc(10053, "An established connection was aborted by the software in your host machine")

    def flush(self):
        pass


@pytest.mark.parametrize("exc", [ConnectionAbortedError, ConnectionResetError, BrokenPipeError])
def test_write_to_a_gone_client_is_one_quiet_line(fakes, capsys, exc):
    """The field log (P8.5l, v0.1.9): install.ps1's /api/status poll with a timeout left
    ConnectionAbortedError tracebacks, then a second one from the 500 fallback. Now a gone
    client is one short line, and no second answer is attempted."""
    app = W.App(preload=False)
    H = W.make_handler(app, None)
    h = object.__new__(H)
    h.client_address, h.command, h.path = ("127.0.0.1", 50000), "GET", "/api/status?token=s3cret"
    h.request_version, h.requestline, h.headers = "HTTP/1.1", "GET /api/status HTTP/1.1", {}
    h.wfile = _GoneWriter(exc)
    h.jsend(200, {"ok": True})          # the answer: the client is gone
    h.jsend(500, {"error": "x"})        # what the route's except branch used to try next
    err = capsys.readouterr().err
    assert err.count("client gone") == 1 and exc.__name__ in err
    assert "Traceback" not in err and "s3cret" not in err
    assert h.wfile.writes == 1 and h.close_connection is True


def test_client_that_hangs_up_leaves_no_traceback(fakes, monkeypatch, capsys):
    """Over a real socket: the client sends a request and resets the connection before the
    (slow) answer; the server logs one line and never reaches handle_error."""
    import socket
    import struct
    _, gate = fakes
    gate.set()
    app = W.App(preload=False)
    real = app.status
    answered = threading.Event()

    def slow_status(qs):
        time.sleep(0.4)
        try:
            return {**real(qs), "pad": "x" * 200_000}     # bigger than the socket buffers
        finally:
            answered.set()
    monkeypatch.setattr(app, "status", slow_status)
    srv, base = serve(app)
    errors = []
    srv.handle_error = lambda request, addr: errors.append(addr)
    try:
        s = socket.create_connection(srv.server_address)
        s.sendall(b"GET /api/status HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        s.close()                                           # RST, as a timed-out poll does
        answered.wait(3)            # on Windows the reset can discard the request: no answer at all
        time.sleep(0.5)
        assert get(base + "/api/status")[0] == 200          # the server still answers
    finally:
        srv.shutdown()
    err = capsys.readouterr().err
    assert errors == [] and "Traceback" not in err
    assert "error on /api/status" not in err
    # on the Mac the request is read and the answer write fails; on Windows the reset can
    # arrive first and discard the request ("before its request was read")
    assert err.count("client gone") == 1, err


def test_status_labels_the_library_counts(lib):
    """P8.5l: "books" (the sidebar count) is commentaries; books_pdf and bible_text_files say
    what "files" is made of, so the Setup summary matches the server log."""
    s = W.App(preload=False).status({})
    assert (s["books"], s["books_pdf"], s["bible_text_files"], s["files"]) == (2, 1, 0, 2)
    assert W.library_counts() == {"files": 2, "books": 2, "books_pdf": 1, "bible_text_files": 0}


def test_data_release_name(monkeypatch, tmp_path):
    """Owner 2026-12-07: the status popover names the data release by date (YYYY.MM.DD.N). A
    manifest version is used as is; on the build station the newest publish report written after
    the live index names it; an index newer than every report has no release name."""
    import os
    assert W.data_release("2026.12.07.2") == "2026.12.07.2"
    work = tmp_path / "work"
    work.mkdir()
    idx = tmp_path / "index.sqlite"
    idx.write_text("x")
    monkeypatch.setenv("BIBLICA_PUBLISH_WORK", str(work))
    monkeypatch.setattr(W.M, "index_db", lambda: idx)
    assert W.data_release("index-20261207T103541Z-708567") is None
    for name in ("publish-2026.12.07.2.json", "publish-2026.12.07.10.json",
                 "publish-2026.12.07.11-dry.json", "publish-2026.12.06.4.json"):
        (work / name).write_text("{}")
    os.utime(idx, (1, 1))
    assert W.data_release("index-20261207T103541Z-708567") == "2026.12.07.10"
    os.utime(idx, None)
    os.utime(work / "publish-2026.12.07.10.json", (2, 2))
    assert W.data_release("index-20261207T103541Z-708567") is None

def test_pipeline_route(fakes, monkeypatch):
    """P4.40: /api/pipeline proxies the progress feed (upstream faked) and never shows the topic."""
    topic = "biblica-test-0123abcd"
    monkeypatch.setenv("BIBLICA_PIPELINE_TOPIC", topic)
    W.PIPE.reset()
    msg = json.dumps({"v": 1, "event": "beat", "worker": "kaggle", "batch": "b003", "pages_done": 5, "at": 100})
    monkeypatch.setattr(W.PIPE, "fetch", lambda t: json.dumps({"event": "message", "time": 100, "topic": t, "message": msg}).encode())
    srv, base = serve(W.App(preload=False))
    try:
        code, hdr, body = get(base + "/api/pipeline")
        assert code == 200 and body["ok"] and body["events"][0]["pages_done"] == 5
        assert topic not in json.dumps(body) and hdr.get("Cache-Control") == "no-store"
        monkeypatch.delenv("BIBLICA_PIPELINE_TOPIC")
        monkeypatch.setattr(W.PIPE, "REL", Path("no-such-dir") / "pipeline_feed.json")
        assert get(base + "/api/pipeline")[2]["reason"] == "no feed"
    finally:
        srv.shutdown()
        W.PIPE.reset()


def test_book_json_fetched_on_demand(monkeypatch, tmp_path):
    """P8.33: no build/books in the data folder; the manifest's record is fetched once (a fake
    fetcher), then served from the cache; an unreachable source leaves the Reader without blocks."""
    import hashlib
    import zstandard
    from types import SimpleNamespace
    raw = json.dumps({"pages": [{"pdf_page": 3, "blocks": [{"bbox": [0, 0, 1, 1]}]}]}).encode()
    z = zstandard.ZstdCompressor().compress(raw)
    sha = hashlib.sha256(raw).hexdigest()
    data = tmp_path / "Biblica" / "data" / "versions" / "2026.12.14.1"
    data.mkdir(parents=True)
    rel = "build/books/abcdefabcdef.json"
    (data / "manifest.json").write_text(json.dumps({"books": [{
        "path": rel, "size": len(raw), "sha256": sha, "obj": f"books/{sha[:2]}/{sha}.json.zst",
        "obj_size": len(z), "obj_sha256": hashlib.sha256(z).hexdigest(), "codec": "zstd"}]}))
    (tmp_path / "Biblica" / "install.json").write_text(json.dumps({"data_source": "https://example.invalid/data"}))
    monkeypatch.setenv("BIBLICA_DATA", str(data))
    for k in ("BIBLICA_INSTALL_ROOT", "BIBLICA_BOOKS_SOURCE", "BIBLICA_BOOKS_CACHE"):
        monkeypatch.delenv(k, raising=False)
    W.M.reset()
    calls = []
    up = {"ok": False}

    def fetcher(src):
        def get(obj):
            calls.append((src, obj))
            if not up["ok"]:
                raise TimeoutError("offline")
            return z
        return get
    monkeypatch.setattr(W, "BOOKS", W.LB.LazyBooks(fetcher_factory=fetcher, retry_s=0.0))
    W._json_cache.clear()
    book = SimpleNamespace(meta={"source_json": rel})
    assert W.book_json(book) is None                             # offline: no overlay, no error
    up["ok"] = True
    bj = W.book_json(book)
    assert bj["pages"][3]["blocks"][0]["bbox"] == [0, 0, 1, 1]
    assert calls[-1] == ("https://example.invalid/data", f"books/{sha[:2]}/{sha}.json.zst")
    assert (tmp_path / "Biblica" / "data" / "books" / f"{sha}.json.zst").is_file()
    W._json_cache.clear()
    n = len(calls)
    assert W.book_json(book)["pages"][3] and len(calls) == n      # from the disk cache
    W._json_cache.clear()
    W.M.reset()


def test_open_link_goes_to_the_reader(fakes):
    class Stay(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a):
            return None

    srv, base = serve(W.App(preload=False))
    try:
        for query, to in [("book=a1&pdf=7", "/#/read?book=a1&pdf=7"),
                          ("book=a1&pdf=x&next=https://example.org", "/#/read?book=a1"),
                          ("book=%2F%2Fexample.org", "/#/read?book=%2F%2Fexample.org"),
                          ("book=a1&pdf=177&as=pdf", "/api/pdf?book=a1#page=177"),
                          ("book=a1%23x&pdf=2%0d&as=pdf", "/api/pdf?book=a1%23x"),
                          ("book=a1&pdf=%D9%A1&as=pdf", "/api/pdf?book=a1"),
                          ("book=a1&pdf=7&chunk=%C2%B2&as=pdf", "/api/pdf?book=a1#page=7"),
                          ("book=a1&pdf=7&chunk=%C2%B2", "/#/read?book=a1&pdf=7")]:
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.build_opener(Stay).open(f"{base}/open?{query}", timeout=10)
            assert e.value.code == 303 and e.value.headers["Location"] == to
    finally:
        srv.shutdown()


# ---------------------------------------------------------------- MCP: highlight and compare

def test_passage_link_highlights(cmp_index):
    assert W.passage_words("aaaa00000001", 1).split()[:2] == W.words("Il seme cresce da sé")[:2]
    assert W.passage_words("bbbb00000002", 1) == ""             # the chunk of another book
    assert W.passage_words("aaaa00000001", 999) == "" and W.passage_words("", 1) == ""
    want = set(W.words("uno due tre quattro cinque sei sette"))
    assert W.inside(W.words("uno due tre quattro cinque sei"), want)
    assert not W.inside(W.words("uno due tre"), want)           # too short to tell
    assert not W.inside(W.words("uno due tre nove dieci undici"), want)


def test_mcp_compare(cmp_index):
    out = W.MX.run("compare", {"ref": "Mk 4,26-29", "books": ["aaaa00000001"]}, W.M, W.App(preload=False),
                   None, None, None, W.is_bible_text)
    assert out["books"][0]["passages"][0]["cite"] and "source" not in out["books"][0]
    linked = W.MCP.add_links(out, "https://lib.example.org", W.M.books())
    assert linked["books"][0]["passages"][0]["page_link"].endswith("book=aaaa00000001&chunk=1&pdf=12")


def test_mcp_page_view(cmp_index, monkeypatch):
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.effect_noise((900, 1300), 90).convert("RGB").save(buf, "PNG")
    app = W.App(preload=False)
    monkeypatch.setattr(app, "page_png", lambda q: (buf.getvalue(), {}))
    monkeypatch.setattr(app, "read", lambda q: {
        "pages": [{"printed_page": "10"}], "geometry": {"width": 100, "height": 200}, "prev": 11, "next": 13,
        "blocks": [{"id": "x", "bbox": [10, 20, 90, 40]}, {"id": "y", "bbox": [0, 0, 1, 1]}],
        "hl_blocks": ["x"] if q.get("hl") else []})

    def run(name, **a):
        return W.MA.run(name, a, W.M, app, W.passage_words, "https://lib.example.org")

    shown = run("show_page", book="aaaa00000001", pdf_page=12, chunk_id=1)
    assert shown["marked"] and shown["printed_page"] == "10" and shown["image"] is True
    assert shown["page_link"] == "https://lib.example.org/open?book=aaaa00000001&pdf=12&chunk=1"
    got = run("page_image", book="aaaa00000001", pdf_page=12, chunk_id=1)
    assert got["boxes"] == [[0.1, 0.1, 0.9, 0.2]] and got["prev"] == 11
    assert got["image"].startswith("data:image/jpeg;base64,") and len(got["image"]) < 620_000
    assert run("page_image", book="library/x.md", pdf_page=1)["error"]          # ids only
    assert run("show_page", book="bbbb00000002", pdf_page=1)["error"]           # not a PDF

    def gone(q):
        raise FileNotFoundError("no source PDF")

    monkeypatch.setattr(app, "page_png", gone)
    missing = run("show_page", book="aaaa00000001", pdf_page=12, chunk_id=1)
    assert missing["image"] is False and not missing["marked"] and "not available" in missing["note"]
    assert missing["page_link"] and "error" not in missing
