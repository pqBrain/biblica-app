# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "cryptography>=42",
#   "zstandard>=0.22",
#   "pyobjc-framework-Cocoa>=10; sys_platform == 'darwin'",
# ]
# ///
"""Data shards on OneDrive (P8.5c, P8.2 reshaped; docs/publish.md).

The web server (P8.5a) reads one data root (`BIBLICA_DATA`): `library/`, `build/index/`
(semsearch.sqlite and its .fts5, .refs, .lemmas and .vecq side files), `build/catalog.sqlite`,
`build/open/verses.sqlite` (Bible texts), `build/open/lemmas.sqlite` (full lemma map),
`build/books/*.json` (page blocks for the Reader) and, through `HF_HUB_CACHE`, the bge-m3
embedder and the bge-reranker-v2-m3 reranker. `publish` cuts that tree into shards, signs a
manifest and writes only the changed shards to the owner's OneDrive; `sync` is the client side
(the Windows installer P8.5d and the updater P8.5e reuse it).

    uv run tools/publish.py publish [--notes-vi "…"] [--dry-run]   # snapshot, shards, upload, manifest
    uv run tools/publish.py status                                 # what is on OneDrive
    uv run tools/publish.py verify [SOURCE]                         # signature + every shard's sha256
    uv run tools/publish.py sync SOURCE TARGET [--reload URL]       # client: manifest -> TARGET/versions/<v>
    uv run tools/publish.py compare URL_A URL_B                     # 26 queries, answers must be identical
    uv run tools/publish.py pubkey                                  # print the public key (PEM)

Shards. Big SQLite files are cut into fixed-size pieces at fixed offsets: SQLite rewrites
pages in place, so a one-book index update (P5.7, `add_books`) changes few pieces of the 3.3 GB
main index (139 pages of 4 KiB in the P5.7 sandbox run). Piece sizes: 2 MiB for the main
index, 4 MiB for the corpus lemma table, 16 MiB for the other SQLite files, 64 MiB for model
weights. `library/` is packed into 64 deterministic tar buckets, by a hash of the file's path,
so a new book touches one bucket (plus `library/INDEX.md`'s).

Books on demand (P8.33, decision 0147). `build/books/*.json` (page blocks with bboxes, read only
by the Reader's overlay) is not in the shards: each file is one zstd object
`books/<sha[:2]>/<raw sha256>.json.zst` next to `shards/`, listed in the manifest's `books`
(path, size, sha256, obj, obj_size, obj_sha256, codec), so the signature covers it. `sync`
does not download them; the PC's server fetches a book the first time it is opened
(tools/webapp/lazy_books.py) into `TARGET/books/<raw sha256>.json.zst`, and `sync` prunes
that cache to the books of the new and the kept previous manifest. Such data needs app
>= LAZY_APP (required_app).
Every shard is zstd level 3 when that saves at least 5 %, else stored as is. Shard files are
content-addressed (`shards/<sha[:2]>/<raw sha256>.zst|.bin`): an unchanged piece keeps its
name, so "only changed shards" means "names not already in the folder".

Snapshot. The live files are APFS-cloned (`cp -c`, copy on write, no extra disk) into
`build/P8.5c/snapshot/<time>/` before anything is read; a file whose size, mtime or inode moves
during the clone is cloned again; a SQLite file with a non-empty `-wal` is copied with the
SQLite backup API instead; every SQLite file's page count must match its size. Nothing is ever
written into `build/index` or the live tree.

Manifest. `manifest.json` (format 1): `data_version` (YYYY.MM.DD.N), `min_app_version`,
`created_at`, `previous`, `notes_vi` (release notes in Vietnamese), `files` (every file of the
data root with size and sha256), `shards` (name, path, size, sha256, raw_size, raw_sha256,
codec, and where it unpacks: a piece of `target` at `offset`, or the `members` of a tar under
`target`), and `signature` (Ed25519 over the canonical JSON of the rest; `sign_obj`,
`verify_obj`). The private key is `~/.config/biblica/signing/ed25519.pem` (PKCS8, chmod 600,
shared with the app releases of P8.5b, created with O_EXCL when missing, never printed); the
public key is `tools/release/signing.pub.pem`.

Upload order on OneDrive (`<OneDrive>/<folder>/Biblica/data/`): new shards first (each written
to a temporary name, then renamed), then the old manifest is kept as `manifest.prev.json`, then
the new `manifest.json` is renamed into place. Shards referenced by neither manifest are then
removed from `shards/` (one generation back is kept for rollback). Nothing outside
`Biblica/data/` is touched (the source books and any archives next to it).

Sync. `sync SOURCE TARGET` (SOURCE: the synced folder, or an https base URL) reads the
manifest, checks the signature (and `min_app_version` with `--app-version`), plans which files
can be hard-linked from the current version, which pieces can be read from the current file
and which shards must be fetched; fetches them into `TARGET/staging/<v>/shards/` (sha256
checked, kept across runs: resumable), assembles `TARGET/staging/<v>/tree/` (every built file
sha256 checked; a state file makes a stopped run resume), renames the tree to
`TARGET/versions/<v>/`, then atomically replaces `TARGET/current.json` (and the POSIX symlink
`TARGET/current`). The previous version stays for rollback; older ones are removed. Point the
server at `TARGET/versions/<v>` (BIBLICA_DATA, or POST /api/_reload {"data": …} with
`--reload`) and `HF_HUB_CACHE` at `<that>/models/hub`.

Models (P8.34, decision 0148). The two models ship from `build/models/fp16/hub` (`fp16_hub`,
written by `tools/model_fp16.py convert`): the same revisions, config and tokenizer files as
upstream, the weights as one float16 `model.safetensors` checked against its sha256 pin
(`model_fp16.PINS`). The upstream float32 values are all exact in float16, so the weights the
apps compute with (they cast: fp16 on MPS, fp32 on the CPU) are bit-identical; every released app
loads the file, so no `min_app_version` is needed for it. A missing or wrong fp16 copy stops the
publish; `default_items(hub=…)` without `f16` ships that hub as is (tests).

Defaults chosen by Claude (2026-11-28, P8.5c; the owner may overturn them): the OneDrive folder
`<OneDrive>/<folder>/Biblica/data` (found by `default_dest`); piece sizes and 64 buckets as above; zstd level 3; `min_app_version`
0.0.0 (any app) until P8.5b tags releases; one generation kept back on both sides.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures as cf
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace as dc_replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
import oscompat as OSC  # noqa: E402

FORMAT = 1
MiB = 1 << 20
MAX_THREADS = 4
ZSTD_LEVEL = 3
ZSTD_KEEP = 0.95                    # keep the zstd form only when it is at most 95 % of the raw size
KEY_PATH = Path(os.environ.get("BIBLICA_SIGNING_KEY") or Path.home() / ".config" / "biblica" / "signing" / "ed25519.pem")
PUB_PATH = ROOT / "tools" / "release" / "signing.pub.pem"
SHARD_RE = re.compile(r"^[0-9a-f]{64}\.(zst|bin)$")
MODEL_SKIP = {"README.md", ".gitattributes"}

# (target path in the data root, piece size); files missing in the source are skipped with a note
FILES = (("build/index/semsearch.sqlite", 2 * MiB),
         ("build/index/semsearch.fts5.sqlite", 16 * MiB),
         ("build/index/semsearch.refs.sqlite", 16 * MiB),
         ("build/index/semsearch.lemmas.sqlite", 4 * MiB),
         ("build/index/semsearch.vecq.sqlite", 16 * MiB),      # P6.4c fast KNN (exact KNN without it)
         ("build/index/citations.sqlite", 16 * MiB),           # P7.1 citation graph (tool answers not_available without it)
         ("build/index/packages.json", 16 * MiB),              # P8.21 book packages this data holds (bookpkg.py)
         ("build/catalog.sqlite", 16 * MiB),
         ("build/open/verses.sqlite", 16 * MiB),
         ("build/open/lemmas.sqlite", 16 * MiB),
         ("data/names/ubkt-2025.tsv", 16 * MiB),             # P8.6 UBKT names (not in the public app repo, decision 0070)
         ("build/sources/onedrive_map.json", 16 * MiB),      # P5.11 Library sources view (private file list, decision 0097)
         ("build/sources/pipeline_feed.json", 16 * MiB),     # P4.40 live pipeline status: the progress feed's topic (never in git)
         ("build/sources/kaggle_batches.json", 16 * MiB))    # P8.32 the Kaggle batches' books by name (decision 0146)
TREES = (("library", 64),)
# P8.33 (decision 0147): trees published one file at a time, not in the release's shards. Each
# file is `books/<sha[:2]>/<raw sha256>.json.zst` next to `shards/`, listed (path, size, sha256,
# object, object size and sha256) in the signed manifest's `books`; the PC's server fetches one
# book the first time the Reader opens it (tools/webapp/lazy_books.py) and caches it by sha256.
LAZY_TREES = ("build/books",)
LAZY_DIR = "books"
LAZY_RE = re.compile(r"^[0-9a-f]{64}\.json\.zst$")
LAZY_APP = "0.1.44"                  # the first app whose server fetches lazy books (P8.33)
BOOK_CACHE = "books"                 # client: <target>/books/<raw sha256>.json.zst (lazy_books.py)
MODEL_PIECE = 64 * MiB


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def mb(n: int) -> str:
    return f"{n / 1e6:,.1f} MB"


# ---------------------------------------------------------------- signing

def _crypto():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    return serialization, Ed25519PrivateKey, Ed25519PublicKey


def load_or_create_key(path: Path = KEY_PATH):
    """The Ed25519 signing key (shared with P8.5b's releases). Created with O_EXCL and mode 600
    when missing; an existing key is reused, never overwritten. Never printed."""
    serialization, Priv, _ = _crypto()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(path.parent, 0o700)
        key = Priv.generate()
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:                 # another process (P8.5b) made it first: use theirs
            pass
        else:
            with os.fdopen(fd, "wb") as fh:
                fh.write(pem)
            log(f"new signing key at {path} (mode 600)")
    if not OSC.private_mode_ok(path):
        raise SystemExit(f"{path} is readable by others; chmod 600 it first")
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Priv):
        raise SystemExit(f"{path} is not an Ed25519 key")
    return key


def public_pem(key) -> bytes:
    serialization, _, _ = _crypto()
    return key.public_key().public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)


def load_public(pem: bytes):
    serialization, _, Pub = _crypto()
    k = serialization.load_pem_public_key(pem)
    if not isinstance(k, Pub):
        raise ValueError("not an Ed25519 public key")
    return k


def key_id(pub) -> str:
    serialization, _, _ = _crypto()
    raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


def canonical(obj: dict) -> bytes:
    body = {k: v for k, v in obj.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_obj(obj: dict, key) -> dict:
    sig = key.sign(canonical(obj))
    return {**{k: v for k, v in obj.items() if k != "signature"},
            "signature": {"alg": "ed25519", "key_id": key_id(key.public_key()),
                          "sig": base64.b64encode(sig).decode("ascii")}}


class BadSignature(Exception):
    pass


def verify_obj(obj: dict, pub) -> None:
    """Raises BadSignature unless `obj["signature"]` is a valid Ed25519 signature by `pub`."""
    from cryptography.exceptions import InvalidSignature
    s = obj.get("signature")
    if not isinstance(s, dict) or s.get("alg") != "ed25519":
        raise BadSignature("no ed25519 signature")
    if s.get("key_id") != key_id(pub):
        raise BadSignature(f"signed by key {s.get('key_id')}, expected {key_id(pub)}")
    try:
        pub.verify(base64.b64decode(s["sig"]), canonical(obj))
    except (InvalidSignature, ValueError, KeyError) as e:
        raise BadSignature(f"signature does not match the manifest ({type(e).__name__})") from None


def default_public():
    if PUB_PATH.exists():
        return load_public(PUB_PATH.read_bytes())
    if KEY_PATH.exists():                       # the publishing machine before the pem is committed
        return load_or_create_key().public_key()
    raise SystemExit(f"no public key: {PUB_PATH} (pass --pubkey)")


# ---------------------------------------------------------------- what to ship

@dataclass
class Item:
    target: str                  # posix path in the data root
    source: Path                 # where it is read from (a snapshot clone when publishing)
    kind: str = "file"           # file | tree | lazy (P8.33: one object per file, fetched on demand)
    piece: int = 16 * MiB        # file: piece size
    buckets: int = 64            # tree: number of tar buckets


# P8.5t: data formats an older app cannot read. Key: the `version` a side file records in its
# `meta` table; value: the first app release that reads it. A data release holding such a file
# gets min_app_version >= that app (the PC's updater then waits for the app before the data),
# and `publish --released-app X` refuses it when no released app reads it yet.
NEEDS_APP = {
    "fts5-fold-head-1": "0.1.12",          # P6.3d head column (decision 0079)
}


def sqlite_version(p: Path) -> str | None:
    """The `version` value in a SQLite file's `meta(k, v)` table (JSON or plain), else None."""
    import sqlite3
    try:
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        try:
            r = c.execute("select v from meta where k = 'version'").fetchone()
        finally:
            c.close()
    except sqlite3.Error:
        return None
    if not r:
        return None
    with contextlib.suppress(ValueError, TypeError):
        v = json.loads(r[0])
        return v if isinstance(v, str) else str(v)
    return str(r[0])


def required_app(items: list["Item"], table: dict | None = None) -> tuple[str, list[str]]:
    """(the oldest app version that reads every shipped file, why): "0.0.0" when any app does."""
    table = NEEDS_APP if table is None else table
    need, why = "0.0.0", []
    for it in items:
        if it.kind == "lazy":                       # P8.33: an older app expects these in the shards
            why.append(f"{it.target}/: fetched on demand, needs app >= {LAZY_APP}")
            if vtuple(LAZY_APP) > vtuple(need):
                need = LAZY_APP
            continue
        if it.kind != "file" or not it.target.endswith(".sqlite"):
            continue
        v = sqlite_version(it.source)
        app = table.get(v or "")
        if app:
            why.append(f"{it.target}: {v} needs app >= {app}")
            if vtuple(app) > vtuple(need):
                need = app
    return need, why


def main_checkout() -> Path:
    """The checkout holding the live data: ROOT, or (in a worktree without build/) the main one."""
    if (ROOT / "build" / "index").is_dir():
        return ROOT
    with contextlib.suppress(Exception):
        out = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--git-common-dir"],
                             capture_output=True, text=True, timeout=5, check=True).stdout.strip()
        cand = (ROOT / out).resolve().parent
        if (cand / "build" / "index").is_dir():
            return cand
    return ROOT


