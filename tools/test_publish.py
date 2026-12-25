# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "cryptography>=42", "zstandard>=0.22"]
# ///
"""Tests for tools/publish.py (P8.5c) on a small synthetic data root.
Run: uv run --with pytest --with cryptography --with zstandard pytest tools/test_publish.py"""

import hashlib
import http.server
import json
import os
import sqlite3
import sys
import threading
from functools import partial
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish as P  # noqa: E402

KiB = 1024


@pytest.fixture()
def key(tmp_path, monkeypatch):
    kp = tmp_path / "keys" / "ed25519.pem"
    monkeypatch.setattr(P, "KEY_PATH", kp)
    monkeypatch.setenv("BIBLICA_PUBLISH_WORK", str(tmp_path / "work"))
    return P.load_or_create_key(kp)


def make_root(root: Path, n_rows: int = 2000) -> Path:
    (root / "build" / "index").mkdir(parents=True)
    c = sqlite3.connect(root / "build" / "index" / "semsearch.sqlite")
    c.execute("create table t(id integer primary key, x text)")
    c.executemany("insert into t values (?, ?)", [(i, f"row {i} " + "abc" * 20) for i in range(n_rows)])
    c.commit(), c.close()
    lib = root / "library" / "Commentari - Marco"
    lib.mkdir(parents=True)
    for i in range(12):
        (lib / f"Autore{i}, A., Titolo {i} (19{i:02d}).pdf.md").write_text(f"---\ntitle: T{i}\n---\n" + "λόγος " * 300 * (i + 1), encoding="utf-8")
    (root / "library" / "INDEX.md").write_text("index\n", encoding="utf-8")
    (root / "library" / ".DS_Store").write_bytes(b"junk")
    (root / "build" / "books").mkdir(parents=True)
    for i in range(5):
        (root / "build" / "books" / f"{i:012x}.json").write_text(json.dumps({"pages": [{"pdf_page": 1, "t": "x" * 5000 * i}]}))
    (root / "models" / "m").mkdir(parents=True)
    (root / "models" / "m" / "w.bin").write_bytes(os.urandom(300 * KiB))     # incompressible: stored raw
    return root


def items_for(root: Path) -> list:
    return [P.Item("build/index/semsearch.sqlite", root / "build/index/semsearch.sqlite", "file", 16 * KiB),
            P.Item("library", root / "library", "tree", buckets=4),
            P.Item("build/books", root / "build/books", "tree", buckets=4),
            P.Item("models/m/w.bin", root / "models/m/w.bin", "file", 64 * KiB)]


def publish(root, dest, key, **kw):
    snap = root.parent / f"snap-{os.urandom(3).hex()}"
    its = P.snapshot(items_for(root), snap)
    return P.build_and_upload(its, dest, key, threads=2, **kw)


def tree_digest(d: Path) -> dict:
    return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(d.rglob("*")) if p.is_file() and p.name != "manifest.json"}


def test_sign_verify_and_tamper(key):
    obj = P.sign_obj({"a": 1, "notes_vi": "Sách mới"}, key)
    P.verify_obj(obj, key.public_key())
    bad = dict(obj, a=2)
    with pytest.raises(P.BadSignature):
        P.verify_obj(bad, key.public_key())
    other = P._crypto()[1].generate()
    with pytest.raises(P.BadSignature):
        P.verify_obj(obj, other.public_key())
    with pytest.raises(P.BadSignature):
        P.verify_obj({"a": 1}, key.public_key())


def test_key_reused_and_private(tmp_path, monkeypatch):
    kp = tmp_path / "k" / "ed25519.pem"
    k1 = P.load_or_create_key(kp)
    if os.name != "nt":                          # Windows ignores mode bits (the installer sets the ACL)
        assert kp.stat().st_mode & 0o777 == 0o600
    k2 = P.load_or_create_key(kp)
    assert P.public_pem(k1) == P.public_pem(k2)
    if os.name != "nt":                          # a key readable by others is refused (POSIX modes)
        os.chmod(kp, 0o644)
        with pytest.raises(SystemExit):
            P.load_or_create_key(kp)


def test_tar_is_deterministic(tmp_path):
    r = make_root(tmp_path / "d")
    mem = [x for x, _ in P.tree_files(r / "library")]
    assert ".DS_Store" not in mem and "INDEX.md" in mem
    a = P.tar_bytes(r / "library", mem)
    os.utime(r / "library" / "INDEX.md", (1, 1))
    assert P.tar_bytes(r / "library", mem) == a


