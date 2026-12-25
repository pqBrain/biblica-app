# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""Tests for tools/bookpkg.py (P8.21): a book package merged into an index gives the same
index, FTS vocabulary, bm25 answers, verse rows and vecq copies as indexing the book directly;
signatures and member hashes are enforced; versions, replacement and removal behave.

Run: uv run --with pytest --with cryptography --with zstandard --with numpy --with sqlite-vec \
     pytest tools/test_bookpkg.py
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import sys
import tarfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["BIBLICA_VEC_CACHE"] = "off"

import bookpkg as B  # noqa: E402
import semsearch as S  # noqa: E402
import verse_index as V  # noqa: E402

np = pytest.importorskip("numpy")


class FakeEmb:
    tag = S.LazyEmbedder.tag
    dtype = "fp16"
    device = "cpu"

    def encode(self, texts, batch=8):
        out = np.zeros((len(texts), S.DIM), dtype=np.float32)
        for i, t in enumerate(texts):
            seed = int(hashlib.sha256(t.encode()).hexdigest()[:8], 16)
            v = np.random.default_rng(seed).standard_normal(S.DIM).astype(np.float32)
            out[i] = v / np.linalg.norm(v)
        return out


class FakeCpuEmb(FakeEmb):
    dtype = "fp32"


def book_md(book_id: str, title: str, paras: list[str]) -> str:
    fm = {"book_id": book_id, "author": ["Rossi, Mario"], "title": title, "year": "1999",
          "lang": "it", "gospel": ["mark"], "pipeline": "test"}
    lines = ["---", *(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fm.items()), "---", ""]
    for n, p in enumerate(paras, 1):
        lines += [f"<!-- p. {n} | pdf {n} -->", "", p, ""]
    return "\n".join(lines)


LONG = " ".join(["parola"] * 350)
BOOKS = {
    "aaaaaaaaaaaa": ("Il vangelo", [f"Gesù chiama i discepoli lungo il mare (Mc 1,16). {LONG}",
                                     f"Il regno di Dio è vicino (Mc 1,15). {LONG}"]),
    "bbbbbbbbbbbb": ("The sower", [f"The parable of the sower in Mark 4:3-9 speaks of soil. {LONG}"]),
}
NEW = ("cccccccccccc", "La parabole", [f"La parabole du semeur (Mc 4,3-9) et la lampe (Mc 4,21). {LONG}",
                                       f"Le grain de moutarde, Marc 4,30-32, petit et grand. {LONG}"])


def write_book(root: Path, book_id: str, title: str, paras: list[str], folder: str = "Commentari - Marco") -> Path:
    p = root / "library" / folder / f"{title}.pdf.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(book_md(book_id, title, paras), encoding="utf-8")
    return p


def full_index(root: Path, books: dict, f32: bool = False) -> Path:
    """A data root with an index and all side files built from scratch (`f32`: with the float32
    `vec` table of the indexes before P8.31)."""
    files = [write_book(root, bid, t, ps) for bid, (t, ps) in books.items()]
    db = root / B.INDEX
    con = S.connect(db, f32=f32)
    emb = FakeEmb()
    S.check_model(con, emb)
    S.index_files(con, files, emb, log=lambda m: None, rel_of=lambda p: S.rel(p, root))
    con.close()
    old = os.environ.get("BIBLICA_DATA")
    os.environ["BIBLICA_DATA"] = str(root)
    try:
        S.build_fts(db, log=lambda m: None)
        assert V.main(["build", "--src", str(db), "--workers", "1"]) == 0
    finally:
        if old is None:
            os.environ.pop("BIBLICA_DATA", None)
        else:
            os.environ["BIBLICA_DATA"] = old
    S.build_vecq(db, log=lambda m: None)
    cat = sqlite3.connect(root / B.CATALOG)
    cat.execute("create table files (sha256 text primary key, book_id text, kind text, size_mb real, pages int, "
                "empty int, n_paths int)")
    cat.commit()
    cat.close()
    return db


