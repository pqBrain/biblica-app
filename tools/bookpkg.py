# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "cryptography>=42",
#   "zstandard>=0.22",
#   "numpy>=1.26",
#   "sqlite-vec>=0.1.6",
#   "torch>=2.3",
#   "transformers>=4.44",
# ]
# ///
"""Per-book data packages (P8.21, ops plan GĐ5, decision 0116).

A package carries one book, ready to merge into a server's search index without rebuilding
it: the library markdown, the Reader's page JSON, the book's catalog rows, its chunks' text
hashes and their bge-m3 vectors, signed with the data key. It is built wherever a GPU is
(Kaggle, Colab, the Mac) and merged by the server in seconds.

    uv run tools/bookpkg.py keygen                                   # data key (once), public key into git
    uv run tools/bookpkg.py build library/<…>.md [--book-json F] [--catalog DB] [--reuse-db INDEX]
                                  [--device cuda|mps|cpu|auto] [--out DIR]
    uv run tools/bookpkg.py remove --book-id ID --path library/<…>.md [--out DIR]
    uv run tools/bookpkg.py verify PKG…
    uv run tools/bookpkg.py apply --data ROOT PKG_OR_DIR… [--reload URL] [--dry-run]
    uv run tools/bookpkg.py status --data ROOT

Package `book-<book_id>-<version>.tar.zst` (format `biblica-book-1`): a zstd tar whose first
member is `package.json`, then `library.md`, `book.json` (optional), `chunks.json` (the text
hash, first and last line of every chunk, in order) and `vectors.f32` (float32, 1024 per chunk,
same order). `package.json` holds op (`add` or `remove`), book_id, version (UTC
YYYYMMDDHHMMSS), the library path the index stores (`library/<folder>/<file>.md`), model tag,
dtype, chunker, min_app_version, the catalog rows, the size and sha256 of every member, and an
Ed25519 signature over all of that (tools/publish.py `sign_obj`). The data key
(`~/.config/biblica/signing/data-ed25519.pem`, public part `tools/release/data-signing.pub.pem`)
is not the release key: a leaked data key cannot sign an app. The release key is accepted too.

Apply. Packages are verified (signature, member hashes, the index's model, dtype and chunker),
packages already applied (`build/index/packages.json`, same or newer version per book) are
skipped, the rest are merged into a staged copy of the index and its side files:
`semsearch.index_files` with the package's vectors (re-chunking the markdown must give the
package's hashes, or the package is refused: another chunker), `index_update` for the FTS5,
verse and vecq files, the lemma file rebuilt, catalog rows upserted. Then:
- a data root with `current.json` (the PC, P8.5e): a new version folder
  `versions/<data_version>+p<time>` of hard links to the current one plus the new files,
  `current.json` points at it (same data_version: the next data release still syncs), the
  server reloads it (`/api/_reload {"data": …}`); Windows never renames a file the server has open;
- a live root (the Mac's checkout): the staged files are renamed over the live ones (old ones
  hard-linked to `build/index/.prev/pkg-<time>/`), then `/api/_reload {"reset": true}`.
`build/index/packages.json` goes into every data release (tools/publish.py FILES), so a PC that
syncs a release knows which packages it holds and re-applies the newer ones.

Not updated by a package (until the monthly base rebuild): `build/index/citations.sqlite` and
`library/.greek-folded`.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "release"))

FORMAT = "biblica-book-1"
MIN_APP = "0.0.0"                  # format 1: any app that has this file reads it
DATA_KEY = Path(os.environ.get("BIBLICA_DATA_SIGNING_KEY")
                or Path.home() / ".config" / "biblica" / "signing" / "data-ed25519.pem")
DATA_PUB = TOOLS / "release" / "data-signing.pub.pem"
MAIN_PUB = TOOLS / "release" / "signing.pub.pem"
REGISTRY = "build/index/packages.json"
INDEX = "build/index/semsearch.sqlite"
SIDE = (".fts5.sqlite", ".refs.sqlite", ".lemmas.sqlite", ".vecq.sqlite")
CATALOG = "build/catalog.sqlite"
LEMMA_MAP = "build/open/lemmas.sqlite"
KEEP_PKG_VERSIONS = 2              # package version folders kept on a PC (current + one back)
DIM = 1024


class PackageError(Exception):
    pass


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} bookpkg: {msg}", flush=True)


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def now_version() -> str:
    return time.strftime("%Y%m%d%H%M%S", time.gmtime())


def vt(v: str) -> tuple:
    out = []
    for p in str(v).split("."):
        try:
            out.append(int(p))
        except ValueError:
            out.append(0)
    return tuple(out)


# ---------------------------------------------------------------- keys

def _publish():
    import publish as P
    return P


def load_or_create_key(path: Path = DATA_KEY):
    """The data key (Ed25519, PKCS8 PEM, mode 600), created once with O_EXCL."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if not path.exists() and os.environ.get("BIBLICA_DATA_SIGNING_KEY_PEM"):
        pem = os.environ["BIBLICA_DATA_SIGNING_KEY_PEM"].encode()      # Kaggle / CI secret
        return serialization.load_pem_private_key(pem, password=None)
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path.parent, 0o700)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        pem = Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        with os.fdopen(fd, "wb") as f:
            f.write(pem)
    if os.name != "nt" and (path.stat().st_mode & 0o077):
        raise SystemExit(f"bookpkg: {path} is readable by others; chmod 600 it")
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SystemExit(f"bookpkg: {path} is not an Ed25519 key")
    return key


def public_keys(extra: list[Path] | None = None) -> list:
    from cryptography.hazmat.primitives import serialization
    out = []
    for p in [*(extra or []), DATA_PUB, MAIN_PUB]:
        p = Path(p)
        if p.exists():
            out.append(serialization.load_pem_public_key(p.read_bytes()))
    return out