def test_publish_sync_roundtrip_and_delta(tmp_path, key):
    root, dest, tgt = make_root(tmp_path / "data"), tmp_path / "od", tmp_path / "client"
    r1 = publish(root, dest, key, version="2026.11.28.1", notes_vi="Bản thử")
    m1 = json.loads((dest / "manifest.json").read_text())
    assert m1["notes_vi"].startswith("Bản thử") and "Bản đầu tiên" in m1["notes_vi"]
    assert {s["codec"] for s in m1["shards"] if s["target"] == "models/m/w.bin"} == {"none"}
    assert {s["codec"] for s in m1["shards"] if s["target"] == "library"} == {"zstd"}
    assert r1["new_shards"] == r1["distinct_shards"]
    s1 = P.sync(str(dest), tgt, key.public_key())
    v1 = tgt / "versions" / "2026.11.28.1"
    assert s1["fetched_shards"] == r1["distinct_shards"]
    want = {f"{k}": v for k, v in tree_digest(root).items() if not k.endswith(".DS_Store")}
    assert tree_digest(v1) == want
    assert json.loads((tgt / "current.json").read_text())["data_version"] == "2026.11.28.1"
    assert (tgt / "versions" / "2026.11.28.1" / "manifest.json").read_bytes() == (dest / "manifest.json").read_bytes()
    # same manifest again: nothing to do
    assert P.sync(str(dest), tgt, key.public_key())["up_to_date"]
    # a one-book change: one new library file, one book JSON, a few index rows
    (root / "library" / "Commentari - Marco" / "Nuovo, N., Libro (2026).pdf.md").write_text("nuovo " * 400, encoding="utf-8")
    (root / "build" / "books" / "ffffffffffff.json").write_text("{}")
    c = sqlite3.connect(root / "build/index/semsearch.sqlite")
    c.executemany("insert into t values (?, ?)", [(100000 + i, "new") for i in range(50)])
    c.commit(), c.close()
    r2 = publish(root, dest, key, version="2026.11.28.2")
    assert 0 < r2["new_shards"] < r1["distinct_shards"] / 2
    assert "models/m/w.bin" not in r2["changed"]
    m2 = json.loads((dest / "manifest.json").read_text())
    assert m2["previous"] == "2026.11.28.1" and "Nuovo, N., Libro (2026).pdf" in m2["notes_vi"]
    assert json.loads((dest / "manifest.prev.json").read_text())["data_version"] == "2026.11.28.1"
    s2 = P.sync(str(dest), tgt, key.public_key())
    assert s2["fetched_shards"] == r2["new_shards"]          # only the changed shards transfer
    assert s2["linked_files"] > 0 and s2["pieces_from_old"] > 0
    v2 = tgt / "versions" / "2026.11.28.2"
    assert tree_digest(v2) == {k: v for k, v in tree_digest(root).items() if not k.endswith(".DS_Store")}
    assert (v1 / "models/m/w.bin").stat().st_ino == (v2 / "models/m/w.bin").stat().st_ino   # hard link
    if os.name != "nt":                          # the `current` symlink is POSIX only; current.json everywhere
        assert os.readlink(tgt / "current") == "versions/2026.11.28.2"
    # mtimes come through (lemmas.py compares the FTS5 file's mtime_ns)
    for f in m2["files"]:
        assert (v2 / f["path"]).stat().st_mtime_ns == f["mtime_ns"] == (root / f["path"]).stat().st_mtime_ns
    # the previous version stays for rollback; the old one goes on the next sync
    assert v1.is_dir()
    (root / "build" / "books" / "eeeeeeeeeeee.json").write_text("{}")
    publish(root, dest, key, version="2026.11.28.3")
    s3 = P.sync(str(dest), tgt, key.public_key())
    assert s3["removed_versions"] == ["2026.11.28.1"] and v2.is_dir()
    # shards of the two kept manifests stay on the publish side; older ones are pruned
    keep = {r["path"] for n in ("manifest.json", "manifest.prev.json")
            for r in json.loads((dest / n).read_text())["shards"]}
    have = {p.relative_to(dest).as_posix() for p in (dest / "shards").rglob("*") if p.is_file()}
    assert have == keep


def test_touched_file_keeps_its_shards_and_is_rebuilt_locally(tmp_path, key):
    root, dest, tgt = make_root(tmp_path / "data"), tmp_path / "od", tmp_path / "client"
    publish(root, dest, key, version="2026.11.28.1")
    P.sync(str(dest), tgt, key.public_key())
    f = root / "build/index/semsearch.sqlite"
    os.utime(f, ns=(1_700_000_000_000_000_000,) * 2)                  # same bytes, new mtime
    r = publish(root, dest, key, version="2026.11.28.2")
    assert r["new_shards"] == 0
    s = P.sync(str(dest), tgt, key.public_key())
    assert s["fetched_shards"] == 0 and s["pieces_from_old"] > 0
    v1, v2 = tgt / "versions/2026.11.28.1", tgt / "versions/2026.11.28.2"
    g = "build/index/semsearch.sqlite"
    assert (v2 / g).stat().st_mtime_ns == 1_700_000_000_000_000_000
    assert (v1 / g).stat().st_mtime_ns != (v2 / g).stat().st_mtime_ns     # old version untouched


