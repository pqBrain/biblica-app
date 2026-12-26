# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "numpy>=1.26", "sqlite-vec>=0.1.6"]
# ///
"""Tests for P8.5a: /api/version, /api/update/check and /api/_reload (reopen the index and its
side files without a restart), with a small library and fake embeddings (no model, no book
text, no build/).

Run: uv run --with pytest --with numpy --with sqlite-vec pytest tools/webapp/test_reload.py
"""
from __future__ import annotations

import json
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import server as W  # noqa: E402

pytest.importorskip("sqlite_vec")
pytest.importorskip("numpy")
import semsearch as S  # noqa: E402
from test_biblica_mcp import BOOK_A, BOOK_B, FakeEmb, front, filler  # noqa: E402

M = W.M

BOOK_C = front(book_id="dddddddddddd", author=["Neri, Paolo"], title="Il seminatore", year="2021",
               lang="it", gospel=["Mark"], edition_id="e_dddddddddddd",
               source="Commentari - Marco/Neri, P., Il seminatore (2021).pdf") + f"""
<!-- p. 3 | pdf 5 -->
La parabola del seminatore (Mc 4,3-9) e il terreno buono: zizzania e senape.

{filler("seme")}
"""


def write_lib(root: Path, books: dict[str, str]) -> Path:
    lib = root / "library"
    for rel, text in books.items():
        p = lib / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    (lib / "INDEX.md").write_text("# index\n", encoding="utf-8")
    return lib


def build_index(lib: Path, db: Path) -> Path:
    con = S.connect(db)
    S.check_model(con, FakeEmb())
    S.index_files(con, sorted(p for p in lib.rglob("*.md") if p.name != "INDEX.md"), FakeEmb(),
                  log=lambda m: None)
    con.close()
    S.build_fts(db, log=lambda *_: None)
    return db


A = "Commentari - Marco/Rossi, M., Il Vangelo di Marco (1999).pdf.md"
B = "01.Matteo-Commentari/Smith, J., Matthew (2010).pdf.md"
C = "Commentari - Marco/Neri, P., Il seminatore (2021).pdf.md"


@pytest.fixture
def data(tmp_path, monkeypatch):
    """Two data folders: v1 (books A, B) and v2 (A, B and the new book C), each with an index
    and an FTS5 table. The server starts on v1 through BIBLICA_DATA."""
    v1, v2 = tmp_path / "data-v1", tmp_path / "data-v2"
    lib1 = write_lib(v1, {A: BOOK_A, B: BOOK_B})
    lib2 = write_lib(v2, {A: BOOK_A, B: BOOK_B, C: BOOK_C})
    for d, lib in ((v1, lib1), (v2, lib2)):
        (d / "build" / "index").mkdir(parents=True)
        monkeypatch.setenv("BIBLICA_DATA", str(d))       # index paths stored relative to the data root
        build_index(lib, d / "build" / "index" / "semsearch.sqlite")
    for k in ("BIBLICA_LIBRARY", "BIBLICA_INDEX", "BIBLICA_CATALOG", "BIBLICA_VERSES", "BIBLICA_REF_INDEX_FILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BIBLICA_DATA", str(v1))
    monkeypatch.setenv("BIBLICA_UPDATE_DIR", str(tmp_path / "update"))
    monkeypatch.setenv("BIBLICA_REPORTS", str(tmp_path / "reports.jsonl"))
    monkeypatch.setattr(M, "EMBEDDER_FACTORY", FakeEmb)
    monkeypatch.setattr(M, "_emb", None)
    import lemmas as LM
    LM._OPEN.clear()
    M.reset()
    yield v1, v2
    M.reset()
    LM._OPEN.clear()