def work_dir() -> Path:
    """build/P8.5c of the checkout holding the data (snapshots, manifest copies, reports)."""
    v = os.environ.get("BIBLICA_PUBLISH_WORK")
    return Path(v) if v else main_checkout() / "build" / "P8.5c"


def hf_hub() -> Path:
    v = os.environ.get("HF_HUB_CACHE")
    if v:
        return Path(v)
    return Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"


def model_revs() -> list[tuple[str, str]]:
    """(repo, revision) of the embedder and reranker, read from tools/semsearch.py (no import:
    it pulls torch)."""
    src = (ROOT / "tools" / "semsearch.py").read_text(encoding="utf-8")
    g = lambda k: re.search(rf'^{k} = "([^"]+)"', src, re.M).group(1)  # noqa: E731
    return [(g("MODEL"), g("MODEL_REV")), (g("RERANK_MODEL"), g("RERANK_REV"))]


def fp16_hub() -> Path:
    """P8.34: the hub cache with the fp16 weights (tools/model_fp16.py convert)."""
    v = os.environ.get("BIBLICA_FP16_HUB")
    return Path(v) if v else main_checkout() / "build" / "models" / "fp16" / "hub"


def model_hub(hub: Path, f16: Path | None, repo: str, rev: str) -> Path:
    """P8.34 (decision 0148): the hub a model is shipped from. The fp16 copy when `f16` is given
    and it passes its sha256 pin; a missing or wrong copy stops the publish (the PC would else
    fetch 2.3 GB of fp32 weights again). `f16` None (a test, or `hub` passed explicitly): `hub`."""
    import model_fp16 as MF  # noqa: PLC0415  (no torch at import)
    if f16 is None or not (MF.snapshot(f16, repo, rev).is_dir() or MF.snapshot(hub, repo, rev).is_dir()):
        return hub                                      # no model here at all: noted as missing
    if (repo, rev) not in MF.PINS:
        raise SystemExit(f"{repo}@{rev[:8]} has no fp16 pin in tools/model_fp16.py: convert and pin it")
    bad = MF.check(f16, repo, rev)
    if bad:
        raise SystemExit(f"fp16 weights not ready: {bad}")
    return f16