@pytest.fixture
def keys(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    k = Ed25519PrivateKey.generate()
    return k, [k.public_key()]


def make_pkg(tmp_path: Path, key, book=NEW, version="20261209000000", folder="Commentari - Marco") -> Path:
    src = tmp_path / "src"
    md = write_book(src, book[0], book[1], book[2], folder)
    cat = tmp_path / "srccat.sqlite"
    c = sqlite3.connect(cat)
    c.execute("create table if not exists files (sha256 text primary key, book_id text, kind text, size_mb real, "
              "pages int, empty int, n_paths int)")
    c.execute("insert or replace into files values ('f' || ?, ?, 'pdf', 1.0, 2, 0, 1)", (book[0], book[0]))
    c.commit()
    c.close()
    return B.build(md, tmp_path / "pkgs", path=S.rel(md, src), catalog=cat, emb=FakeEmb(), key=key,
                   version=version)


def vocab(f: Path) -> list:
    c = sqlite3.connect(":memory:")
    c.execute("attach database ? as f", (str(f),))
    c.execute("create virtual table temp.v using fts5vocab(f, fts, row)")
    return c.execute("select term, doc, cnt from temp.v order by term").fetchall()


def rows(db: Path, sql: str) -> list:
    c = sqlite3.connect(db)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def vec_rows(db: Path) -> dict:
    """text hash -> (bits, fp16) of the `.vecq` file (P8.31: the vectors' source of truth)."""
    c = sqlite3.connect(db)
    c.execute("attach database ? as q", (str(S.vecq_path(db)),))
    out = {h: (b, v) for h, b, v in c.execute(
        "select c.hash, b.b, f.v from chunks c join q.f16 f on f.id = c.id join q.bits b on b.id = c.id")}
    n = c.execute("select count(*) from chunks").fetchone()[0]
    c.close()
    assert len(out) == len({h for (h,) in rows(db, "select hash from chunks")}) and n
    return out


def f32_count(db: Path) -> int | None:
    import sqlite_vec
    c = sqlite3.connect(db)
    c.enable_load_extension(True)
    sqlite_vec.load(c)
    try:
        return c.execute("select count(*) from vec").fetchone()[0] if S.has_f32(c) else None
    finally:
        c.close()


@pytest.mark.parametrize("f32", [False, True])
def test_apply_equals_direct_index(tmp_path, keys, f32):
    """P8.31: into an index without the float32 table (vectors in `.vecq` only), and into one
    from before that still has it (both stores filled)."""
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS, f32=f32)
    pkg = make_pkg(tmp_path, key)
    res = B.apply(live, [pkg], keys=pubs)
    assert res["apply"] == [pkg.name] and res["books"]["cccccccccccc"]["chunks"] == 2
    ref = tmp_path / "ref"
    full_index(ref, BOOKS | {NEW[0]: (NEW[1], NEW[2])})
    rdb = ref / B.INDEX
    q = "select path, line_start, line_end, hash, book_id, text from chunks order by path, line_start"
    assert rows(db, q) == rows(rdb, q)
    assert vec_rows(db) == vec_rows(rdb)
    assert f32_count(db) == (rows(db, "select count(*) from chunks")[0][0] if f32 else None)
    assert vocab(S.fts_path(db)) == vocab(S.fts_path(rdb))
    vq = "select osis, k1, k2, kind, line, pdf, printed, ref from verses order by 1, 2, 3, 4, 5, 6, 7, 8"
    assert rows(V.refs_path(db), vq) == rows(V.refs_path(rdb), vq)
    assert any(r[0].startswith("Mark.4") for r in rows(V.refs_path(db), vq))
    S.fts_connect(str(db)).close()
    V.open_index(db).close()
    vm = dict(rows(S.vecq_path(db), "select k, v from meta"))
    assert json.loads(vm["chunks"]) == rows(db, "select count(*) from chunks")[0][0]
    assert rows(S.vecq_path(db), "select count(*) from f16")[0][0] == json.loads(vm["chunks"])
    reg = json.loads((live / B.REGISTRY).read_text())
    assert reg["books"]["cccccccccccc"]["version"] == "20261209000000"
    assert (live / "library" / "Commentari - Marco" / "La parabole.pdf.md").exists()
    assert rows(live / B.CATALOG, "select book_id from files") == [("cccccccccccc",)]
    assert Path(res["backup"]).exists()
    # applying again does nothing
    again = B.apply(live, [pkg], keys=pubs)
    assert again["apply"] == [] and again["skipped"] == [pkg.name]