def serve(app, public_hosts=()):
    srv = W.Server(("127.0.0.1", 0), W.make_handler(app, None, public_hosts))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(url, body=None, headers=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if data is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method or ("POST" if data is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if raw.startswith(b"{") else raw)


@pytest.fixture
def srv(data):
    app = W.App(preload=False)
    s, base = serve(app, ("biblica.example.org",))
    yield app, base, data
    s.shutdown()
    s.server_close()


def ids(body) -> set[str]:
    return {h.get("book_id") for h in body.get("hits") or []}


# ---------------------------------------------------------------- /api/version

def test_version(srv):
    app, base, (v1, _) = srv
    code, v = call(base + "/api/version")
    assert code == 200
    assert v["app_version"] and v["generation"] == M.state().gen and v["reloaded_at"] is None
    assert v["data_version"].startswith("index-") and v["data_version"].endswith("-" + str(
        M._index_counts(v1 / "build" / "index" / "semsearch.sqlite")[0]))
    assert v["started_at"].endswith("Z")
    code, st = call(base + "/api/status")
    assert st["app_version"] == v["app_version"] and st["generation"] == v["generation"]


def test_data_version_from_manifest(srv):
    _, base, (v1, _) = srv
    (v1 / "manifest.json").write_text(json.dumps({"data_version": "2026.11.28-3"}), encoding="utf-8")
    assert call(base + "/api/version")[1]["data_version"] == "2026.11.28-3"


def test_version_file_wins(monkeypatch, tmp_path):
    monkeypatch.setattr(W, "ROOT", tmp_path)
    (tmp_path / "VERSION").write_text("v0.3.1\n", encoding="utf-8")
    assert W.app_version() == "v0.3.1"


def test_build_station_shows_release_tag_not_git_hash(monkeypatch, tmp_path):
    """owner, 2026-12-07: a build without VERSION shows the newest release tag of the app repo."""
    import subprocess
    app = tmp_path / "app"
    app.mkdir()
    g = ["git", "-C", str(app), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(g + ["init", "-q"], check=True)
    subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run(g + ["tag", "v0.1.25"], check=True)
    subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "y"], check=True)
    monkeypatch.setattr(W, "ROOT", tmp_path)
    monkeypatch.setenv("BIBLICA_APP_REPO", str(app))
    assert W.app_version() == "0.1.25"
    monkeypatch.setenv("BIBLICA_APP_REPO", str(tmp_path / "none"))
    assert W.app_version() == "dev"


# ---------------------------------------------------------------- /api/update/check

def test_update_check_records_and_rate_limits(srv, tmp_path):
    _, base, _ = srv
    code, r = call(base + "/api/update/check", {})
    assert code == 200 and r["recorded"] is True
    assert r["updater"]["state"] == "none"
    rec = json.loads((tmp_path / "update" / "check-requested").read_text(encoding="utf-8"))
    assert rec["app_version"] == r["app_version"] and rec["at"] == r["check_requested_at"]
    code, r2 = call(base + "/api/update/check", {})
    assert code == 200 and r2["recorded"] is False                  # within a minute: not again
    (tmp_path / "update" / "status.json").write_text(json.dumps({"state": "idle", "latest": "v0.3.2"}),
                                                    encoding="utf-8")
    assert call(base + "/api/update/check", {})[1]["updater"] == {"state": "idle", "latest": "v0.3.2"}


def test_update_check_same_origin_only(srv):
    _, base, _ = srv
    code, _ = call(base + "/api/update/check", {}, {"Origin": "https://evil.example.com"})
    assert code == 403
    code, _ = call(base + "/api/update/check", {}, {"Content-Type": "text/plain"})
    assert code == 415
    # through the tunnel: same-origin works, no Origin is refused
    pub = {"Host": "biblica.example.org", "CF-Connecting-IP": "203.0.113.9"}
    assert call(base + "/api/update/check", {}, pub)[0] == 403
    assert call(base + "/api/update/check", {}, {**pub, "Origin": "https://biblica.example.org"})[0] == 200


# ---------------------------------------------------------------- /api/_reload

def test_reload_localhost_only(srv):
    _, base, _ = srv
    pub = {"Host": "biblica.example.org", "CF-Connecting-IP": "203.0.113.9", "Origin": "https://biblica.example.org"}
    assert call(base + "/api/_reload", {}, pub)[0] == 403
    assert call(base + "/api/_reload", {}, {"CF-Connecting-IP": "203.0.113.9"})[0] == 403   # tunnel, local Host
    assert call(base + "/api/_reload", {}, {"Origin": "https://evil.example.com"})[0] == 403
    assert call(base + "/api/_reload", {"bogus": 1})[0] == 400
    assert call(base + "/api/_reload", method="GET")[0] == 404