# ---------------------------------------------------------------- package file

@dataclass
class Package:
    meta: dict
    members: dict[str, bytes] = field(default_factory=dict)
    file: Path | None = None

    @property
    def book_id(self) -> str:
        return self.meta["book_id"]

    @property
    def version(self) -> str:
        return self.meta["version"]

    def vectors(self) -> dict[str, bytes]:
        """text hash -> float32 vector bytes."""
        hs = json.loads(self.members["chunks.json"])
        raw = self.members["vectors.f32"]
        if len(raw) != len(hs) * DIM * 4:
            raise PackageError(f"{self.name()}: {len(raw)} vector bytes for {len(hs)} chunks")
        return {h["hash"]: raw[i * DIM * 4:(i + 1) * DIM * 4] for i, h in enumerate(hs)}

    def name(self) -> str:
        return f"book-{self.book_id}-{self.version}.tar.zst"


def write_package(meta: dict, members: dict[str, bytes], out_dir: Path, key) -> Path:
    P = _publish()
    meta = dict(meta)
    meta["files"] = {n: {"size": len(b), "sha256": sha256(b)} for n, b in sorted(members.items())}
    meta = P.sign_obj(meta, key)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for n, b in [("package.json", json.dumps(meta, ensure_ascii=False, indent=1).encode()),
                     *sorted(members.items())]:
            ti = tarfile.TarInfo(n)
            ti.size, ti.mtime, ti.mode = len(b), 0, 0o644
            tf.addfile(ti, io.BytesIO(b))
    import zstandard
    data = zstandard.ZstdCompressor(level=10).compress(buf.getvalue())
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"book-{meta['book_id']}-{meta['version']}.tar.zst"
    tmp = out.with_name(f".{out.name}.tmp-{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, out)
    return out


def read_package(path: Path, keys: list | None = None, check_sig: bool = True) -> Package:
    """Read and verify: signature by a trusted key (unless `check_sig` is False: `resign`),
    every member's size and sha256, nothing extra, format and fields."""
    P = _publish()
    import zstandard
    try:
        raw = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(Path(path).read_bytes())).read()
        tf = tarfile.open(fileobj=io.BytesIO(raw), mode="r:")
        names = tf.getnames()
        if not names or names[0] != "package.json":
            raise PackageError(f"{path.name}: package.json is not the first member")
        got = {}
        for ti in tf.getmembers():
            if not ti.isfile() or "/" in ti.name or ti.name.startswith(".") or ti.name in got:
                raise PackageError(f"{path.name}: unexpected member {ti.name!r}")
            got[ti.name] = tf.extractfile(ti).read()
    except PackageError:
        raise
    except Exception as e:                                # noqa: BLE001 - any damage is a refusal
        raise PackageError(f"{Path(path).name}: unreadable ({type(e).__name__}: {e})") from None
    meta = json.loads(got.pop("package.json"))
    keys = public_keys() if keys is None else keys
    if not check_sig:
        keys = []
    elif not keys:
        raise PackageError("no trusted public key")
    errs = []
    for k in keys:
        try:
            P.verify_obj(meta, k)
            break
        except P.BadSignature as e:
            errs.append(str(e))
    else:
        if check_sig:
            raise PackageError(f"{Path(path).name}: bad signature ({'; '.join(errs)})")
    if meta.get("format") != FORMAT:
        raise PackageError(f"{Path(path).name}: format {meta.get('format')!r}, this app reads {FORMAT}")
    files = meta.get("files") or {}
    if set(files) != set(got):
        raise PackageError(f"{Path(path).name}: members {sorted(got)} differ from the signed list {sorted(files)}")
    for n, b in got.items():
        if files[n].get("size") != len(b) or files[n].get("sha256") != sha256(b):
            raise PackageError(f"{Path(path).name}: {n} does not match its signed hash")
    for k in ("op", "book_id", "version", "path"):
        if not meta.get(k):
            raise PackageError(f"{Path(path).name}: no {k}")
    if meta["op"] not in ("add", "remove"):
        raise PackageError(f"{Path(path).name}: op {meta['op']!r}")
    if not meta["path"].startswith("library/") or ".." in meta["path"].split("/"):
        raise PackageError(f"{Path(path).name}: bad library path {meta['path']!r}")
    if meta["op"] == "add" and not {"library.md", "chunks.json", "vectors.f32"} <= set(got):
        raise PackageError(f"{Path(path).name}: add package without library.md, chunks.json or vectors.f32")
    return Package(meta, got, Path(path))


# ---------------------------------------------------------------- build

CATALOG_TABLES = ("files", "file_paths", "editions", "works", "edition_people", "work_people",
                  "people", "person_names", "series")


def catalog_rows(db: Path, book_id: str) -> dict[str, list[dict]]:
    """The catalog rows a book needs (its files, paths, edition, work, people, series)."""
    if not Path(db).exists():
        return {}
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    out: dict[str, list[dict]] = {}

    def q(table: str, where: str, vals: list) -> list[dict]:
        if not vals:
            return []
        ph = ",".join("?" * len(vals))
        try:
            rows = [dict(r) for r in c.execute(f"select * from {table} where {where} in ({ph})", vals)]
        except sqlite3.OperationalError:
            return []
        if rows:
            out.setdefault(table, []).extend(rows)
        return rows

    try:
        files = q("files", "book_id", [book_id])
        paths = q("file_paths", "sha256", [r["sha256"] for r in files])
        eds = q("editions", "edition_id", sorted({r["edition_id"] for r in paths if r.get("edition_id")}))
        works = q("works", "work_id", sorted({r["work_id"] for r in paths + eds if r.get("work_id")}))
        ep = q("edition_people", "edition_id", [r["edition_id"] for r in eds])
        wp = q("work_people", "work_id", [r["work_id"] for r in works])
        people = sorted({r["person_id"] for r in ep + wp if r.get("person_id")})
        q("people", "person_id", people)
        q("person_names", "person_id", people)
        q("series", "series_id", sorted({r["series_id"] for r in eds if r.get("series_id")}))
    finally:
        c.close()
    return out