def test_versioned_root_keeps_the_base(tmp_path, keys):
    key, pubs = keys
    root = tmp_path / "data"
    v1 = root / "versions" / "2026.12.09.1"
    db = full_index(v1, BOOKS)
    (root / "current.json").write_text(json.dumps({"data_version": "2026.12.09.1", "path": "versions/2026.12.09.1"}))
    n0 = rows(db, "select count(*) from chunks")[0][0]
    res = B.apply(root, [make_pkg(tmp_path, key)], keys=pubs)
    cur = json.loads((root / "current.json").read_text())
    assert cur["data_version"] == "2026.12.09.1" and cur["path"] != "versions/2026.12.09.1"
    new = root / cur["path"]
    assert rows(db, "select count(*) from chunks")[0][0] == n0              # base untouched
    assert rows(new / B.INDEX, "select count(*) from chunks")[0][0] == n0 + 2
    a = v1 / "library" / "Commentari - Marco" / "Il vangelo.pdf.md"
    assert os.path.samefile(a, new / a.relative_to(v1))                      # unchanged files hard-linked
    assert not (v1 / "library" / "Commentari - Marco" / "La parabole.pdf.md").exists()
    assert res["mode"] == "version" and not (root / "staging").exists() or not any((root / "staging").iterdir())


def test_newer_version_replaces_and_remove_drops(tmp_path, keys):
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    B.apply(live, [make_pkg(tmp_path, key)], keys=pubs)
    changed = (NEW[0], NEW[1], [NEW[2][0], f"Un autre texte sur Marc 4,26-29, la semence. {LONG}"])
    p2 = make_pkg(tmp_path / "v2", key, changed, version="20261210000000")
    older = make_pkg(tmp_path / "v0", key, NEW, version="20261208000000")
    res = B.apply(live, [older, p2], keys=pubs)
    assert res["apply"] == [p2.name]
    assert res["books"][NEW[0]]["reused"] >= 1                               # the unchanged chunk keeps its id
    texts = [t for (t,) in rows(db, "select text from chunks where book_id = 'cccccccccccc'")]
    assert any("semence" in t for t in texts) and not any("moutarde" in t for t in texts)
    assert vocab(S.fts_path(db)) and ("moutarde",) not in [(t,) for t, *_ in vocab(S.fts_path(db))]
    rm = B.build_remove(NEW[0], "library/Commentari - Marco/La parabole.pdf.md", tmp_path / "rm", key=key,
                        version="20261211000000")
    B.apply(live, [rm], keys=pubs)
    assert rows(db, "select count(*) from chunks where book_id = 'cccccccccccc'")[0][0] == 0
    assert not (live / "library" / "Commentari - Marco" / "La parabole.pdf.md").exists()
    assert ("semence",) not in [(t,) for t, *_ in vocab(S.fts_path(db))]
    assert json.loads((live / B.REGISTRY).read_text())["books"][NEW[0]]["op"] == "remove"


def test_moved_book_leaves_its_old_path(tmp_path, keys):
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    B.apply(live, [make_pkg(tmp_path, key)], keys=pubs)
    p2 = make_pkg(tmp_path / "v2", key, version="20261210000000", folder="01.Matteo-Commentari")
    res = B.apply(live, [p2], keys=pubs)
    assert res["books"][NEW[0]]["moved_from"] == ["library/Commentari - Marco/La parabole.pdf.md"]
    assert rows(db, "select distinct path from chunks where book_id = 'cccccccccccc'") == \
        [("library/01.Matteo-Commentari/La parabole.pdf.md",)]
    assert not (live / "library" / "Commentari - Marco" / "La parabole.pdf.md").exists()