def test_reload_same_files_and_new_copy(srv):
    _, base, (v1, v2) = srv
    code, r = call(base + "/api/search?q=seminatore+zizzania&mode=rg")
    assert code == 200 and "dddddddddddd" not in ids(r)
    g0 = M.state().gen
    code, r = call(base + "/api/_reload", {})
    assert code == 200 and r["ok"] and r["generation"] == g0 + 1 and r["books"] == 2
    code, r = call(base + "/api/_reload", {"data": str(v2)})
    assert code == 200 and r["generation"] == g0 + 2 and r["books"] == 3, r
    assert r["paths"]["index"] == str(v2 / "build" / "index" / "semsearch.sqlite")
    for mode in ("rg", "hybrid", "semantic"):
        code, s = call(base + f"/api/search?q=seminatore+zizzania&mode={mode}")
        assert code == 200 and "dddddddddddd" in ids(s), (mode, s)
    assert call(base + "/api/book?book=dddddddddddd")[0] == 200
    v = call(base + "/api/version")[1]
    assert v["generation"] == g0 + 2 and v["reloaded_at"]
    code, r = call(base + "/api/_reload", {"reset": True})       # back to BIBLICA_DATA (v1)
    assert code == 200 and r["books"] == 2 and r["generation"] == g0 + 3


def test_reload_index_path_only(srv, tmp_path):
    """add_books (P5.7) points the server at a staged index copy; the library stays."""
    _, base, (v1, v2) = srv
    stage = tmp_path / "stage"
    stage.mkdir()
    for f in (v1 / "build" / "index").iterdir():
        shutil.copy2(f, stage / f.name)
    code, r = call(base + "/api/_reload", {"index": str(stage / "semsearch.sqlite")})
    assert code == 200 and r["paths"]["index"] == str(stage / "semsearch.sqlite")
    assert r["paths"]["refs"] == str(stage / "semsearch.refs.sqlite")
    assert call(base + "/api/search?q=pescatori&mode=hybrid")[0] == 200


def test_reload_refuses_broken_copy_and_keeps_serving(srv, tmp_path):
    _, base, (v1, v2) = srv
    g0 = M.state().gen
    code, r = call(base + "/api/_reload", {"index": str(tmp_path / "missing.sqlite")})
    assert code == 409 and not r["ok"] and r["kept_generation"] == g0 and "no index" in r["error"]
    bad = tmp_path / "bad.sqlite"
    bad.write_bytes(b"not a database" * 100)
    code, r = call(base + "/api/_reload", {"index": str(bad)})
    assert code == 409 and "unreadable" in r["error"]
    # a half-finished swap: the FTS5 table of the other copy next to this index
    mixed = tmp_path / "mixed"
    mixed.mkdir()
    shutil.copy2(v1 / "build" / "index" / "semsearch.sqlite", mixed / "semsearch.sqlite")
    shutil.copy2(v1 / "build" / "index" / "semsearch.vecq.sqlite", mixed / "semsearch.vecq.sqlite")   # P8.31
    shutil.copy2(v2 / "build" / "index" / "semsearch.fts5.sqlite", mixed / "semsearch.fts5.sqlite")
    code, r = call(base + "/api/_reload", {"index": str(mixed / "semsearch.sqlite")})
    assert code == 409 and "stale" in r["error"], r
    # P8.31: an index without the float32 table needs its .vecq file, current
    novec = tmp_path / "novec"
    novec.mkdir()
    for suf in (".sqlite", ".fts5.sqlite"):
        shutil.copy2(v1 / "build" / "index" / f"semsearch{suf}", novec / f"semsearch{suf}")
    code, r = call(base + "/api/_reload", {"index": str(novec / "semsearch.sqlite")})
    assert code == 409 and "no vectors" in r["error"], r
    shutil.copy2(v2 / "build" / "index" / "semsearch.vecq.sqlite", novec / "semsearch.vecq.sqlite")
    code, r = call(base + "/api/_reload", {"index": str(novec / "semsearch.sqlite")})
    assert code == 409 and "semsearch.vecq.sqlite is stale" in r["error"], r
    assert call(base + "/api/version")[1]["generation"] == g0
    code, s = call(base + "/api/search?q=pescatori&mode=hybrid")
    assert code == 200 and "aaaaaaaaaaaa" in ids(s)