def chunk_records(md_text: str) -> tuple[dict, list, list[str], list[str]]:
    import semsearch as S
    meta, chunks = S.chunk_lines(md_text.split("\n"))
    texts = [S.embed_text(meta, c) for c in chunks]
    return meta, chunks, texts, [S.text_hash(t) for t in texts]


def build(md: Path, out_dir: Path, *, path: str | None = None, book_json: Path | None = None,
          catalog: Path | None = None, reuse_db: Path | None = None, emb=None, key=None,
          version: str | None = None, batch: int = 16) -> Path:
    import numpy as np
    import semsearch as S
    md = Path(md)
    text = md.read_text(encoding="utf-8")
    meta, chunks, texts, hashes = chunk_records(text)
    book_id = meta.get("book_id")
    if not book_id:
        raise SystemExit(f"{md}: no book_id in the front matter")
    path = path or S.rel(md)
    if not path.startswith("library/"):
        raise SystemExit(f"{md}: give --path library/<folder>/<file>.md (got {path})")
    vecs: dict[int, bytes] = {}
    if reuse_db and Path(reuse_db).exists():             # vectors the index already has (same text)
        vecs |= S.vectors_by_hash(reuse_db, hashes)      # float32 table, else the .vecq fp16 copy (P8.31)
    todo = [i for i in range(len(texts)) if i not in vecs]
    got = S.cached_vectors([texts[i] for i in todo], S.LazyEmbedder.tag)
    vecs |= {todo[k]: v for k, v in got.items()}
    todo = [i for i in todo if i not in vecs]
    if emb is None:
        emb = S.LazyEmbedder("auto")
    t0 = time.perf_counter()
    if todo:
        m = emb.encode([texts[i] for i in todo], batch=batch)
        for k, i in enumerate(todo):
            vecs[i] = np.asarray(m[k], dtype=np.float32).tobytes()
    log(f"{book_id}: {len(chunks)} chunks, {len(todo)} embedded in {time.perf_counter() - t0:.1f} s, "
        f"{len(chunks) - len(todo)} reused")
    members = {
        "library.md": text.encode("utf-8"),
        "chunks.json": json.dumps([{"hash": h, "line_start": c.line_start, "line_end": c.line_end}
                                   for h, c in zip(hashes, chunks)]).encode(),
        "vectors.f32": b"".join(vecs[i] for i in range(len(chunks))),
    }
    if book_json and Path(book_json).exists():
        members["book.json"] = Path(book_json).read_bytes()
    pm = {"format": FORMAT, "op": "add", "book_id": book_id, "version": version or now_version(),
          "path": path, "model": emb.tag, "dtype": emb.dtype, "chunker": S.CHUNKER,
          "n_chunks": len(chunks), "min_app_version": MIN_APP,
          "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "built_on": os.environ.get("BIBLICA_BUILT_ON") or sys.platform,
          "catalog": catalog_rows(catalog, book_id) if catalog else {}}
    return write_package(pm, members, Path(out_dir), key or load_or_create_key())


def render_from_json(book_json: Path, lib: Path, catalog: Path | None = None,
                     vocab_dir: Path | None = None) -> list[tuple[Path, str]]:
    """Render a book's library markdown from its pipeline JSON (`<out>/books/<book_id>.json`)
    with the production renderer (tools/corpus/library.py, JsonInput), into `lib` (a temporary
    library folder). Needs the book's catalog rows (`catalog`, default build/catalog.sqlite)
    and the hyphen vocabulary (build/library/vocab). Returns (file, library path) per entry."""
    sys.path.insert(0, str(TOOLS / "corpus"))
    import _paths  # noqa: F401
    import library as LIB
    book_json = Path(book_json).resolve()
    bid = book_json.name.removesuffix(".json")
    lib = Path(lib).resolve()
    books = [b for b in LIB.load_catalog(db=Path(catalog) if catalog else LIB.CATALOG, lib=lib) if b.book_id == bid]
    if not books:
        raise SystemExit(f"bookpkg: book {bid} is not in the catalog")
    vocab = LIB.Vocab(Path(vocab_dir) if vocab_dir else LIB.VOCAB_DIR)
    out = []
    for b in books:
        st = LIB.render_book(b, {bid: book_json}, vocab, force=True, lib=lib)
        if st.get("error"):
            raise SystemExit(f"bookpkg: render failed for {bid}: {st['error']}")
        for e in b.entries:
            # the JSON's place on this machine is not data: write the Mac's form (no home path)
            t = e.out.read_text(encoding="utf-8")
            t = t.replace(f"source_json: {json.dumps(str(book_json))}",
                          f"source_json: {json.dumps(f'build/books/{bid}.json')}", 1)
            e.out.write_text(t, encoding="utf-8")
            out.append((e.out, "library/" + e.out.relative_to(lib).as_posix()))
    return out