def test_refusals(tmp_path, keys):
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    pkg = make_pkg(tmp_path, key)
    # another key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    res = B.apply(live, [pkg], keys=[Ed25519PrivateKey.generate().public_key()])
    assert res["apply"] == [] and "bad signature" in res["refused"][0]["error"]
    # a member changed after signing
    import zstandard
    raw = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(pkg.read_bytes())).read()
    tf = tarfile.open(fileobj=io.BytesIO(raw))
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as w:
        for ti in tf.getmembers():
            b = tf.extractfile(ti).read()
            if ti.name == "library.md":
                b = b.replace(b"semeur", b"SEMEUR")
            ti.size = len(b)
            w.addfile(ti, io.BytesIO(b))
    bad = tmp_path / "bad" / pkg.name
    bad.parent.mkdir()
    bad.write_bytes(zstandard.ZstdCompressor().compress(out.getvalue()))
    res = B.apply(live, [bad], keys=pubs)
    assert "does not match its signed hash" in res["refused"][0]["error"]
    # an index built with another model
    c = sqlite3.connect(db)
    c.execute("update meta set v = 'other@model' where k = 'model'")
    c.commit()
    c.close()
    with pytest.raises(B.PackageError, match="index built with"):
        B.apply(live, [pkg], keys=pubs)
    assert not list((live / "build" / "index").glob(".pkg-stage-*"))         # stage cleaned up
    assert not (live / B.REGISTRY).exists()


def test_dry_run_and_app_version(tmp_path, keys):
    key, pubs = keys
    live = tmp_path / "live"
    full_index(live, BOOKS)
    pkg = make_pkg(tmp_path, key)
    res = B.apply(live, [pkg.parent], keys=pubs, dry_run=True)
    assert res["apply"] == [pkg.name] and not (live / B.REGISTRY).exists()