def default_items(src: Path, hub: Path | None = None,
                  f16: Path | None = None) -> tuple[list[Item], list[str]]:
    items, notes = [], []
    for t, piece in FILES:
        p = src / t
        if p.is_file():
            items.append(Item(t, p, "file", piece))
        else:
            notes.append(f"missing {t}: not shipped")
    for t, n in TREES:
        p = src / t
        if p.is_dir():
            items.append(Item(t, p, "tree", buckets=n))
        else:
            notes.append(f"missing {t}/: not shipped")
    for t in LAZY_TREES:
        p = src / t
        if p.is_dir():
            items.append(Item(t, p, "lazy"))
        else:
            notes.append(f"missing {t}/: not shipped")
    if hub is None:
        hub, f16 = hf_hub(), (f16 or fp16_hub())
    for repo, rev in model_revs():
        snap = model_hub(hub, f16, repo, rev) / f"models--{repo.replace('/', '--')}" / "snapshots" / rev
        if not snap.is_dir():
            notes.append(f"missing model {repo}@{rev[:8]} in {hub}")
            continue
        for f in sorted(snap.rglob("*")):
            if f.is_file() and f.name not in MODEL_SKIP:
                rel = f.relative_to(snap).as_posix()
                t = f"models/hub/models--{repo.replace('/', '--')}/snapshots/{rev}/{rel}"
                items.append(Item(t, f.resolve(), "file", MODEL_PIECE))
    return items, notes


def tree_files(root: Path) -> list[tuple[str, Path]]:
    """Files of a tree (posix relative path, path), dot files and dot folders left out."""
    out = []
    for dp, dns, fns in os.walk(root, followlinks=True):
        dns[:] = sorted(d for d in dns if not d.startswith("."))
        for fn in sorted(fns):
            if fn.startswith("."):
                continue
            p = Path(dp) / fn
            out.append((p.relative_to(root).as_posix(), p))
    return out


def bucket_of(rel: str, n: int) -> int:
    return int(hashlib.sha1(rel.encode("utf-8")).hexdigest()[:8], 16) % n


# ---------------------------------------------------------------- snapshot

def _stat(p: Path) -> tuple:
    s = p.stat()
    return (s.st_size, s.st_mtime_ns, s.st_ino)