def build_remove(book_id: str, path: str, out_dir: Path, key=None, version: str | None = None) -> Path:
    pm = {"format": FORMAT, "op": "remove", "book_id": book_id, "version": version or now_version(),
          "path": path, "min_app_version": MIN_APP,
          "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    return write_package(pm, {}, Path(out_dir), key or load_or_create_key())


def resign(path: Path, out_dir: Path, key=None) -> Path:
    """A package built where the data key is not (a Kaggle kernel signs with a throwaway key):
    members checked against the package's own list, then signed with the data key. Trusts the
    builder exactly as much as its OCR results are trusted."""
    pkg = read_package(path, check_sig=False)
    meta = {k: v for k, v in pkg.meta.items() if k not in ("signature", "files")}
    meta["resigned_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return write_package(meta, pkg.members, Path(out_dir), key or load_or_create_key())


# ---------------------------------------------------------------- apply

class PkgEmbedder:
    """Serves the package's vectors to semsearch.index_files; refuses a text it lacks."""

    def __init__(self, pkg: Package):
        self.pkg, self.tag, self.dtype, self.device = pkg, pkg.meta["model"], pkg.meta["dtype"], "package"
        self.by_hash = pkg.vectors()

    def encode(self, texts: list[str], batch: int = 8):
        import numpy as np
        import semsearch as S
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for i, t in enumerate(texts):
            v = self.by_hash.get(S.text_hash(t))
            if v is None:
                raise PackageError(f"{self.pkg.name()}: no vector for a chunk (chunker or text differs)")
            out[i] = np.frombuffer(v, dtype=np.float32)
        return out


def registry(root: Path) -> dict:
    try:
        r = json.loads((root / REGISTRY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        r = {}
    r.setdefault("format", 1)
    r.setdefault("books", {})
    return r


def index_meta(db: Path) -> dict:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return dict(c.execute("select k, v from meta"))
    finally:
        c.close()


def clone(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        subprocess.run(["cp", "-c", str(src), str(dst)], check=True)
    else:
        shutil.copy2(src, dst)


def collect(items: list[Path]) -> list[Path]:
    out = []
    for p in map(Path, items):
        if p.is_dir():
            out += sorted(f for f in p.glob("book-*.tar.zst") if not f.name.startswith("."))
        elif p.exists():
            out.append(p)
    return out


def book_chunks(con, book_id: str, path: str | None = None) -> int:
    """Chunks of a book (and of whatever book is at `path`), from the small `files` table:
    `chunks` has no index on book_id, so a count there reads the whole index, once per package."""
    return con.execute("select coalesce(sum(n_chunks), 0) from files where book_id = ? or path = ?",
                       (book_id, path)).fetchone()[0]


def plan(root: Path, files: list[Path], keys: list | None = None, app_version: str | None = None) -> dict:
    """Which packages to apply: verified, newest per book, newer than the registry's."""
    reg = registry(root)["books"]
    best: dict[str, Package] = {}
    refused, skipped, waiting = [], [], []
    for f in files:
        try:
            pkg = read_package(f, keys)
        except PackageError as e:
            refused.append({"file": f.name, "error": str(e)})
            continue
        if app_version and vt(app_version) < vt(pkg.meta.get("min_app_version") or "0"):
            waiting.append({"file": f.name, "needs_app": pkg.meta.get("min_app_version")})
            continue
        have = reg.get(pkg.book_id, {}).get("version")
        if have and have >= pkg.version:
            skipped.append(f.name)
            continue
        if pkg.book_id not in best or best[pkg.book_id].version < pkg.version:
            best[pkg.book_id] = pkg
    # a package without text must not replace a book that has some (this one, or another at its path)
    empty = [p for p in best.values() if p.meta["op"] == "add" and not p.meta.get("n_chunks")]
    if empty and (root / INDEX).exists():
        c = sqlite3.connect(f"file:{root / INDEX}?mode=ro", uri=True)
        try:
            for pkg in empty:
                if had := book_chunks(c, pkg.book_id, pkg.meta["path"]):
                    refused.append({"file": pkg.name(), "error": f"{pkg.name()}: no text in the package, the "
                                                                 f"index has {had} chunks for this book or file"})
                    del best[pkg.book_id]
        finally:
            c.close()
    # Two books for one library file: only one can be there, the other would vanish in silence.
    # The newest wins, also over later runs: the package folder keeps the older package, which
    # the registry does not know, so without `holds` the next run would put the old book back.
    holds: dict[str, tuple[str, str]] = {}
    for bid, r in reg.items():
        if r.get("op") == "add" and r.get("path"):
            holds[r["path"]] = max(holds.get(r["path"], ("", "")), (r.get("version") or "", bid))
    by_path: dict[str, Package] = {}
    for pkg in sorted((p for p in best.values() if p.meta["op"] == "add"), key=lambda p: (p.version, p.book_id)):
        path = pkg.meta["path"]
        ver, holder = holds.get(path, ("", pkg.book_id))
        if holder != pkg.book_id and ver >= pkg.version:
            refused.append({"file": pkg.name(), "error": f"{pkg.name()}: the newer book {holder} ({ver}) "
                                                         f"has the same file {path}"})
            del best[pkg.book_id]
            continue
        other = by_path.get(path)
        if other is not None:
            refused.append({"file": other.name(), "error": f"{other.name()}: {pkg.name()} brings another "
                                                           f"book for the same file {path}"})
            del best[other.book_id]
        by_path[path] = pkg
    todo = sorted(best.values(), key=lambda p: (p.version, p.book_id))
    return {"todo": todo, "refused": refused, "skipped": skipped, "waiting": waiting}


def _post(url: str, body: dict, timeout: float = 600) -> tuple[int | None, dict]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (OSError, ValueError):
        return None, {}


def _write_atomic(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp-{os.getpid()}")
    tmp.write_bytes(data)
    os.replace(tmp, p)


SHRINK_WARN = 0.5                   # a new version with fewer than this share of the old chunks is reported


def warn(out: dict, msg: str) -> None:
    out["warnings"].append(msg)
    print(f"bookpkg: WARNING: {msg}", file=sys.stderr, flush=True)


def merge(base: Path, stage: Path, todo: list[Package]) -> dict:
    """Merge the packages into a staged copy (`stage`, laid out like a data root) of `base`'s
    index, side files and catalog. Writes the new library and book files under `stage` too."""
    import index_update as IU
    import semsearch as S
    live = base / INDEX
    sdb = stage / INDEX
    for suf in ("",) + SIDE:
        f = live.with_name(live.stem + suf) if suf else live
        if f.exists():
            clone(f, sdb.with_name(sdb.stem + suf) if suf else sdb)
    if (base / CATALOG).exists():
        clone(base / CATALOG, stage / CATALOG)
    im = index_meta(sdb)
    con = S.connect(sdb)
    out = {"books": {}, "warnings": []}
    try:
        for pkg in todo:
            m = pkg.meta
            if m["op"] == "add":
                want = {"model": m["model"], "chunker": m["chunker"]}
                bad = {k: (im.get(k), v) for k, v in want.items() if im.get(k) != v}
                # fp32 vectors (a CPU build, e.g. the GitHub runner) go into an fp16-built index:
                # cosine to the fp16 vectors >= 0.99992 on 406 chunks (report/P8.md, P8.21)
                if m["dtype"] not in (im.get("dtype"), "fp32"):
                    bad["dtype"] = (im.get("dtype"), m["dtype"])
                if bad:
                    raise PackageError(f"{pkg.name()}: index built with {bad}")
            olds = [p for (p,) in con.execute("select path from files where book_id = ? and path != ?",
                                              (pkg.book_id, m["path"]))]
            had = book_chunks(con, pkg.book_id)
            # the book whose text is at this path now: a removal must not take another book's text
            holder = (con.execute("select book_id from files where path = ?", (m["path"],)).fetchone() or (None,))[0]
            other = holder if holder and holder != pkg.book_id else None
            dropped = S.drop_paths(con, olds + ([m["path"]] if m["op"] == "remove" and not other else []))
            rec = {"op": m["op"], "version": pkg.version, "path": m["path"], "moved_from": olds, **dropped}
            if other and m["op"] == "remove":
                rec["path_kept_for"] = other
                warn(out, f"{pkg.name()}: {m['path']} now holds book {other}; that file was kept")
            elif other:
                rec["replaced_book"] = other
                warn(out, f"{pkg.name()}: replaces book {other} at {m['path']}")
            if m["op"] == "add":
                md = stage / m["path"]
                _write_atomic(md, pkg.members["library.md"])
                _, _, _, hashes = chunk_records(pkg.members["library.md"].decode("utf-8"))
                if hashes != [h["hash"] for h in json.loads(pkg.members["chunks.json"])]:
                    raise PackageError(f"{pkg.name()}: chunks differ from this app's chunker {S.CHUNKER}")
                st = S.index_files(con, [md], PkgEmbedder(pkg), log=lambda s: None,
                                   rel_of=lambda p, r=m["path"]: r)
                rec |= {"chunks": st["chunks"], "embedded": st["embedded"], "reused": st["reused"]}
                if st["chunks"] < had * SHRINK_WARN:
                    warn(out, f"{pkg.name()}: the book had {had} chunks, now {st['chunks']}")
                if "book.json" in pkg.members:
                    _write_atomic(stage / "build" / "books" / f"{pkg.book_id}.json", pkg.members["book.json"])
            out["books"][pkg.book_id] = rec
        con.commit()
    finally:
        con.close()
    # side files: only the changed chunks (index_update), with the new library files readable
    old_env = os.environ.get("BIBLICA_DATA")
    os.environ["BIBLICA_DATA"] = str(stage)
    try:
        d = IU.diff(IU.chunk_rows(live), IU.chunk_rows(sdb))
        side = {}
        for name, fn in (("fts", lambda: IU.update_fts(live, sdb, d)),
                         ("refs", lambda: IU.update_refs(live, sdb, d, workers=2)),
                         ("vecq", lambda: IU.update_vecq(live, sdb))):
            try:
                side[name] = fn()
            except IU.NeedsRebuild as e:
                side[name] = {"needs_rebuild": str(e)}
                if name == "vecq" and sdb.with_name(sdb.stem + ".vecq.sqlite").exists():
                    side[name] = S.build_vecq(sdb, log=lambda s: None)
                elif name == "fts":
                    raise PackageError(f"FTS file needs a full rebuild: {e}") from None
                elif name == "refs":
                    raise PackageError(f"verse index needs a full rebuild: {e}") from None
        lm = base / LEMMA_MAP
        if sdb.with_name(sdb.stem + ".lemmas.sqlite").exists():
            try:
                import lemmas as LM
                side["lemmas"] = LM.build_corpus(sdb, lemma_db=lm if lm.exists() else None)
            except Exception as e:                       # noqa: BLE001 - the old lemma file stays usable
                side["lemmas"] = {"failed": f"{type(e).__name__}: {e}"}
        out["side"] = side
    finally:
        if old_env is None:
            os.environ.pop("BIBLICA_DATA", None)
        else:
            os.environ["BIBLICA_DATA"] = old_env
    if (stage / CATALOG).exists():
        out["catalog"] = upsert_catalog(stage / CATALOG, todo)
    out["counts"] = counts(sdb)
    return out


# Rows several books share. A package built off the Mac (Kaggle) knows an author or a work only
# from its own file name, so it must not replace what the catalog already holds (P5.16: 43 authors
# lost their full name and authority ids); it adds missing rows and fills empty fields.
SHARED_TABLES = ("works", "people", "person_names", "series")


def upsert_catalog(db: Path, todo: list[Package]) -> dict:
    c = sqlite3.connect(db)
    n = 0
    try:
        for pkg in todo:
            cat = pkg.meta.get("catalog") or {}
            # a work that already has its people keeps them (else one author joins under two ids)
            peopled = ({r["work_id"] for r in cat.get("work_people") or []
                        if c.execute("select 1 from work_people where work_id = ?", (r["work_id"],)).fetchone()}
                       if cat.get("work_people") else set())
            for table, rows in cat.items():
                if table not in CATALOG_TABLES or not rows:
                    continue
                if table == "work_people":
                    rows = [r for r in rows if r["work_id"] not in peopled]
                info = c.execute(f"pragma table_info({table})").fetchall()
                cols = [r[1] for r in info]
                pk = [r[1] for r in info if r[5]]
                for row in rows:
                    ks = [k for k in row if k in cols]
                    if table in SHARED_TABLES and pk:
                        fill = [k for k in ks if k not in pk]
                        on = (f"do update set {','.join(f'{k} = coalesce({k}, excluded.{k})' for k in fill)}"
                              if fill else "do nothing")
                        c.execute(f"insert into {table} ({','.join(ks)}) values ({','.join('?' * len(ks))}) "
                                  f"on conflict ({','.join(pk)}) {on}", [row[k] for k in ks])
                        n += 1
                        continue
                    c.execute(f"insert or replace into {table} ({','.join(ks)}) values ({','.join('?' * len(ks))})",
                              [row[k] for k in ks])
                    n += 1
        c.commit()
    finally:
        c.close()
    return {"rows": n}


def counts(db: Path) -> dict:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return {"chunks": c.execute("select count(*) from chunks").fetchone()[0],
                "files": c.execute("select count(*) from files").fetchone()[0]}
    finally:
        c.close()


def path_counts(db: Path) -> dict[str, int]:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return dict(c.execute("select path, count(*) from chunks group by path"))
    finally:
        c.close()


def check_stage(stage: Path, todo: list[Package], base: Path | None = None, res: dict | None = None) -> None:
    """Every added book is in the staged index with its chunk count, every removed book is gone,
    every other book kept its chunk count (against `base`, with `res` from `merge`), and the
    side files hold as many chunks as the index."""
    sdb = stage / INDEX
    if base is not None:
        recs = ((res or {}).get("books") or {}).values()
        touched = {p.meta["path"] for p in todo} | {p for rec in recs for p in rec.get("moved_from", [])}
        old, new = path_counts(base / INDEX), path_counts(sdb)
        off = [f"{p} {old.get(p, 0)} -> {new.get(p, 0)}" for p in sorted(set(old) | set(new))
               if p not in touched and old.get(p, 0) != new.get(p, 0)]
        if off:
            raise PackageError(f"{len(off)} books outside the packages changed their chunk count: "
                               + "; ".join(off[:5]))
    c = sqlite3.connect(f"file:{sdb}?mode=ro", uri=True)
    try:
        for pkg in todo:
            n = c.execute("select count(*) from chunks where path = ? and book_id = ?",
                          (pkg.meta["path"], pkg.book_id)).fetchone()[0]
            if pkg.meta["op"] == "add" and n != pkg.meta.get("n_chunks"):
                raise PackageError(f"{pkg.name()}: {n} chunks in the index, package has {pkg.meta.get('n_chunks')}")
            if pkg.meta["op"] == "remove" and n:
                raise PackageError(f"{pkg.name()}: {n} chunks still in the index")
    finally:
        c.close()
    n = counts(sdb)["chunks"]
    for name, suf, what in (("FTS file", ".fts5.sqlite", "chunks"), ("verse index", ".refs.sqlite", "chunks"),
                            ("vecq file", ".vecq.sqlite", "chunks"), ("vecq file", ".vecq.sqlite", "vectors")):
        side = sdb.with_name(sdb.stem + suf)
        if not side.exists():
            continue
        f = sqlite3.connect(f"file:{side}?mode=ro", uri=True)
        try:
            meta = {k: json.loads(v) for k, v in f.execute("select k, v from meta")}
        finally:
            f.close()
        if meta.get(what) != n:
            raise PackageError(f"{name} has {meta.get(what)} {what}, index {n} chunks")


def finish_files(target: Path, stage: Path, todo: list[Package], res: dict) -> None:
    """Library and book files of the packages into `target` (a data root); the library file of
    a book that moved to another path is removed."""
    for pkg in todo:
        m = pkg.meta
        for old in (res.get("books", {}).get(pkg.book_id) or {}).get("moved_from", []):
            with contextlib.suppress(FileNotFoundError):
                (target / old).unlink()
        for p in (m["path"], f"build/books/{pkg.book_id}.json"):
            s = stage / p
            t = target / p
            if m["op"] == "add" and s.exists():
                t.parent.mkdir(parents=True, exist_ok=True)
                with contextlib.suppress(FileNotFoundError):
                    t.unlink()                       # a hard link shared with the previous version
                os.replace(s, t)
            elif m["op"] == "remove":
                if p == m["path"] and (res.get("books", {}).get(pkg.book_id) or {}).get("path_kept_for"):
                    continue                         # another book's file by now
                with contextlib.suppress(FileNotFoundError):
                    t.unlink()


def write_index_md(root: Path) -> None:
    lib = root / "library"
    if not lib.is_dir():
        return
    try:
        import library as LIB
    except Exception:                                     # noqa: BLE001 - the INDEX.md is a nicety
        return
    idx = lib / "INDEX.md"
    with contextlib.suppress(FileNotFoundError):
        if idx.stat().st_nlink > 1:                      # do not write through a shared hard link
            data = idx.read_bytes()
            idx.unlink()
            idx.write_bytes(data)
    with contextlib.suppress(Exception):
        LIB.write_index(lib)


def update_registry(target: Path, base_reg: dict, todo: list[Package], res: dict) -> None:
    reg = dict(base_reg)
    books = dict(reg.get("books") or {})
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for pkg in todo:
        r = res["books"].get(pkg.book_id, {})
        books[pkg.book_id] = {"version": pkg.version, "op": pkg.meta["op"], "path": pkg.meta["path"],
                              "chunks": r.get("chunks", 0), "applied_at": at}
    reg["books"] = books
    p = target / REGISTRY
    with contextlib.suppress(FileNotFoundError):
        p.unlink()
    _write_atomic(p, json.dumps(reg, ensure_ascii=False, indent=1, sort_keys=True).encode())


def link_tree(src: Path, dst: Path, skip_top: set[str]) -> int:
    """Hard-link every file of `src` into `dst` (a new version folder), except top-level names
    in `skip_top`."""
    n = 0
    for dp, dns, fns in os.walk(src):
        rel = Path(dp).relative_to(src)
        if rel == Path("."):
            dns[:] = [d for d in dns if d not in skip_top]
        for fn in fns:
            s = Path(dp) / fn
            d = dst / rel / fn
            d.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(s, d)
            except OSError:
                shutil.copy2(s, d)
            n += 1
    return n


def apply(root: Path, items: list[Path], *, reload: str | None = None, keys: list | None = None,
          app_version: str | None = None, dry_run: bool = False) -> dict:
    root = Path(root).resolve()
    versioned = (root / "current.json").exists()
    if versioned:
        cur = json.loads((root / "current.json").read_text(encoding="utf-8"))
        base = root / cur["path"]
    else:
        cur, base = None, root
    if not (base / INDEX).exists():
        raise SystemExit(f"bookpkg: no index at {base / INDEX}")
    if (base / "build" / "index" / ".slice-swap.json").exists():     # tools/corpus/slice_ship.py was cut in the middle
        raise SystemExit("bookpkg: a slice swap is not finished; run `slice_ship.py --work <slice> swap --go` first")
    p = plan(base, collect(items), keys, app_version)
    res = {"root": str(root), "mode": "version" if versioned else "live",
           "apply": [x.name() for x in p["todo"]], "refused": p["refused"], "skipped": p["skipped"],
           "waiting": p["waiting"]}
    if not p["todo"] or dry_run:
        return res
    t0 = time.perf_counter()
    ts = time.strftime("%Y%m%d%H%M%S") + f"{time.time_ns() // 1000 % 1000000:06d}"
    stage = (root / "staging" / f"pkg-{ts}") if versioned else (root / "build" / "index" / f".pkg-stage-{ts}")
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    try:
        res |= merge(base, stage, p["todo"])
        check_stage(stage, p["todo"], base, res)
        base_reg = registry(base)
        if versioned:
            v = cur["data_version"]
            name = f"{v}+p{ts}"
            new = root / "versions" / name
            tmp = root / "versions" / f".{name}.tmp"
            if tmp.exists():
                shutil.rmtree(tmp)
            idx_names = {INDEX} | {INDEX.replace(".sqlite", suf) for suf in SIDE} | {CATALOG}
            link_tree(base, tmp, skip_top=set())
            for rel in idx_names:
                s = stage / rel
                if s.exists():
                    t = tmp / rel
                    with contextlib.suppress(FileNotFoundError):
                        t.unlink()
                    os.replace(s, t)
            finish_files(tmp, stage, p["todo"], res)
            write_index_md(tmp)
            update_registry(tmp, base_reg, p["todo"], res)
            os.replace(tmp, new)
            newcur = dict(cur) | {"path": f"versions/{name}", "packages_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                  "base_path": cur.get("base_path") or cur["path"]}
            if reload:
                code, body = _post(reload, {"data": str(new)})
                res["reload"] = {"code": code, **{k: body.get(k) for k in ("ok", "error", "books", "chunks", "reload_s")}}
                if code is not None and (code != 200 or not body.get("ok")):
                    shutil.rmtree(new, ignore_errors=True)
                    raise PackageError(f"server refused the new data ({code}): {body.get('error')}")
            _write_atomic(root / "current.json", json.dumps(newcur, indent=1).encode())
            res["version_dir"] = str(new)
            prune_pkg_versions(root, keep={name, cur["path"].split("/", 1)[1], newcur["base_path"].split("/", 1)[1]})
        else:
            prev = root / "build" / "index" / ".prev" / f"pkg-{ts}"
            prev.mkdir(parents=True, exist_ok=True)
            for rel in [INDEX, *(INDEX.replace(".sqlite", suf) for suf in SIDE), CATALOG]:
                s, t = stage / rel, root / rel
                if s.exists():
                    if t.exists():
                        os.link(t, prev / Path(rel).name)
                    os.replace(s, t)
            finish_files(root, stage, p["todo"], res)
            write_index_md(root)
            update_registry(root, base_reg, p["todo"], res)
            res["backup"] = str(prev)
            olds = sorted(d for d in prev.parent.iterdir() if d.name.startswith("pkg-") and not kept_copy(d.name))
            for d in olds[:-KEEP_PKG_VERSIONS]:
                shutil.rmtree(d, ignore_errors=True)
            if reload:
                code, body = _post(reload, {"reset": True})
                res["reload"] = {"code": code, **{k: body.get(k) for k in ("ok", "error", "books", "chunks", "reload_s")}}
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    res["seconds"] = round(time.perf_counter() - t0, 2)
    return res


# Copies of the index in `build/index/.prev` that no tool may delete (decision of 2026-12-25): the state
# before the rebuild. Copies named `rebuild-*` belong to tools/corpus/prune_prev.py.
PREV_KEPT = frozenset({"2026-12-25-senior-vie", "pkg-20261224180702001873"})


def kept_copy(name: str) -> bool:
    return name in PREV_KEPT or name.startswith("rebuild-")


def prune_pkg_versions(root: Path, keep: set[str]) -> list[str]:
    """Package version folders (`<v>+p<time>`) other than the kept ones, beyond the newest
    KEEP_PKG_VERSIONS, are removed; datasync owns the plain version folders."""
    vs = sorted((d for d in (root / "versions").iterdir() if d.is_dir() and "+p" in d.name),
                key=lambda d: d.name)
    gone = []
    for d in vs[:-KEEP_PKG_VERSIONS]:
        if d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
            gone.append(d.name)
    return gone


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen", help="create the data key once; write its public key into tools/release/")
    b = sub.add_parser("build")
    b.add_argument("md", nargs="+", type=Path)
    b.add_argument("--path", help="library path stored in the index (one md only)")
    b.add_argument("--book-json", type=Path, help="default: build/books/<book_id>.json when it exists")
    b.add_argument("--catalog", type=Path, default=ROOT / CATALOG)
    b.add_argument("--reuse-db", type=Path, help="take vectors this index already has for the same text")
    b.add_argument("--device", default="auto")
    b.add_argument("--batch", type=int, default=16)
    b.add_argument("--out", type=Path, default=ROOT / "build" / "packages")
    fj = sub.add_parser("from-json", help="render the library file from the pipeline JSON, then build (a worker without the Mac)")
    fj.add_argument("book_json", nargs="+", type=Path)
    fj.add_argument("--catalog", type=Path, default=ROOT / CATALOG)
    fj.add_argument("--vocab", type=Path, help="default build/library/vocab")
    fj.add_argument("--reuse-db", type=Path)
    fj.add_argument("--device", default="auto")
    fj.add_argument("--batch", type=int, default=16)
    fj.add_argument("--out", type=Path, default=ROOT / "build" / "packages")
    r = sub.add_parser("remove")
    r.add_argument("--book-id", required=True)
    r.add_argument("--path", required=True)
    r.add_argument("--out", type=Path, default=ROOT / "build" / "packages")
    rs = sub.add_parser("resign", help="sign packages built with a throwaway key (Kaggle) with the data key")
    rs.add_argument("pkg", nargs="+", type=Path)
    rs.add_argument("--out", type=Path, required=True)
    v = sub.add_parser("verify")
    v.add_argument("pkg", nargs="+", type=Path)
    a_ = sub.add_parser("apply")
    a_.add_argument("--data", type=Path, default=ROOT, help="data root (a PC's data folder with current.json, or the checkout)")
    a_.add_argument("pkg", nargs="+", type=Path, help="package files or folders of packages")
    a_.add_argument("--reload", help="POST /api/_reload here after the swap, e.g. http://127.0.0.1:8780/api/_reload")
    a_.add_argument("--app-version")
    a_.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("--data", type=Path, default=ROOT)
    a = ap.parse_args(argv)
    if a.cmd == "keygen":
        from cryptography.hazmat.primitives import serialization
        k = load_or_create_key()
        pem = k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        DATA_PUB.write_bytes(pem)
        print(json.dumps({"key": str(DATA_KEY), "public": str(DATA_PUB.relative_to(ROOT)),
                          "key_id": _publish().key_id(k.public_key())}))
        return 0
    if a.cmd == "build":
        import semsearch as S
        emb = S.LazyEmbedder(a.device)
        key = load_or_create_key()
        for md in a.md:
            bid = S.LS.front(md).get("book_id")
            bj = a.book_json or (ROOT / "build" / "books" / f"{bid}.json")
            out = build(md, a.out, path=a.path, book_json=bj, catalog=a.catalog, reuse_db=a.reuse_db,
                        emb=emb, key=key, batch=a.batch)
            print(json.dumps({"package": str(out), "bytes": out.stat().st_size}))
        return 0
    if a.cmd == "from-json":
        import tempfile
        import semsearch as S
        emb = S.LazyEmbedder(a.device)
        key = load_or_create_key()
        for bj in a.book_json:
            with tempfile.TemporaryDirectory() as t:
                for md, path in render_from_json(bj, Path(t) / "library", a.catalog, a.vocab):
                    out = build(md, a.out, path=path, book_json=bj, catalog=a.catalog, reuse_db=a.reuse_db,
                                emb=emb, key=key, batch=a.batch)
                    print(json.dumps({"package": str(out), "path": path, "bytes": out.stat().st_size}))
        return 0
    if a.cmd == "remove":
        print(json.dumps({"package": str(build_remove(a.book_id, a.path, a.out))}))
        return 0
    if a.cmd == "resign":
        key = load_or_create_key()
        for f in collect(a.pkg):
            print(json.dumps({"package": str(resign(f, a.out, key))}))
        return 0
    if a.cmd == "verify":
        bad = 0
        for f in collect(a.pkg):
            try:
                pkg = read_package(f)
                print(json.dumps({"ok": f.name, "op": pkg.meta["op"], "book_id": pkg.book_id,
                                  "chunks": pkg.meta.get("n_chunks"), "key_id": pkg.meta["signature"]["key_id"]}))
            except PackageError as e:
                bad += 1
                print(json.dumps({"refused": f.name, "error": str(e)}))
        return 1 if bad else 0
    if a.cmd == "apply":
        try:
            print(json.dumps(apply(a.data, a.pkg, reload=a.reload, app_version=a.app_version, dry_run=a.dry_run),
                             ensure_ascii=False))
        except PackageError as e:
            print(json.dumps({"error": str(e)}, ensure_ascii=False))
            return 2
        return 0
    if a.cmd == "status":
        root = Path(a.data)
        if (root / "current.json").exists():
            root = root / json.loads((root / "current.json").read_text(encoding="utf-8"))["path"]
        print(json.dumps(registry(root), ensure_ascii=False, indent=1))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