def test_concurrent_search_during_reload(srv):
    """Searches, reads and status calls run while the data is swapped back and forth: no
    request fails, each one sees one consistent copy, and old states are closed."""
    app, base, (v1, v2) = srv
    stop = threading.Event()
    errors: list = []
    seen: dict[str, int] = {"v1": 0, "v2": 0, "n": 0}
    lock = threading.Lock()

    def worker(i):
        qs = ["/api/search?q=seminatore+zizzania&mode=hybrid", "/api/search?q=pescatori&mode=rg",
              "/api/search?q=Mc+1,16&mode=auto", "/api/status", "/api/version",
              "/api/read?book=aaaaaaaaaaaa&printed=11"]
        k = i
        while not stop.is_set():
            q = qs[k % len(qs)]
            k += 1
            try:
                code, body = call(base + q)
            except Exception as e:  # noqa: BLE001
                errors.append((q, repr(e)))
                continue
            if code != 200:
                errors.append((q, code, body))
                continue
            if q.startswith("/api/search?q=seminatore"):
                with lock:
                    seen["v2" if "dddddddddddd" in ids(body) else "v1"] += 1
            with lock:
                seen["n"] += 1

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(6)]
    for t in threads:
        t.start()
    gens = []
    g0 = M.state().gen
    try:
        for i in range(8):
            code, r = call(base + "/api/_reload", {"data": str(v2 if i % 2 == 0 else v1)})
            assert code == 200, r
            gens.append(r["generation"])
            time.sleep(0.15)
    finally:
        stop.set()
        for t in threads:
            t.join(30)
    assert not errors, errors[:5]
    assert gens == list(range(g0 + 1, g0 + 9))
    assert seen["n"] > 40 and seen["v1"] and seen["v2"], seen
    # a client has its answer before the handler leaves its pin (the answer is written inside
    # it), so the last server threads may still hold one: wait for them; a leaked pin never drops
    deadline = time.monotonic() + 10
    while M.state().pins and time.monotonic() < deadline:
        time.sleep(0.01)
    assert M.state().pins == 0


def test_old_state_closed_after_last_request(data):
    v1, v2 = data
    old = M.state()
    with M.pinned() as pinned_state:
        assert pinned_state is old
        M._refs_con()
        assert len(M.books()) == 2
        st = M.next_state(data=str(v2))
        M.check_state(st)
        M.swap_state(st)
        assert M.index_db() == v1 / "build" / "index" / "semsearch.sqlite"   # pinned: still the old files
        assert old.retired and old.books is not None                       # not closed while in use
    assert old.books is None                                                # closed on the last unpin
    assert M.index_db() == v2 / "build" / "index" / "semsearch.sqlite"


def test_reload_picks_up_a_new_library_file(srv):
    """Same paths, new content (the macOS swap renames files in place): `{}` re-reads them."""
    _, base, (v1, v2) = srv
    (v1 / "library" / C).write_text(BOOK_C, encoding="utf-8")
    build_index(v1 / "library", v1 / "build" / "index" / "semsearch.next.sqlite")
    for suf in (".sqlite", ".fts5.sqlite", ".vecq.sqlite"):        # P8.31: the vectors are the .vecq file
        W.OSC.replace(v1 / "build" / "index" / f"semsearch.next{suf}", v1 / "build" / "index" / f"semsearch{suf}")
    code, r = call(base + "/api/_reload", {})
    assert code == 200 and r["books"] == 3
    assert "dddddddddddd" in ids(call(base + "/api/search?q=seminatore+zizzania&mode=hybrid")[1])