def clone_file(src: Path, dst: Path) -> None:
    """APFS clone on macOS (copy on write); a plain copy elsewhere."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        subprocess.run(["cp", "-c", str(src), str(dst)], check=True)
    else:
        shutil.copy2(src, dst)


def sqlite_ok(p: Path) -> str | None:
    """None when page_count * page_size == file size (a whole, not half-written, file)."""
    c = sqlite3.connect(OSC.ro_uri(p), uri=True)
    try:
        ps = c.execute("pragma page_size").fetchone()[0]
        pc = c.execute("pragma page_count").fetchone()[0]
    finally:
        c.close()
    size = p.stat().st_size
    return None if ps * pc == size else f"{p.name}: {pc} pages x {ps} != {size} bytes"


def snapshot(items: list[Item], snap: Path, tries: int = 3) -> list[Item]:
    """Clone every source into `snap`; returns the items reading from the clones."""
    out = []
    for it in items:
        dst = snap / it.target
        if it.kind == "file":
            src = it.source
            wal = src.with_name(src.name + "-wal")
            if src.suffix == ".sqlite" and wal.exists() and wal.stat().st_size > 0:
                dst.parent.mkdir(parents=True, exist_ok=True)
                s = sqlite3.connect(OSC.ro_uri(src), uri=True)
                d = sqlite3.connect(dst)
                with d:
                    s.backup(d)
                s.close(), d.close()
            else:
                for i in range(tries):
                    before = _stat(src)
                    clone_file(src, dst)
                    if _stat(src) == before and dst.stat().st_size == before[0]:
                        os.utime(dst, ns=(before[1], before[1]))
                        break
                    if i == tries - 1:
                        raise SystemExit(f"{src} keeps changing; snapshot stopped")
            if dst.suffix == ".sqlite":
                bad = sqlite_ok(dst)
                if bad:
                    raise SystemExit(f"snapshot not consistent: {bad}")
        else:
            before = {r: _stat(p) for r, p in tree_files(it.source)}
            dst.parent.mkdir(parents=True, exist_ok=True)
            if sys.platform == "darwin":
                subprocess.run(["cp", "-c", "-R", str(it.source), str(dst)], check=True)
            else:
                shutil.copytree(it.source, dst, symlinks=False)
            for _ in range(tries):
                after = {r: _stat(p) for r, p in tree_files(it.source)}
                moved = {r for r in set(before) | set(after) if before.get(r) != after.get(r)}
                if not moved:
                    break
                for r in moved:
                    p, q = it.source / r, dst / r
                    if r in after:
                        clone_file(p, q)
                    elif q.exists():
                        q.unlink()
                before = after
            else:
                raise SystemExit(f"{it.source} keeps changing; snapshot stopped")
            for r, (_, mt, _) in before.items():
                os.utime(dst / r, ns=(mt, mt))
        out.append(dc_replace(it, source=dst))
    return out


def check_items(items: list[Item]) -> list[str]:
    """What readers would miss in this data: library files the index does not know (never found
    by a search), index rows whose library file is not shipped (hits that cannot be opened),
    files the tree walk leaves out, and side files built for another state of the index. The
    publish goes on (a file added since the last indexing is normal) but says so loudly."""
    import libsearch as LS
    at = {it.target: it.source for it in items}
    lib, db = at.get("library"), at.get("build/index/semsearch.sqlite")
    if db is None or lib is None:
        return []

    def some(xs: list[str]) -> str:
        return "; ".join(xs[:5]) + (f"; and {len(xs) - 5} more" if len(xs) > 5 else "")

    out = []
    c = sqlite3.connect(OSC.ro_uri(db), uri=True)
    try:
        if not c.execute("select 1 from sqlite_master where name = 'chunks'").fetchone():
            return []
        rows = dict(c.execute("select path, count(*) from chunks group by path"))
        known = {LS.path_key(p) for (p,) in c.execute("select path from files")} | {LS.path_key(p) for p in rows}
        n, mx = c.execute("select count(*), coalesce(max(id), 0) from chunks").fetchone()
    finally:
        c.close()
    shipped = {LS.path_key(f"library/{r}"): r for r, _ in tree_files(lib)}
    books = {LS.path_key("library/" + f.relative_to(lib).as_posix()): f.relative_to(lib).as_posix()
             for f in LS.lib_files(lib)}
    if x := sorted(r for k, r in books.items() if k not in shipped):
        out.append(f"{len(x)} library files are not shipped (a name that starts with a dot): {some(x)}")
    if x := sorted(r for k, r in books.items() if k not in known):
        out.append(f"{len(x)} library files are not in the index (no search finds them): {some(x)}")
    if x := sorted(p for p in rows if LS.path_key(p) not in shipped):
        out.append(f"{len(x)} indexed books have no library file (their hits do not open): {some(x)}")
    for suf in ("fts5", "refs", "vecq"):
        side = at.get(f"build/index/semsearch.{suf}.sqlite")
        if side is None:
            continue
        c = sqlite3.connect(OSC.ro_uri(side), uri=True)
        try:
            m = {k: json.loads(v) for k, v in c.execute("select k, v from meta where k in ('chunks', 'max_id')")}
        except sqlite3.Error as e:
            out.append(f"{side.name} cannot be read ({e})")
            continue
        finally:
            c.close()
        if m != {"chunks": n, "max_id": mx}:
            out.append(f"{side.name} was built for another index ({m.get('chunks')} chunks, the index has {n})")
    return out


# ---------------------------------------------------------------- shards

@dataclass
class Shard:
    name: str
    kind: str                    # piece | tar
    target: str
    raw_size: int
    raw_sha256: str
    offset: int = 0              # piece
    members: list = field(default_factory=list)   # tar: posix paths under target
    src: Path | None = None      # piece: file to read; tar: tree root
    codec: str = ""
    size: int = 0
    sha256: str = ""
    path: str = ""

    def record(self) -> dict:
        r = {"name": self.name, "kind": self.kind, "target": self.target, "path": self.path,
             "size": self.size, "sha256": self.sha256, "codec": self.codec,
             "raw_size": self.raw_size, "raw_sha256": self.raw_sha256}
        if self.kind == "piece":
            r["offset"] = self.offset
        else:
            r["members"] = self.members
        return r


def tar_bytes(root: Path, members: list[str]) -> bytes:
    """A deterministic tar of `members` (sorted, mtime 0, uid 0, mode 644)."""
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for rel in members:
            data = (root / rel).read_bytes()
            ti = tarfile.TarInfo(rel)
            ti.size, ti.mtime, ti.mode, ti.uid, ti.gid, ti.uname, ti.gname = len(data), 0, 0o644, 0, 0, "", ""
            tf.addfile(ti, io.BytesIO(data))
    return bio.getvalue()


def scan_file(it: Item) -> tuple[dict, list[Shard]]:
    h = hashlib.sha256()
    shards = []
    off, i = 0, 0
    with open(it.source, "rb") as fh:
        while True:
            b = fh.read(it.piece)
            if not b and i:
                break
            h.update(b)
            shards.append(Shard(f"{it.target}#{i:04d}", "piece", it.target, len(b),
                                hashlib.sha256(b).hexdigest(), offset=off, src=it.source))
            off += len(b)
            i += 1
            if len(b) < it.piece:
                break
    return {"path": it.target, "size": off, "sha256": h.hexdigest(),
            "mtime_ns": it.source.stat().st_mtime_ns}, shards


def scan_tree(it: Item) -> tuple[list[dict], list[Shard]]:
    files, groups = [], {}
    for rel, p in tree_files(it.source):
        data = p.read_bytes()
        files.append({"path": f"{it.target}/{rel}", "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                      "mtime_ns": p.stat().st_mtime_ns})
        groups.setdefault(bucket_of(rel, it.buckets), []).append(rel)
    shards = []
    for b in sorted(groups):
        mem = sorted(groups[b])
        raw = tar_bytes(it.source, mem)
        shards.append(Shard(f"{it.target}@{b:03d}", "tar", it.target, len(raw),
                            hashlib.sha256(raw).hexdigest(), members=mem, src=it.source))
    return files, shards


def lazy_path(raw_sha: str) -> str:
    return f"{LAZY_DIR}/{raw_sha[:2]}/{raw_sha}.json.zst"


def scan_lazy(items: list[Item]) -> list[dict]:
    """P8.33: one record per file of the lazy trees (path, raw size and sha256, its object)."""
    out = []
    for it in items:
        for rel, p in tree_files(it.source):
            data = p.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            out.append({"path": f"{it.target}/{rel}", "size": len(data), "sha256": sha,
                        "obj": lazy_path(sha), "codec": "zstd", "src": p})
    out.sort(key=lambda r: r["path"])
    return out


def scan(items: list[Item], threads: int) -> tuple[list[dict], list[Shard]]:
    files, shards = [], []
    with cf.ThreadPoolExecutor(max_workers=threads) as ex:
        futs = [ex.submit(scan_file if it.kind == "file" else scan_tree, it) for it in items]
        for it, f in zip(items, futs):
            fl, sh = f.result()
            files += fl if isinstance(fl, list) else [fl]
            shards += sh
    files.sort(key=lambda r: r["path"])
    return files, shards


def shard_raw(s: Shard) -> bytes:
    if s.kind == "piece":
        with open(s.src, "rb") as fh:
            fh.seek(s.offset)
            b = fh.read(s.raw_size)
    else:
        b = tar_bytes(s.src, s.members)
    if hashlib.sha256(b).hexdigest() != s.raw_sha256:
        raise SystemExit(f"{s.name} changed between scan and write")
    return b


def encode(raw: bytes) -> tuple[str, bytes]:
    import zstandard
    z = zstandard.ZstdCompressor(level=ZSTD_LEVEL).compress(raw)
    return ("zstd", z) if len(z) <= ZSTD_KEEP * len(raw) else ("none", raw)


def decode(codec: str, data: bytes, raw_size: int) -> bytes:
    if codec == "none":
        return data
    if codec == "zstd":
        import zstandard
        return zstandard.ZstdDecompressor().decompress(data, max_output_size=raw_size)
    raise ValueError(f"unknown codec {codec}")


def shard_path(raw_sha: str, codec: str) -> str:
    return f"shards/{raw_sha[:2]}/{raw_sha}.{'zst' if codec == 'zstd' else 'bin'}"


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    OSC.replace(tmp, path)


# ---------------------------------------------------------------- publish

def read_manifest(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def next_version(prev: str | None, today: str | None = None) -> str:
    today = today or time.strftime("%Y.%m.%d")
    if prev and prev.startswith(today + "."):
        with contextlib.suppress(ValueError):
            return f"{today}.{int(prev.rsplit('.', 1)[1]) + 1}"
    return f"{today}.1"


def default_notes(man: dict, prev: dict | None, new_shards: int, new_bytes: int) -> str:
    books = sum(1 for f in man["files"] if f["path"].startswith("build/books/")) + len(man.get("books", []))
    lib = {f["path"] for f in man["files"] if f["path"].startswith("library/") and f["path"].endswith(".md")}
    old = {f["path"] for f in (prev or {}).get("files", []) if f["path"].startswith("library/")}
    added = sorted(p for p in lib - old if not p.endswith("INDEX.md"))
    gone = sorted(p for p in old - lib if p.endswith(".md") and not p.endswith("INDEX.md"))
    s = (f"Dữ liệu Biblica phiên bản {man['data_version']}: {len(lib)} tệp thư viện, {books} sách có trang "
         f"đọc, tổng {man['total_raw_size'] / 1e9:.1f} GB. ")
    if prev:
        s += (f"So với bản {prev.get('data_version')}: {new_shards} phần dữ liệu thay đổi "
              f"({new_bytes / 1e6:.0f} MB tải về).")
    else:
        s += "Bản đầu tiên: tải về toàn bộ."
    if added and prev:
        names = [Path(p).name.removesuffix(".md") for p in added[:12]]
        s += f" Sách mới ({len(added)}): " + "; ".join(names) + ("; …" if len(added) > 12 else "") + "."
    if gone and prev:
        s += f" Đã bỏ {len(gone)} tệp."
    return s


def onedrive_roots() -> list[Path]:
    """The OneDrive folders of this machine: macOS File Provider folders and the Windows roots."""
    roots: list[Path] = []
    base = Path.home() / "Library" / "CloudStorage"
    if base.is_dir():
        roots += sorted(p for p in base.glob("OneDrive-*") if p.is_dir() and "SharedLibraries" not in p.name)
    for k in ("OneDriveCommercial", "OneDrive"):
        if os.environ.get(k):
            roots.append(Path(os.environ[k]))
    roots += sorted(p for p in Path.home().glob("OneDrive*") if p.is_dir())
    out = []
    for r in roots:
        if r not in out:
            out.append(r)
    return out


def find_data_folders(max_depth: int = 3) -> list[Path]:
    """Existing `.../Biblica/data` folders holding a manifest, at most `max_depth` folder levels
    below a OneDrive root (names of the owner's folders are not written in this code)."""
    hits = []
    for root in onedrive_roots():
        stack = [(root, 0)]
        while stack:
            d, depth = stack.pop()
            if d.name == "data" and d.parent.name == "Biblica" and (d / "manifest.json").is_file():
                if all(d.resolve() != h.resolve() for h in hits):   # ~/OneDrive - X links to CloudStorage
                    hits.append(d)
                continue
            if depth >= max_depth + 2:
                continue
            try:
                subs = [s for s in d.iterdir() if s.is_dir() and not s.name.startswith(".")]
            except OSError:
                continue
            stack += [(s, depth + 1) for s in subs]
    return hits


def local_config() -> dict:
    """~/.config/biblica/publish.json (BIBLICA_PUBLISH_CONFIG moves it): local settings that
    the code does not carry, for example {"dest": "<the data folder>"}."""
    p = Path(os.environ.get("BIBLICA_PUBLISH_CONFIG") or Path.home() / ".config" / "biblica" / "publish.json")
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def default_dest() -> Path | None:
    """Where to publish: BIBLICA_PUBLISH_DEST, then `dest` in the local config, then the one
    existing `<OneDrive>/.../Biblica/data` with a manifest. Several or none: None (pass --dest)."""
    v = os.environ.get("BIBLICA_PUBLISH_DEST") or local_config().get("dest")
    if v:
        return Path(v).expanduser()
    hits = find_data_folders()
    return hits[0] if len(hits) == 1 else None


def prior_records(dest: Path) -> dict[str, dict]:
    """raw_sha256 -> shard record of the shards the current and previous manifests reference."""
    out = {}
    for n in ("manifest.prev.json", "manifest.json"):
        m = read_manifest(dest / n)
        for r in (m or {}).get("shards", []):
            out[r["raw_sha256"]] = r
    return out


def prior_book_records(dest: Path) -> dict[str, dict]:
    """raw sha256 -> book record of the lazy books the current and previous manifests list."""
    out = {}
    for n in ("manifest.prev.json", "manifest.json"):
        for r in (read_manifest(dest / n) or {}).get("books", []):
            out[r["sha256"]] = r
    return out


def build_and_upload(items: list[Item], dest: Path, key, *, notes_vi: str | None = None,
                     min_app_version: str = "0.0.0", threads: int = MAX_THREADS,
                     dry_run: bool = False, version: str | None = None) -> dict:
    """Scan, write new shards to `dest`, then the signed manifest (last, atomic); prune shards
    neither the new nor the previous manifest references. Returns a report."""
    threads = max(1, min(threads, MAX_THREADS))
    t0 = time.time()
    lazy_items = [it for it in items if it.kind == "lazy"]
    files, shards = scan([it for it in items if it.kind != "lazy"], threads)
    books = scan_lazy(lazy_items)
    t_scan = time.time() - t0
    prev = read_manifest(dest / "manifest.json")
    prior = prior_records(dest)
    prior_books = prior_book_records(dest)
    todo = []
    for s in shards:
        r = prior.get(s.raw_sha256)
        if r and (dest / r["path"]).is_file() and (dest / r["path"]).stat().st_size == r["size"]:
            s.codec, s.size, s.sha256, s.path = r["codec"], r["size"], r["sha256"], r["path"]
        else:
            todo.append(s)
    # one shard per distinct raw content (two identical pieces share a file)
    first: dict[str, Shard] = {}
    for s in todo:
        first.setdefault(s.raw_sha256, s)
    new_bytes = 0
    t1 = time.time()
    written: list[Path] = []
    if not dry_run:
        def put(s: Shard) -> Shard:
            codec, data = encode(shard_raw(s))
            s.codec, s.size, s.sha256, s.path = codec, len(data), hashlib.sha256(data).hexdigest(), shard_path(s.raw_sha256, codec)
            write_atomic(dest / s.path, data)
            return s
        with cf.ThreadPoolExecutor(max_workers=threads) as ex:
            done = list(ex.map(put, first.values()))
        for s in done:
            new_bytes += s.size
            written.append(dest / s.path)
        for s in todo:
            f = first[s.raw_sha256]
            s.codec, s.size, s.sha256, s.path = f.codec, f.size, f.sha256, f.path
    # P8.33: the lazy books, one zstd object each (an object already in the folder is reused)
    book_todo: dict[str, dict] = {}
    for b in books:
        r = prior_books.get(b["sha256"])
        if r and (dest / r["obj"]).is_file() and (dest / r["obj"]).stat().st_size == r["obj_size"]:
            b["obj_size"], b["obj_sha256"] = r["obj_size"], r["obj_sha256"]
        else:
            book_todo.setdefault(b["sha256"], b)
    new_book_bytes = 0
    if not dry_run and book_todo:
        import zstandard

        def put_book(b: dict) -> dict:
            raw = b["src"].read_bytes()
            if hashlib.sha256(raw).hexdigest() != b["sha256"]:
                raise SystemExit(f"{b['path']} changed between scan and write")
            z = zstandard.ZstdCompressor(level=ZSTD_LEVEL).compress(raw)
            write_atomic(dest / b["obj"], z)
            return {"obj_size": len(z), "obj_sha256": hashlib.sha256(z).hexdigest()}
        with cf.ThreadPoolExecutor(max_workers=threads) as ex:
            res = dict(zip(book_todo, ex.map(put_book, book_todo.values())))
        for sha, r in res.items():
            new_book_bytes += r["obj_size"]
            written.append(dest / lazy_path(sha))
        for b in books:
            if b["sha256"] in res:
                b.update(res[b["sha256"]])
    book_recs = [{k: b.get(k, 0) for k in ("path", "size", "sha256", "obj", "obj_size", "obj_sha256", "codec")}
                 for b in books]
    t_write = time.time() - t1
    v = version or next_version((prev or {}).get("data_version"))
    man = {"format": FORMAT, "kind": "biblica-data", "data_version": v,
           "min_app_version": min_app_version, "created_at": now_iso(),
           "previous": (prev or {}).get("data_version"),
           "total_raw_size": sum(f["size"] for f in files),
           "total_size": sum(r.size for r in {s.raw_sha256: s for s in shards}.values()),
           "files": files, "shards": [s.record() for s in shards]}
    if book_recs:
        man["books"] = book_recs
        man["books_raw_size"] = sum(b["size"] for b in book_recs)
        man["books_size"] = sum(b["obj_size"] for b in {b["sha256"]: b for b in book_recs}.values())
    auto = default_notes(man, prev, len(first) + len(book_todo),
                         new_bytes + new_book_bytes if not dry_run else
                         sum(s.raw_size for s in first.values()) + sum(b["size"] for b in book_todo.values()))
    man["notes_vi"] = (notes_vi.strip() + " " + auto) if notes_vi else auto
    rep = {"data_version": v, "previous": man["previous"], "files": len(files), "shards": len(shards),
           "distinct_shards": len({s.raw_sha256 for s in shards}), "new_shards": len(first),
           "new_raw_bytes": sum(s.raw_size for s in first.values()), "new_bytes": new_bytes,
           "total_raw_size": man["total_raw_size"], "total_size": man["total_size"],
           "scan_s": round(t_scan, 1), "write_s": round(t_write, 1), "dest": str(dest), "dry_run": dry_run,
           "changed": sorted({s.target for s in todo} | {b["path"].rsplit("/", 1)[0] for b in book_todo.values()}),
           "notes_vi": man["notes_vi"],
           "books": len(book_recs), "books_raw_size": man.get("books_raw_size", 0),
           "books_size": man.get("books_size", 0), "new_books": len(book_todo),
           "new_books_raw_bytes": sum(b["size"] for b in book_todo.values()),
           "new_books_bytes": new_book_bytes}
    # Nothing changed (same files with their sizes, hashes and mtimes, same shards, same minimum
    # app version, no new notes): keep the current manifest, so the PCs see no new data version.
    if (prev is not None and version is None and not notes_vi
            and prev.get("files") == man["files"] and prev.get("shards") == man["shards"]
            and prev.get("books") == man.get("books")
            and prev.get("min_app_version") == min_app_version):
        rep.update({"data_version": prev["data_version"], "previous": prev.get("previous"),
                    "unchanged": True, "notes_vi": prev.get("notes_vi")})
        return rep
    if dry_run:
        return rep
    signed = sign_obj(man, key)
    body = json.dumps(signed, ensure_ascii=False, indent=1).encode("utf-8")
    if prev is not None:
        write_atomic(dest / "manifest.prev.json", (dest / "manifest.json").read_bytes())
    write_atomic(dest / "manifest.json", body)
    written.append(dest / "manifest.json")
    rep["pruned"] = prune(dest)
    rep["written_paths"] = [str(p) for p in written]
    (work_dir() / "manifests").mkdir(parents=True, exist_ok=True)
    (work_dir() / "manifests" / f"{v}.json").write_bytes(body)
    return rep


def prune(dest: Path) -> dict:
    """Remove shard files under `dest/shards/` and lazy book objects under `dest/books/` (P8.33)
    that neither manifest references (and stale temporary files). Only content-addressed names
    inside those two folders are ever removed."""
    keep = set()
    for n in ("manifest.json", "manifest.prev.json"):
        m = read_manifest(dest / n) or {}
        for r in m.get("shards", []):
            keep.add(r["path"])
        for r in m.get("books", []):              # P8.33 lazy books
            keep.add(r["obj"])
    n, b = 0, 0
    for top, name_re in (("shards", SHARD_RE), (LAZY_DIR, LAZY_RE)):
        root = dest / top
        if not root.is_dir():
            continue
        for d in root.iterdir():
            if not (d.is_dir() and re.fullmatch(r"[0-9a-f]{2}", d.name)):
                continue
            for f in d.iterdir():
                rel = f"{top}/{d.name}/{f.name}"
                stale_tmp = f.name.startswith(".") and ".tmp-" in f.name and time.time() - f.stat().st_mtime > 86400
                if (name_re.match(f.name) and rel not in keep) or stale_tmp:
                    b += f.stat().st_size
                    f.unlink()
                    n += 1
    return {"files": n, "bytes": b}


def upload_state(paths: list[Path]) -> dict:
    """macOS File Provider state of files in the OneDrive folder: uploaded / pending / unknown."""
    try:
        from Foundation import NSURL
    except ImportError:
        return {"unknown": len(paths)}
    keys = ["NSURLUbiquitousItemIsUploadedKey", "NSURLUbiquitousItemUploadingErrorKey"]
    st = {"uploaded": 0, "pending": 0, "errors": 0}
    for p in paths:
        d, _ = NSURL.fileURLWithPath_(str(p)).resourceValuesForKeys_error_(keys, None)
        if d is None:
            st["pending"] += 1
        elif d.get(keys[1]) is not None:
            st["errors"] += 1
        elif d.get(keys[0]):
            st["uploaded"] += 1
        else:
            st["pending"] += 1
    return st


def wait_uploaded(paths: list[Path], timeout: float, every: float = 15.0) -> dict:
    t0 = time.time()
    while True:
        st = upload_state(paths)
        if st.get("unknown") or st["pending"] == 0 or time.time() - t0 > timeout:
            st["wait_s"] = round(time.time() - t0, 1)
            return st
        log(f"upload: {st['uploaded']}/{len(paths)} uploaded, {st['pending']} pending")
        time.sleep(every)


def cmd_needs_app(a) -> int:
    src = Path(a.src).expanduser() if a.src else main_checkout()
    items, _ = default_items(src)
    need, why = required_app([it for it in items if it.target.endswith(".sqlite") or it.kind == "lazy"])
    print(json.dumps({"min_app_version": need, "reasons": why}))
    return 0


def cmd_publish(a) -> int:
    with contextlib.suppress(OSError):
        os.nice(10)
    dest = Path(a.dest).expanduser() if a.dest else default_dest()
    if dest is None:
        raise SystemExit("no single <OneDrive>/.../Biblica/data with a manifest found: pass --dest, or set "
                         "BIBLICA_PUBLISH_DEST or \"dest\" in ~/.config/biblica/publish.json")
    src = Path(a.src).expanduser() if a.src else main_checkout()
    WORK = work_dir()
    WORK.mkdir(parents=True, exist_ok=True)
    lock = WORK / ".publish.lock"
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise SystemExit(f"another publish runs ({lock}); remove it if that is not true") from None
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    snap = WORK / "snapshot" / time.strftime("%Y%m%dT%H%M%S")
    try:
        disk0 = shutil.disk_usage(src).free
        key = load_or_create_key()
        items, notes = default_items(src)
        for n in notes:
            log(f"note: {n}")
        need, why = required_app(items)
        min_app = max(a.min_app_version, need, key=vtuple)
        for w in why:
            log(f"format: {w}")
        if a.released_app and vtuple(min_app) > vtuple(a.released_app):
            raise SystemExit(f"this data needs app >= {min_app} ({'; '.join(why) or '--min-app-version'}), "
                             f"but the newest released app is {a.released_app}: release the app first")
        t0 = time.time()
        log(f"snapshot of {src} into {snap} ({len(items)} items)")
        items = snapshot(items, snap)
        t_snap = time.time() - t0
        problems = check_items(items)
        for x in problems:
            log(f"WARNING: {x}")
        log(f"snapshot done in {t_snap:.1f} s; scanning and writing shards to {dest}")
        if not a.dry_run:
            dest.mkdir(parents=True, exist_ok=True)
        rep = build_and_upload(items, dest, key, notes_vi=a.notes_vi, min_app_version=min_app,
                               threads=a.threads, dry_run=a.dry_run)
        rep["snapshot_s"] = round(t_snap, 1)
        rep["min_app_version"], rep["min_app_reasons"] = min_app, why
        rep["notes"], rep["problems"] = notes, problems
        written = [Path(p) for p in rep.pop("written_paths", [])]
        if written and not a.no_wait and sys.platform == "darwin":
            log(f"waiting for OneDrive to upload {len(written)} new files")
            t1 = time.time()
            rep["upload"] = wait_uploaded(written, a.wait_timeout)
            rep["upload_s_after_write"] = round(time.time() - t1, 1)
            rep["upload_s_total"] = round(rep["write_s"] + rep["upload_s_after_write"], 1)
        rep["disk_free_before"] = disk0
        rep["disk_free_after"] = shutil.disk_usage(src).free
        out = WORK / f"publish-{rep['data_version']}{'-dry' if a.dry_run else ''}.json"
        out.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"{'dry run: ' if a.dry_run else ''}data {rep['data_version']}: {rep['files']} files, "
            f"{rep['shards']} shards, total {mb(rep['total_size'])} stored ({mb(rep['total_raw_size'])} raw); "
            f"new {rep['new_shards']} shards {mb(rep['new_bytes'] or rep['new_raw_bytes'])}; "
            f"{rep['books']} books on demand ({mb(rep['books_size'])} stored, {mb(rep['books_raw_size'])} raw; "
            f"new {rep['new_books']}, {mb(rep['new_books_bytes'] or rep['new_books_raw_bytes'])}); report {out}")
        print(rep["notes_vi"])
        return 0
    finally:
        lock.unlink(missing_ok=True)
        if not a.keep_snapshot:
            shutil.rmtree(snap, ignore_errors=True)