def test_unchanged_publish_keeps_the_manifest(tmp_path, key):
    """P8.5d fix: a publish with no change at all writes no new manifest (no new data version)."""
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    publish(root, dest, key)
    before = (dest / "manifest.json").read_bytes()
    r = publish(root, dest, key)
    assert r.get("unchanged") and r["new_shards"] == 0
    assert (dest / "manifest.json").read_bytes() == before and not (dest / "manifest.prev.json").exists()
    (root / "library" / "INDEX.md").write_text("index 2\n", encoding="utf-8")
    r2 = publish(root, dest, key)
    assert not r2.get("unchanged") and json.loads((dest / "manifest.json").read_text())["data_version"] != \
        json.loads(before)["data_version"]


def test_unchanged_publish_writes_nothing(tmp_path, key):
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    publish(root, dest, key, version="2026.11.28.1")
    r = publish(root, dest, key, version="2026.11.28.2")
    assert r["new_shards"] == 0 and r["new_bytes"] == 0


def test_dry_run_writes_nothing(tmp_path, key):
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    r = publish(root, dest, key, dry_run=True)
    assert r["dry_run"] and not dest.exists()


def test_sync_refuses_bad_signature_and_corrupt_shard(tmp_path, key):
    root, dest, tgt = make_root(tmp_path / "data"), tmp_path / "od", tmp_path / "client"
    publish(root, dest, key, version="2026.11.28.1")
    m = json.loads((dest / "manifest.json").read_text())
    good = (dest / "manifest.json").read_bytes()
    m["min_app_version"] = "0.0.1"                           # edited without re-signing
    (dest / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(P.BadSignature):
        P.sync(str(dest), tgt, key.public_key())
    (dest / "manifest.json").write_bytes(good)
    shard = dest / m["shards"][0]["path"]
    shard.write_bytes(b"x" + shard.read_bytes()[1:])
    with pytest.raises(SystemExit, match="sha256"):
        P.sync(str(dest), tgt, key.public_key())
    assert not (tgt / "current.json").exists()               # nothing swapped


def test_min_app_version(tmp_path, key):
    root, dest, tgt = make_root(tmp_path / "data"), tmp_path / "od", tmp_path / "client"
    publish(root, dest, key, version="2026.11.28.1", min_app_version="1.2.0")
    with pytest.raises(SystemExit, match="needs app"):
        P.sync(str(dest), tgt, key.public_key(), app_version="1.1.9")
    assert P.sync(str(dest), tgt, key.public_key(), app_version="1.10.0")["fetched_shards"] > 0


def test_sync_resumes(tmp_path, key):
    root, dest, tgt = make_root(tmp_path / "data"), tmp_path / "od", tmp_path / "client"
    r = publish(root, dest, key, version="2026.11.28.1")
    a = P.sync(str(dest), tgt, key.public_key(), stop_after="fetch")
    assert a["fetched_shards"] == r["distinct_shards"]
    b = P.sync(str(dest), tgt, key.public_key(), stop_after="build")
    assert b["fetched_shards"] == 0                          # shards kept in staging
    c = P.sync(str(dest), tgt, key.public_key())
    assert c["fetched_shards"] == 0 and c["shards_already_staged"] == r["distinct_shards"]
    assert not (tgt / "staging" / "2026.11.28.1").exists()


def test_sync_over_http(tmp_path, key):
    root, dest, tgt = make_root(tmp_path / "data"), tmp_path / "od", tmp_path / "client"
    publish(root, dest, key, version="2026.11.28.1")
    h = partial(http.server.SimpleHTTPRequestHandler, directory=str(dest))
    h.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        s = P.sync(f"http://127.0.0.1:{srv.server_address[1]}", tgt, key.public_key())
    finally:
        srv.shutdown()
    assert s["fetched_shards"] > 0
    assert (tgt / "versions/2026.11.28.1/library/INDEX.md").read_text() == "index\n"


def test_snapshot_rejects_truncated_sqlite(tmp_path):
    r = make_root(tmp_path / "d")
    f = r / "build/index/semsearch.sqlite"
    with open(f, "ab") as fh:
        fh.write(b"\0" * 100)                                 # not a whole number of pages
    with pytest.raises(SystemExit, match="not consistent"):
        P.snapshot([P.Item("build/index/semsearch.sqlite", f, "file", 16 * KiB)], tmp_path / "snap")


def test_prune_never_touches_other_files(tmp_path, key):
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    (dest / "shards" / "ab").mkdir(parents=True)
    (dest / "shards" / "ab" / "notes.txt").write_text("keep me")
    (dest / "2026-11-28").mkdir()
    (dest / "2026-11-28" / ("0" * 64 + ".zst")).write_text("archive")
    publish(root, dest, key, version="2026.11.28.1")
    assert (dest / "shards/ab/notes.txt").exists() and (dest / "2026-11-28").is_dir()


def test_next_version():
    assert P.next_version(None, "2026.11.28") == "2026.11.28.1"
    assert P.next_version("2026.11.28.3", "2026.11.28") == "2026.11.28.4"
    assert P.next_version("2026.11.27.9", "2026.11.28") == "2026.11.28.1"


def test_strip_volatile():
    d = {"results": [{"id": 1, "score": 0.5}], "took_ms": 12, "timing": {"a": 1}, "elapsed_s": 1.0,
         "generation": 3}
    assert P.strip_volatile(d) == {"results": [{"id": 1, "score": 0.5}]}


def test_default_items_cover_the_server_data(tmp_path):
    r = make_root(tmp_path / "d")
    items, notes = P.default_items(r, hub=tmp_path / "nohub")
    targets = {i.target for i in items}
    assert {"build/index/semsearch.sqlite", "library", "build/books"} <= targets
    assert any("bge-m3" in n for n in notes) and any("verses.sqlite" in n for n in notes)


# ---------------------------------------------------------------- P8.33 books on demand

def lazy_items(root: Path) -> list:
    return [P.Item("build/index/semsearch.sqlite", root / "build/index/semsearch.sqlite", "file", 16 * KiB),
            P.Item("library", root / "library", "tree", buckets=4),
            P.Item("build/books", root / "build/books", "lazy")]


def publish_lazy(root, dest, key, **kw):
    snap = root.parent / f"snap-{os.urandom(3).hex()}"
    return P.build_and_upload(P.snapshot(lazy_items(root), snap), dest, key, threads=2, **kw)


def test_lazy_books_are_objects_in_the_signed_manifest_not_in_the_shards(tmp_path, key):
    import zstandard
    root, dest, tgt = make_root(tmp_path / "data"), tmp_path / "od", tmp_path / "client"
    r1 = publish_lazy(root, dest, key, version="2026.12.14.1")
    m1 = json.loads((dest / "manifest.json").read_text())
    P.verify_obj(m1, key.public_key())                       # the book index is signed
    assert not any(f["path"].startswith("build/books/") for f in m1["files"])
    assert not any(s["target"] == "build/books" for s in m1["shards"])
    assert r1["books"] == len(m1["books"]) == 5 and r1["new_books"] == 5
    assert m1["books_raw_size"] == sum((root / b["path"]).stat().st_size for b in m1["books"])
    for b in m1["books"]:
        obj = (dest / b["obj"]).read_bytes()
        assert b["obj"] == f"books/{b['sha256'][:2]}/{b['sha256']}.json.zst"
        assert len(obj) == b["obj_size"] and hashlib.sha256(obj).hexdigest() == b["obj_sha256"]
        raw = zstandard.ZstdDecompressor().decompress(obj)
        assert raw == (root / b["path"]).read_bytes() and hashlib.sha256(raw).hexdigest() == b["sha256"]
    # a book index edited without re-signing is refused
    bad = dict(m1, books=m1["books"][:-1])
    with pytest.raises(P.BadSignature):
        P.verify_obj(bad, key.public_key())
    # the client sync does not download the books
    s1 = P.sync(str(dest), tgt, key.public_key())
    v1 = tgt / "versions" / "2026.12.14.1"
    assert s1["books"] == 5 and not (v1 / "build" / "books").exists()
    # unchanged: no new data version; one changed book: one new object, the old one kept a generation
    assert publish_lazy(root, dest, key).get("unchanged")
    (root / "build/books/000000000001.json").write_text('{"pages": []}')
    r2 = publish_lazy(root, dest, key, version="2026.12.14.2")
    assert r2["new_books"] == 1 and r2["new_shards"] == 0 and r2["changed"] == ["build/books"]
    old = {b["path"]: b for b in m1["books"]}["build/books/000000000001.json"]
    assert (dest / old["obj"]).is_file()                     # the previous manifest still lists it
    # the client's book cache: kept for the new and the previous manifest, the rest pruned
    cache = tgt / P.BOOK_CACHE
    cache.mkdir(parents=True)
    m2 = json.loads((dest / "manifest.json").read_text())
    new = {b["path"]: b for b in m2["books"]}["build/books/000000000001.json"]
    for sha in (old["sha256"], new["sha256"], "f" * 64):
        (cache / f"{sha}.json.zst").write_bytes(b"x")
    (cache / "notes.txt").write_text("keep")
    s2 = P.sync(str(dest), tgt, key.public_key())
    assert s2["books_cache_pruned"] == 1
    assert {p.name for p in cache.iterdir()} == {f"{old['sha256']}.json.zst", f"{new['sha256']}.json.zst", "notes.txt"}
    # a third release drops the first one's objects on the publish side and its cache on the client
    (root / "build/books/000000000002.json").write_text('{"pages": [1]}')
    publish_lazy(root, dest, key, version="2026.12.14.3")
    assert not (dest / old["obj"]).exists()
    keep = {b["obj"] for n in ("manifest.json", "manifest.prev.json") for b in json.loads((dest / n).read_text())["books"]}
    assert {p.relative_to(dest).as_posix() for p in (dest / "books").rglob("*") if p.is_file()} == keep
    P.sync(str(dest), tgt, key.public_key())
    assert not (cache / f"{old['sha256']}.json.zst").exists() and (cache / f"{new['sha256']}.json.zst").exists()


def test_lazy_books_need_the_new_app(tmp_path):
    r = make_root(tmp_path / "d")
    items, _ = P.default_items(r, hub=tmp_path / "nohub")
    assert {i.kind for i in items if i.target == "build/books"} == {"lazy"}
    need, why = P.required_app(items)
    assert need == P.LAZY_APP and any("build/books" in w for w in why)
    assert P.vtuple(P.LAZY_APP) > P.vtuple("0.1.43")          # the apps up to 0.1.43 read build/books from the shards


def test_lazy_books_dry_run_writes_nothing(tmp_path, key):
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    r = publish_lazy(root, dest, key, dry_run=True)
    assert r["new_books"] == 5 and r["new_books_raw_bytes"] > 0 and not dest.exists()


def test_check_items_names_what_a_reader_would_miss(tmp_path):
    """Library files no search finds, hits without a file, files not shipped, old side files."""
    root = tmp_path / "data"
    lib = root / "library" / "Commentari - Marco"
    lib.mkdir(parents=True)
    for n in ("a.pdf.md", "New book.pdf.md", ".hidden.pdf.md"):
        (lib / n).write_text("x", encoding="utf-8")
    (root / "library" / "INDEX.md").write_text("index", encoding="utf-8")
    db = root / "build" / "index" / "semsearch.sqlite"
    db.parent.mkdir(parents=True)
    c = sqlite3.connect(db)
    c.executescript("create table chunks(id integer primary key, path text); create table files(path text);")
    paths = ["library/commentari - Marco/a.pdf.md", "library/Commentari - Marco/.hidden.pdf.md",
             "library/Commentari - Marco/Gone.pdf.md"]
    c.executemany("insert into chunks(path) values (?)", [(p,) for p in paths])
    c.executemany("insert into files values (?)", [(p,) for p in paths])
    c.commit(), c.close()
    side = db.with_name("semsearch.fts5.sqlite")
    c = sqlite3.connect(side)
    c.execute("create table meta(k text, v text)")
    c.executemany("insert into meta values (?, ?)", [("chunks", "2"), ("max_id", "2")])
    c.commit(), c.close()
    items = [P.Item("build/index/semsearch.sqlite", db, "file"), P.Item("library", root / "library", "tree"),
             P.Item("build/index/semsearch.fts5.sqlite", side, "file")]
    got = P.check_items(items)
    assert len(got) == 4
    assert "not shipped" in got[0] and ".hidden" in got[0]
    assert "not in the index" in got[1] and "New book" in got[1] and "a.pdf" not in got[1]
    assert "have no library file" in got[2] and "Gone" in got[2]
    assert "another index (2 chunks, the index has 3)" in got[3]
    for f in (lib / "New book.pdf.md", lib / ".hidden.pdf.md"):
        f.unlink()
    c = sqlite3.connect(db)
    c.execute("delete from chunks where id > 1")
    c.execute("delete from files where path not like '%/a.pdf.md'")
    c.commit(), c.close()
    c = sqlite3.connect(side)
    c.execute("update meta set v = '1'")
    c.commit(), c.close()
    assert P.check_items(items) == []