def test_updater_packages_channel(tmp_path, keys, monkeypatch):
    """The PC's updater merges the packages of its packages folder into the current data
    version, once; a damaged package is refused and remembered."""
    sys.path.insert(0, str(HERE / "release"))
    import updater as U
    key, pubs = keys
    from cryptography.hazmat.primitives import serialization
    pub = tmp_path / "data.pub.pem"
    pub.write_bytes(pubs[0].public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    inst = tmp_path / "install"
    v1 = inst / "data" / "versions" / "2026.12.09.1"
    full_index(v1, BOOKS)
    (inst / "data" / "current.json").write_text(json.dumps({"data_version": "2026.12.09.1",
                                                            "path": "versions/2026.12.09.1"}))
    pkgs = tmp_path / "work" / "packages"
    pkg = make_pkg(tmp_path, key)
    pkgs.mkdir(parents=True)
    os.replace(pkg, pkgs / pkg.name)
    (pkgs / "book-dddddddddddd-20261209000000.tar.zst").write_bytes(b"not a package")
    (inst / "install.json").write_text(json.dumps({"packages_source": str(pkgs), "trusted_data_key": str(pub)}))
    monkeypatch.setenv("BIBLICA_UPDATE_DIR", str(tmp_path / "upd"))
    monkeypatch.setattr(U, "status_of", lambda port: None)              # no live server
    ins = U.Install(inst)
    st = U.Status(ins)
    assert U.packages_channel(ins, st) == "1 applied"
    cur = json.loads((inst / "data" / "current.json").read_text())
    assert "+p" in cur["path"]
    assert rows(inst / "data" / cur["path"] / B.INDEX, "select count(*) from chunks where book_id = 'cccccccccccc'")[0][0] == 2
    assert "book-dddddddddddd-20261209000000.tar.zst" in ins.refused()["packages"]
    assert U.packages_channel(ins, st) == "up_to_date"


def test_resign_kaggle_build(tmp_path, keys):
    """A package signed with a throwaway key (a Kaggle kernel) is refused until resigned."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key, pubs = keys
    live = tmp_path / "live"
    full_index(live, BOOKS)
    pkg = make_pkg(tmp_path, Ed25519PrivateKey.generate())
    assert B.apply(live, [pkg], keys=pubs, dry_run=True)["refused"]
    good = B.resign(pkg, tmp_path / "resigned", key=key)
    res = B.apply(live, [good], keys=pubs)
    assert res["apply"] == [good.name] and "resigned_at" in B.read_package(good, pubs).meta


def test_updater_packages_over_a_share_link(tmp_path, keys, monkeypatch):
    """A share link to the Biblica folder: only files under a `packages` folder are fetched."""
    sys.path.insert(0, str(HERE / "release"))
    import datasync as DS
    import updater as U
    key, _ = keys
    pkg = make_pkg(tmp_path, key)
    other = tmp_path / "secret.tar.zst"
    other.write_bytes(b"x")

    class F:
        def __init__(self, p):
            self.p, self.size = p, p.stat().st_size

    class FakeShare:
        def __init__(self, link):
            self._f = {f"work/packages/{pkg.name}": F(pkg), "backup/book-x-1.tar.zst": F(other)}

        def files(self):
            return self._f

        def fetch(self, rel, dst):
            dst.write_bytes(self._f[rel].p.read_bytes())
            return self._f[rel].size

    monkeypatch.setattr(DS, "ShareSource", FakeShare)
    monkeypatch.setenv("BIBLICA_UPDATE_DIR", str(tmp_path / "upd"))
    inst = tmp_path / "install"
    inst.mkdir()
    (inst / "install.json").write_text(json.dumps({"packages_source": "https://example.sharepoint.com/:f:/g/x"}))
    got = U.packages_source(U.Install(inst))
    assert sorted(p.name for p in got.iterdir()) == [pkg.name]


def test_fp32_package_into_fp16_index(tmp_path, keys):
    """A CPU build (fp32) merges into an index built in fp16; another dtype is refused."""
    key, pubs = keys
    live = tmp_path / "live"
    full_index(live, BOOKS)
    src = tmp_path / "src"
    md = write_book(src, *NEW)
    pkg = B.build(md, tmp_path / "pkgs", path=S.rel(md, src), emb=FakeCpuEmb(), key=key, version="20261209000000")
    assert B.apply(live, [pkg], keys=pubs)["books"][NEW[0]]["chunks"] == 2


class NoEmb(FakeEmb):
    def encode(self, texts, batch=8):
        raise AssertionError(f"{len(texts)} texts embedded: the index had their vectors")


def test_build_reuses_fp16_vectors_of_an_index_without_f32(tmp_path, keys):
    """P8.31: `build --reuse-db` takes the vectors an index without the float32 table holds
    (its `.vecq` fp16 copy, widened), so nothing is embedded again."""
    key, _ = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    assert f32_count(db) is None
    bid, (title, paras) = next(iter(BOOKS.items()))
    md = live / "library" / "Commentari - Marco" / f"{title}.pdf.md"
    pkg = B.build(md, tmp_path / "pkgs", path=S.rel(md, live), reuse_db=db, emb=NoEmb(), key=key)
    got = B.read_package(pkg, check_sig=False)
    assert got.book_id == bid
    have = {h: np.frombuffer(v, dtype=np.float16).astype(np.float32).tobytes()
            for h, (_, v) in vec_rows(db).items()}
    assert got.vectors() and all(have[h] == v for h, v in got.vectors().items())


def test_package_does_not_overwrite_shared_catalog_rows(tmp_path):
    """P5.16: a package built off the Mac knows an author only from its file name."""
    db = tmp_path / "c.sqlite"
    c = sqlite3.connect(db)
    c.execute("create table people (person_id text primary key, display text, given text, viaf text)")
    c.execute("create table editions (edition_id text primary key, title text)")
    c.execute("insert into people values ('p_x', 'Robert Alan Smith', 'Robert Alan', null)")
    c.execute("insert into editions values ('e_1', 'old')")
    c.execute("create table work_people (work_id text, person_id text, role text, primary key (work_id, person_id, role))")
    c.execute("insert into work_people values ('w_1', 'p_x', 'author')")
    c.commit()

    class P:
        meta = {"catalog": {"people": [{"person_id": "p_x", "display": "R. A. Smith", "given": "R. A.", "viaf": "9"},
                                       {"person_id": "p_y", "display": "J. New", "given": "J.", "viaf": None}],
                            "editions": [{"edition_id": "e_1", "title": "new"}],
                            "work_people": [{"work_id": "w_1", "person_id": "p_y", "role": "author"},
                                            {"work_id": "w_2", "person_id": "p_y", "role": "author"},
                                            {"work_id": "w_2", "person_id": "p_x", "role": "author"}]}}

    B.upsert_catalog(db, [P()])
    assert c.execute("select * from people order by 1").fetchall() == [
        ("p_x", "Robert Alan Smith", "Robert Alan", "9"), ("p_y", "J. New", "J.", None)]
    assert c.execute("select title from editions").fetchone() == ("new",)     # the book's own row is replaced
    assert c.execute("select work_id, person_id from work_people order by 1, 2").fetchall() == [
        ("w_1", "p_x"), ("w_2", "p_x"), ("w_2", "p_y")]


# ---------------------------------------------------------------- a merge loses no other book

OTHER = ("dddddddddddd", NEW[1], [f"Un autre livre sur Marc 6,30-44, les pains. {LONG}"])     # same file name


def texts_of(db: Path, book_id: str) -> list[str]:
    return [t for (t,) in rows(db, f"select text from chunks where book_id = '{book_id}' order by line_start")]


def test_removing_a_book_keeps_the_book_that_took_its_file(tmp_path, keys):
    """A corrected PDF is a new book id under the same file name; the late `remove` of the old id
    used to delete the new book from the index and from the library."""
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    B.apply(live, [make_pkg(tmp_path, key)], keys=pubs)
    res = B.apply(live, [make_pkg(tmp_path / "o", key, OTHER, version="20261210000000")], keys=pubs)
    assert res["books"][OTHER[0]]["replaced_book"] == NEW[0] and NEW[0] in res["warnings"][0]
    path = "library/Commentari - Marco/La parabole.pdf.md"
    rm = B.build_remove(NEW[0], path, tmp_path / "rm", key=key, version="20261211000000")
    res = B.apply(live, [rm], keys=pubs)
    assert any("les pains" in t for t in texts_of(db, OTHER[0])) and not texts_of(db, NEW[0])
    assert OTHER[0] in (live / path).read_text(encoding="utf-8")
    assert res["books"][NEW[0]]["path_kept_for"] == OTHER[0] and OTHER[0] in res["warnings"][0]


def test_two_books_for_one_file_in_one_batch(tmp_path, keys):
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    a, b = make_pkg(tmp_path, key), make_pkg(tmp_path / "o", key, OTHER, version="20261210000000")
    res = B.apply(live, [a, b], keys=pubs)
    assert res["apply"] == [b.name] and res["refused"][0]["file"] == a.name
    assert "same file" in res["refused"][0]["error"] and texts_of(db, OTHER[0])


def test_a_package_without_text_does_not_empty_a_book(tmp_path, keys, capsys):
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    B.apply(live, [make_pkg(tmp_path, key)], keys=pubs)
    empty = make_pkg(tmp_path / "e", key, (NEW[0], NEW[1], []), version="20261210000000")
    res = B.apply(live, [empty], keys=pubs)
    assert res["apply"] == [] and "no text" in res["refused"][0]["error"] and len(texts_of(db, NEW[0])) == 2
    # a much shorter version is applied, and said
    many = (NEW[0], NEW[1], [f"Page {i} sur Marc 4. {LONG}" for i in range(6)])
    B.apply(live, [make_pkg(tmp_path / "m", key, many, version="20261211000000")], keys=pubs)
    res = B.apply(live, [make_pkg(tmp_path / "s", key, version="20261212000000")], keys=pubs)
    assert "had 6 chunks, now 2" in res["warnings"][0] and "had 6 chunks" in capsys.readouterr().err


def test_check_stage_sees_a_hole_in_another_book_and_a_side_file_behind(tmp_path, keys):
    key, pubs = keys
    live, stage = tmp_path / "live", tmp_path / "stage"
    full_index(live, BOOKS)
    todo = B.plan(live, [make_pkg(tmp_path, key)], pubs)["todo"]
    res = B.merge(live, stage, todo)
    B.check_stage(stage, todo, live, res)
    for f in (V.refs_path(stage / B.INDEX), S.vecq_path(stage / B.INDEX)):
        c = sqlite3.connect(f)
        old = c.execute("select v from meta where k = 'chunks'").fetchone()[0]
        c.execute("update meta set v = '1' where k = 'chunks'")
        c.commit()
        with pytest.raises(B.PackageError, match="has 1 chunks"):
            B.check_stage(stage, todo, live, res)
        c.execute("update meta set v = ? where k = 'chunks'", (old,))
        c.commit()
        c.close()
    c = sqlite3.connect(stage / B.INDEX)
    c.execute("delete from chunks where id = (select max(id) from chunks where book_id = 'aaaaaaaaaaaa')")
    c.commit()
    c.close()
    with pytest.raises(B.PackageError, match="outside the packages.*Il vangelo.*2 -> 1"):
        B.check_stage(stage, todo, live, res)


def test_the_older_of_two_books_for_one_file_stays_out_on_the_next_run(tmp_path, keys):
    """The package folder is read again on every update. The refused older package was not in the
    registry, so the second run applied it over the newer book, whose text vanished for good."""
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    a, b = make_pkg(tmp_path, key), make_pkg(tmp_path / "o", key, OTHER, version="20261210000000")
    B.apply(live, [a, b], keys=pubs)
    res = B.apply(live, [a, b], keys=pubs)
    assert res["apply"] == [] and res["skipped"] == [b.name]
    assert res["refused"][0]["file"] == a.name and OTHER[0] in res["refused"][0]["error"]
    assert texts_of(db, OTHER[0]) and not texts_of(db, NEW[0])
    # a newer version of the first book still takes the file back
    c = make_pkg(tmp_path / "c", key, version="20261211000000")
    assert B.apply(live, [a, b, c], keys=pubs)["apply"] == [c.name] and texts_of(db, NEW[0])


def test_a_package_without_text_does_not_empty_another_books_file(tmp_path, keys):
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    B.apply(live, [make_pkg(tmp_path, key)], keys=pubs)
    res = B.apply(live, [make_pkg(tmp_path / "e", key, (OTHER[0], NEW[1], []), version="20261210000000")], keys=pubs)
    assert res["apply"] == [] and "no text" in res["refused"][0]["error"] and len(texts_of(db, NEW[0])) == 2


def test_merge_never_reads_the_whole_chunks_table_per_package(tmp_path, keys, monkeypatch):
    """`chunks` holds the texts (16 GB) and has no index on book_id: a count by book_id read all
    of it for every package."""
    key, pubs = keys
    live = tmp_path / "live"
    db = full_index(live, BOOKS)
    sql, real = [], S.connect

    def connect(*a, **k):
        c = real(*a, **k)
        c.set_trace_callback(sql.append)
        return c
    monkeypatch.setattr(S, "connect", connect)
    B.merge(live, tmp_path / "stage", B.plan(live, [make_pkg(tmp_path, key)], pubs)["todo"])
    c = sqlite3.connect(db)
    seen = [q for q in dict.fromkeys(sql) if q.lower().startswith("select") and "chunks" in q and "vq." not in q]
    slow = [q for q in seen if any(r[3].startswith("SCAN") and "chunks" in r[3] and "INDEX" not in r[3]
                                   for r in c.execute("explain query plan " + q))]
    c.close()
    assert seen and slow == []