# ---------------------------------------------------------------- sync (client)

class Source:
    """A manifest and its shards: a folder (the synced OneDrive folder) or an http(s) base URL."""

    def __init__(self, loc: str):
        self.loc = loc
        self.url = loc.rstrip("/") if re.match(r"https?://", loc) else None
        self.dir = None if self.url else Path(loc).expanduser()

    def read(self, rel: str) -> bytes:
        if self.dir is not None:
            return (self.dir / rel).read_bytes()
        with urllib.request.urlopen(f"{self.url}/{rel}", timeout=60) as r:
            return r.read()

    def fetch(self, rel: str, dst: Path) -> int:
        """Copy or download `rel` into `dst` via `dst.part` (an http download resumes the
        part file with a Range request). Returns the bytes transferred."""
        part = dst.with_name(dst.name + ".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        if self.dir is not None:
            shutil.copyfile(self.dir / rel, part)
            n = part.stat().st_size
        else:
            have = part.stat().st_size if part.exists() else 0
            req = urllib.request.Request(f"{self.url}/{rel}", headers={"Range": f"bytes={have}-"} if have else {})
            with urllib.request.urlopen(req, timeout=120) as r:
                mode = "ab" if have and r.status == 206 else "wb"
                with open(part, mode) as fh:
                    n = 0
                    while chunk := r.read(MiB):
                        fh.write(chunk)
                        n += len(chunk)
        OSC.replace(part, dst)
        return n


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        while b := fh.read(8 * MiB):
            h.update(b)
    return h.hexdigest()


def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def current_info(target: Path) -> tuple[dict | None, Path | None, dict | None]:
    cur = read_manifest(target / "current.json")
    if not cur:
        return None, None, None
    d = target / cur["path"]
    return cur, d, read_manifest(d / "manifest.json")


def plan_sync(man: dict, cur_dir: Path | None, cur_man: dict | None) -> dict:
    """Which files are hard-linked from the current version, which pieces are read from the
    current file, which shards must be fetched."""
    old_files = {f["path"]: (f["size"], f["sha256"], f.get("mtime_ns")) for f in (cur_man or {}).get("files", [])}
    old_pieces = {(r["target"], r["offset"]): r["raw_sha256"]
                  for r in (cur_man or {}).get("shards", []) if r["kind"] == "piece"}
    link, build = [], []
    for f in man["files"]:
        p = cur_dir / f["path"] if cur_dir else None
        if p is not None and old_files.get(f["path"]) == (f["size"], f["sha256"], f.get("mtime_ns")) and p.is_file() \
                and p.stat().st_size == f["size"]:
            link.append(f["path"])
        else:
            build.append(f["path"])
    need_build = set(build)
    pieces: dict[str, list] = {}
    tar_for: dict[str, dict] = {}
    for r in man["shards"]:
        if r["kind"] == "piece":
            pieces.setdefault(r["target"], []).append(r)
        else:
            for m in r["members"]:
                tar_for[f"{r['target']}/{m}"] = r
    fetch: dict[str, dict] = {}
    from_old = 0
    for path in build:
        if path in pieces:
            oldf = cur_dir / path if cur_dir else None
            for r in pieces[path]:
                if oldf is not None and oldf.is_file() and old_pieces.get((path, r["offset"])) == r["raw_sha256"]:
                    from_old += 1
                else:
                    fetch[r["path"]] = r
        elif path in tar_for:
            r = tar_for[path]
            fetch[r["path"]] = r
        else:
            raise ValueError(f"manifest has no shard for {path}")
    for v in pieces.values():
        v.sort(key=lambda r: r["offset"])
    return {"link": link, "build": sorted(need_build), "fetch": fetch, "pieces": pieces,
            "tar_for": tar_for, "pieces_from_old": from_old}


def prune_book_cache(target: Path, manifests: list[dict]) -> int:
    """P8.33: the server caches lazy books in `target/books/<raw sha256>.json.zst` (one folder for
    every data version, so a book unchanged between releases is not fetched again). Remove the
    cached books that none of `manifests` (the new and the kept previous version) lists, and
    temporary files older than a day. Nothing else in that folder is touched."""
    d = target / BOOK_CACHE
    if not d.is_dir():
        return 0
    keep = {f"{r['sha256']}.json.zst" for m in manifests for r in m.get("books", [])}
    n = 0
    for f in d.iterdir():
        try:
            stale_tmp = ".tmp-" in f.name and time.time() - f.stat().st_mtime > 86400
            if (LAZY_RE.match(f.name) and f.name not in keep) or stale_tmp:
                f.unlink()
                n += 1
        except OSError:                 # held open by the server (Windows): next sync
            continue
    return n


def _state_save(p: Path, st: dict) -> None:
    write_atomic(p, json.dumps(st).encode("utf-8"))


def sync(source: str, target: Path, pub=None, *, app_version: str | None = None,
         reload_url: str | None = None, threads: int = MAX_THREADS, stop_after: str | None = None) -> dict:
    """Bring TARGET to the manifest's version (see the module doc). `stop_after` ("fetch",
    "build") stops halfway, for the resume tests."""
    t0 = time.time()
    src = Source(source)
    raw_man = src.read("manifest.json")
    man = json.loads(raw_man)
    verify_obj(man, pub or default_public())
    if man.get("format") != FORMAT or man.get("kind") != "biblica-data":
        raise SystemExit(f"unknown manifest format {man.get('format')} / {man.get('kind')}")
    v = man["data_version"]
    if not re.fullmatch(r"[0-9A-Za-z._-]+", v):
        raise SystemExit(f"bad data_version {v!r}")
    if app_version and vtuple(app_version) < vtuple(man.get("min_app_version", "0")):
        raise SystemExit(f"data {v} needs app >= {man['min_app_version']} (this app: {app_version})")
    target.mkdir(parents=True, exist_ok=True)
    cur, cur_dir, cur_man = current_info(target)
    if cur and cur.get("data_version") == v and cur_dir and cur_dir.is_dir():
        return {"data_version": v, "up_to_date": True, "fetched_shards": 0, "fetched_bytes": 0,
                "path": str(cur_dir), "s": round(time.time() - t0, 2)}
    stage = target / "staging" / v
    for d in (target / "staging").glob("*"):          # a stopped sync of an older manifest
        if d.name != v:
            shutil.rmtree(d, ignore_errors=True)
    sdir, tree = stage / "shards", stage / "tree"
    stp = stage / "state.json"
    st = read_manifest(stp) or {"done": []}
    if st.get("manifest_sha256") not in (None, hashlib.sha256(raw_man).hexdigest()):
        shutil.rmtree(tree, ignore_errors=True)       # same version string, other content: start over
        st = {"done": []}
    st["manifest_sha256"] = hashlib.sha256(raw_man).hexdigest()
    plan = plan_sync(man, cur_dir, cur_man)
    # fetch
    fetched, fbytes, kept = 0, 0, 0
    threads = max(1, min(threads, MAX_THREADS))

    def get(r: dict) -> tuple[int, int]:
        dst = sdir / Path(r["path"]).name
        if dst.is_file() and dst.stat().st_size == r["size"] and sha256_file(dst) == r["sha256"]:
            return 0, 0
        n = src.fetch(r["path"], dst)
        if sha256_file(dst) != r["sha256"]:
            dst.unlink()
            raise SystemExit(f"shard {r['name']} ({r['path']}): sha256 mismatch after download")
        return 1, n
    with cf.ThreadPoolExecutor(max_workers=threads) as ex:
        for a, n in ex.map(get, plan["fetch"].values()):
            fetched += a
            fbytes += n
            kept += 1 - a
    t_fetch = time.time() - t0
    if stop_after == "fetch":
        return {"stopped": "fetch", "fetched_shards": fetched}
    # build the tree
    files = {f["path"]: f for f in man["files"]}
    done = set(st["done"])
    tree.mkdir(parents=True, exist_ok=True)

    def shard_bytes(r: dict) -> bytes:
        b = decode(r["codec"], (sdir / Path(r["path"]).name).read_bytes(), r["raw_size"])
        if hashlib.sha256(b).hexdigest() != r["raw_sha256"]:
            raise SystemExit(f"shard {r['name']}: content sha256 mismatch")
        return b

    def finish(path: str, part: Path, sha: str) -> None:
        f = files[path]
        if sha != f["sha256"] or part.stat().st_size != f["size"]:
            part.unlink(missing_ok=True)
            raise SystemExit(f"{path}: sha256 mismatch after assembly")
        if f.get("mtime_ns"):        # the server's staleness checks compare mtimes (lemmas vs FTS5)
            os.utime(part, ns=(f["mtime_ns"], f["mtime_ns"]))
        OSC.replace(part, tree / path)

    linked = 0
    for path in plan["link"]:
        if path in done:
            continue
        dst = tree / path
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.unlink(missing_ok=True)
        try:
            os.link(cur_dir / path, dst)
        except OSError:
            shutil.copy2(cur_dir / path, dst)
        linked += 1
        done.add(path)
    st["done"] = sorted(done)
    _state_save(stp, st)
    tars: dict[str, list[str]] = {}
    for path in plan["build"]:
        if path in done:
            continue
        if path in plan["pieces"]:
            part = (tree / path).with_name((tree / path).name + ".part")
            part.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            oldf = open(cur_dir / path, "rb") if cur_dir and (cur_dir / path).is_file() else None
            try:
                with open(part, "wb") as out:
                    for r in plan["pieces"][path]:
                        if r["path"] in plan["fetch"]:
                            b = shard_bytes(r)
                        else:
                            oldf.seek(r["offset"])
                            b = oldf.read(r["raw_size"])
                            if hashlib.sha256(b).hexdigest() != r["raw_sha256"]:
                                raise SystemExit(f"{path}: the current file differs at {r['offset']}; "
                                                 f"delete {target / 'current.json'} for a full sync")
                        h.update(b)
                        out.write(b)
            finally:
                if oldf:
                    oldf.close()
            finish(path, part, h.hexdigest())
            done.add(path)
            st["done"] = sorted(done)
            _state_save(stp, st)
        else:
            tars.setdefault(plan["tar_for"][path]["path"], []).append(path)
    for spath, paths in tars.items():
        r = plan["fetch"][spath]
        with tarfile.open(fileobj=io.BytesIO(shard_bytes(r)), mode="r:") as tf:
            for path in paths:
                rel = path[len(r["target"]) + 1:]
                data = tf.extractfile(tf.getmember(rel)).read()
                part = (tree / path).with_name((tree / path).name + ".part")
                part.parent.mkdir(parents=True, exist_ok=True)
                part.write_bytes(data)
                finish(path, part, hashlib.sha256(data).hexdigest())
                done.add(path)
        st["done"] = sorted(done)
        _state_save(stp, st)
    if stop_after == "build":
        return {"stopped": "build", "fetched_shards": fetched}
    missing = [p for p in files if p not in done]
    if missing:
        raise SystemExit(f"{len(missing)} files not built, e.g. {missing[:3]}")
    write_atomic(tree / "manifest.json", raw_man)
    t_build = time.time() - t0 - t_fetch
    # swap
    vdir = target / "versions" / v
    vdir.parent.mkdir(parents=True, exist_ok=True)
    if vdir.exists():
        shutil.rmtree(vdir)
    os.replace(tree, vdir)
    newcur = {"data_version": v, "path": f"versions/{v}", "updated_at": now_iso(),
              "previous": ({"data_version": cur["data_version"], "path": cur["path"]} if cur else None)}
    write_atomic(target / "current.json", json.dumps(newcur, indent=1).encode("utf-8"))
    if os.name != "nt":
        tmp = target / f".current.tmp-{os.getpid()}"
        tmp.unlink(missing_ok=True)
        os.symlink(f"versions/{v}", tmp)
        os.replace(tmp, target / "current")
    keep = {v} | ({cur["path"].split("/", 1)[1]} if cur else set())
    removed = []
    for d in (target / "versions").iterdir():
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
            removed.append(d.name)
    shutil.rmtree(stage, ignore_errors=True)
    books_pruned = prune_book_cache(target, [man, cur_man or {}])
    rep = {"data_version": v, "previous": cur.get("data_version") if cur else None, "path": str(vdir),
           "files": len(files), "linked_files": linked, "built_files": len(plan["build"]),
           "shards": len(man["shards"]), "fetched_shards": fetched, "fetched_bytes": fbytes,
           "shards_already_staged": kept, "pieces_from_old": plan["pieces_from_old"],
           "fetch_s": round(t_fetch, 1), "build_s": round(t_build, 1), "s": round(time.time() - t0, 1),
           "removed_versions": removed, "books": len(man.get("books", [])), "books_cache_pruned": books_pruned}
    if reload_url:
        req = urllib.request.Request(reload_url, data=json.dumps({"data": str(vdir)}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                rep["reload"] = {"status": r.status, "body": json.loads(r.read() or b"{}")}
        except urllib.error.HTTPError as e:
            rep["reload"] = {"status": e.code, "body": e.read().decode("utf-8", "replace")[:500]}
    with open(target / "sync-log.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": now_iso(), **{k: rep[k] for k in rep if k != "reload"}}) + "\n")
    return rep


def cmd_sync(a) -> int:
    with contextlib.suppress(OSError):
        os.nice(10)
    pub = load_public(Path(a.pubkey).read_bytes()) if a.pubkey else None
    rep = sync(a.source, Path(a.target).expanduser(), pub, app_version=a.app_version,
               reload_url=a.reload, threads=a.threads)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return 0


def cmd_verify(a) -> int:
    src = Source(a.source or str(default_dest()))
    man = json.loads(src.read("manifest.json"))
    pub = load_public(Path(a.pubkey).read_bytes()) if a.pubkey else default_public()
    verify_obj(man, pub)
    log(f"signature ok: data {man['data_version']}, {len(man['shards'])} shards")
    bad = 0
    if not a.signature_only:
        seen = set()
        for r in man["shards"]:
            if r["path"] in seen:
                continue
            seen.add(r["path"])
            data = src.read(r["path"])
            if len(data) != r["size"] or hashlib.sha256(data).hexdigest() != r["sha256"]:
                log(f"BAD {r['name']} {r['path']}")
                bad += 1
        log(f"{len(seen)} shard files checked, {bad} bad")
        nb = 0
        for r in man.get("books", []):            # P8.33 lazy books
            if r["obj"] in seen:
                continue
            seen.add(r["obj"])
            nb += 1
            data = src.read(r["obj"])
            if len(data) != r["obj_size"] or hashlib.sha256(data).hexdigest() != r["obj_sha256"]:
                log(f"BAD {r['path']} {r['obj']}")
                bad += 1
        if nb:
            log(f"{nb} book objects checked, {bad} bad in all")
    return 1 if bad else 0


def cmd_status(a) -> int:
    dest = Path(a.dest).expanduser() if a.dest else default_dest()
    m = read_manifest(dest / "manifest.json") if dest else None
    if not m:
        print(f"no manifest in {dest}")
        return 1
    p = read_manifest(dest / "manifest.prev.json")
    paths = sorted({dest / r["path"] for r in m["shards"]}) + [dest / "manifest.json"]
    print(json.dumps({"dest": str(dest), "data_version": m["data_version"], "created_at": m["created_at"],
                      "previous": (p or {}).get("data_version"), "files": len(m["files"]),
                      "shards": len(m["shards"]), "total_size": m["total_size"],
                      "total_raw_size": m["total_raw_size"], "notes_vi": m.get("notes_vi"),
                      "upload": upload_state(paths) if sys.platform == "darwin" else None},
                     ensure_ascii=False, indent=1))
    return 0


def cmd_pubkey(a) -> int:
    pem = public_pem(load_or_create_key())
    if a.write:
        if PUB_PATH.exists() and PUB_PATH.read_bytes() != pem:
            raise SystemExit(f"{PUB_PATH} holds another key; not overwritten")
        PUB_PATH.parent.mkdir(parents=True, exist_ok=True)
        PUB_PATH.write_bytes(pem)
        log(f"public key written to {PUB_PATH}")
    sys.stdout.write(pem.decode())
    return 0


# ---------------------------------------------------------------- compare two servers

COMPARE_QUERIES = [
    # references
    {"q": "Mc 1,16"}, {"q": "Mt 2, 13"}, {"q": "Mk 1:16-20"}, {"q": "Matteo 5,3"},
    {"q": "Mt 16,18", "gospel": "Matthew"}, {"q": "Marc 10, 45"},
    # text (several languages, modes)
    {"q": "the messianic secret", "mode": "rerank"}, {"q": "il segreto messianico"}, {"q": "la parabole du semeur"},
    {"q": "Bài giảng trên núi"}, {"q": "parable", "mode": "rg"},
    {"q": "baptism of Jesus by John", "mode": "semantic"}, {"q": "Son of Man", "lang": "it"},
    # Greek
    {"q": "μετανοεῖτε"}, {"q": "βασιλεία τοῦ θεοῦ"}, {"q": "λόγος", "mode": "rg"}, {"q": "εὐαγγέλιον"},
    # Hebrew
    {"q": "שָׁלוֹם"}, {"q": "תורה"}, {"q": "עִמָּנוּאֵל"},
    # author and year filters
    {"q": "Mc 1,16", "author": "Gnilka"}, {"q": "parables", "author": "Marcus"},
    {"q": "Mt 5,3", "author": "Luz"}, {"q": "passion narrative", "year_from": "1990", "year_to": "2010"},
    {"q": "Peter's confession", "genre": "patristic"}, {"q": "Mt 1,23", "k": "40"}, {"q": "Mc 4,3", "author": "Gundry"},
]
VOLATILE = re.compile(r"(^|_)(ms|s|took|elapsed|timing|timings|time|t|generation|reload|cache|cached|"
                      r"loading|wall)($|_)|_ms$|_s$")


def strip_volatile(x):
    if isinstance(x, dict):
        return {k: strip_volatile(v) for k, v in x.items() if not VOLATILE.search(k)}
    if isinstance(x, list):
        return [strip_volatile(v) for v in x]
    return x


def compare(a_url: str, b_url: str, queries: list[dict] | None = None) -> dict:
    from urllib.parse import urlencode
    res = []
    for q in queries or COMPARE_QUERIES:
        out = []
        for base in (a_url, b_url):
            u = f"{base.rstrip('/')}/api/search?{urlencode(q)}"
            for _ in range(30):
                try:
                    with urllib.request.urlopen(u, timeout=300) as r:
                        d = json.loads(r.read())
                except urllib.error.HTTPError as e:      # an error answer is compared too
                    d = {"http": e.code, "error": e.read().decode("utf-8", "replace")[:500]}
                if d.get("status") != "loading":
                    break
                time.sleep(2)
            out.append(d)
        sa, sb = (json.dumps(strip_volatile(d), sort_keys=True, ensure_ascii=False) for d in out)
        hits = len(out[0].get("results") or out[0].get("hits") or [])
        res.append({"q": q, "same": sa == sb, "hits": hits, "error": out[0].get("error")})
    return {"queries": len(res), "identical": sum(r["same"] for r in res), "results": res}


def cmd_compare(a) -> int:
    r = compare(a.a, a.b)
    for x in r["results"]:
        print(f"{'same' if x['same'] else 'DIFF'} hits={x['hits']:>3} {json.dumps(x['q'], ensure_ascii=False)}"
              + (f" error={x['error']}" if x["error"] else ""))
    print(f"{r['identical']}/{r['queries']} identical")
    if a.out:
        Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if r["identical"] == r["queries"] else 1


def main(argv: list[str] | None = None) -> int:
    OSC.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("publish", help="snapshot, shards, upload the changed ones, signed manifest last")
    p.add_argument("--src", help="data root to publish (default: the checkout holding build/index)")
    p.add_argument("--dest", help="folder to publish into (default: BIBLICA_PUBLISH_DEST, `dest` in "
                   "~/.config/biblica/publish.json, else the one <OneDrive>/.../Biblica/data with a manifest)")
    p.add_argument("--notes-vi", help="release notes in Vietnamese (prepended to the generated summary)")
    p.add_argument("--min-app-version", default="0.0.0",
                   help="lowest app that may take this data (raised to what the files need, NEEDS_APP)")
    p.add_argument("--released-app", metavar="X.Y.Z",
                   help="newest app release (or the one this ship releases): refuse data it cannot read")
    p.add_argument("--threads", type=int, default=MAX_THREADS, help=f"hash/compress threads (max {MAX_THREADS})")
    p.add_argument("--dry-run", action="store_true", help="snapshot and scan; write nothing")
    p.add_argument("--no-wait", action="store_true", help="do not wait for OneDrive to finish uploading")
    p.add_argument("--wait-timeout", type=float, default=6 * 3600)
    p.add_argument("--keep-snapshot", action="store_true")
    p.set_defaults(fn=cmd_publish)
    p = sub.add_parser("needs-app", help="the oldest app that reads the data as it is now (JSON)")
    p.add_argument("--src", help="data root (default: the checkout holding build/index)")
    p.set_defaults(fn=cmd_needs_app)
    p = sub.add_parser("sync", help="client: bring TARGET to the manifest's data version")
    p.add_argument("source", help="folder (synced OneDrive) or https base URL holding manifest.json")
    p.add_argument("target", help="local data folder (versions/, current.json, staging/)")
    p.add_argument("--pubkey", help=f"public key PEM (default {PUB_PATH.relative_to(ROOT)})")
    p.add_argument("--app-version", help="refuse data whose min_app_version is newer")
    p.add_argument("--reload", metavar="URL", help="POST /api/_reload {data: new folder} to this URL after the swap")
    p.add_argument("--threads", type=int, default=MAX_THREADS)
    p.set_defaults(fn=cmd_sync)
    p = sub.add_parser("verify", help="check the signature and every shard's sha256")
    p.add_argument("source", nargs="?")
    p.add_argument("--pubkey")
    p.add_argument("--signature-only", action="store_true")
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("status", help="what is published")
    p.add_argument("--dest")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("pubkey", help="print the public key; --write puts it in tools/release/")
    p.add_argument("--write", action="store_true")
    p.set_defaults(fn=cmd_pubkey)
    p = sub.add_parser("compare", help="run the query set on two servers; answers must be identical")
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_compare)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
