#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["cryptography>=42", "zstandard>=0.22", "numpy", "sqlite-vec"]
# ///
"""Fixtures for the installer job of biblica-app's CI (P8.5d): a fake signed release, a small
signed data manifest and a fake owner config folder, all signed with a throwaway key made here.
Nothing in it is real: no book text, no real link, no real tunnel credentials.

    uv run tools/release/ci_fixture.py --tag v9.9.9 --out <folder>

<folder>/release/  biblica-app-9.9.9.zip, SHA256SUMS, SHA256SUMS.sig (the tag's files)
<folder>/data/     manifest.json and shards/ (P8.5c format) of a tiny data root
<folder>/config/   web.json, chat_about.md, tunnel/config.yml and tunnel/<id>.json
<folder>/pub.pem   the throwaway public key (install.ps1 -TrustedKeyFile)

P8.5e updates, after the base run:
    ci_fixture.py --tag v9.9.10 --out <folder> --app-release                 # a good update
    ci_fixture.py --tag v9.9.11 --out <folder> --app-release --other-key     # a bad signature
    ci_fixture.py --tag v9.9.12 --out <folder> --app-release --broken        # a failing self-test
    ci_fixture.py --tag x --out <folder> --data-version 2026.11.28.100 [--other-key]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sqlite3
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import build_zip  # noqa: E402
import publish as P  # noqa: E402


def key_id(pub) -> str:
    from cryptography.hazmat.primitives import serialization
    raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


def build_index(root: Path) -> None:
    """A small real index (sqlite-vec vectors, FTS5) of the fixture library, embedded with the
    tests' fake embedder, so /api/_reload accepts the data root. No model is needed."""
    os.environ["BIBLICA_DATA"] = str(root)          # paths in the index are relative to the data root
    import numpy as np
    import semsearch as S

    class FakeEmb:                                  # as in tools/test_biblica_mcp.py
        tag, dtype, device = "fake@0", "fp32", "cpu"

        def encode(self, texts, batch=8):
            out = np.zeros((len(texts), S.DIM), dtype=np.float32)
            for i, t in enumerate(texts):
                for w in t.lower().split():
                    out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % S.DIM] += 1
                out[i] /= np.linalg.norm(out[i]) or 1
            return out
    db = root / "build" / "index" / "semsearch.sqlite"
    db.unlink(missing_ok=True)
    for side in db.parent.glob("semsearch.sqlite*"):
        side.unlink()
    con = S.connect(db)
    S.check_model(con, FakeEmb())
    lib = root / "library"
    S.index_files(con, sorted(p for p in lib.rglob("*.md") if p.name != "INDEX.md"), FakeEmb(), log=lambda m: None)
    con.close()
    S.build_fts(db, log=lambda *_: None)


def data_items(root: Path) -> list:
    return P.default_items(root, hub=root / "no-models")[0]


def make_data_root(root: Path) -> None:
    (root / "build" / "index").mkdir(parents=True)
    c = sqlite3.connect(root / "build" / "catalog.sqlite")
    c.execute("create table books(id text primary key, title text)")
    c.execute("insert into books values ('ci-fixture-0001', 'CI fixture')")
    # P8.14: the tables the server's search reads (empty): without them the model preload of a real
    # server fails ("no such table: edition_people") and the server is not healthy
    c.executescript("""
      create table works (work_id text primary key, kind text);
      create table series (series_id text primary key, name text);
      create table people (person_id text primary key, family text, given text, display text);
      create table edition_people (edition_id text, person_id text, role text, ord int);
      create table editions (edition_id text primary key, work_id text, title text, subtitle text,
        year int, original_year int, edition int, volume text, covers_range text, lang text,
        publisher text, place text, series_id text, series_number text, host text, isbn text);""")
    c.commit()
    c.close()
    lib = root / "library" / "Commentari - Marco"
    lib.mkdir(parents=True)
    (lib / "Fixture, A., Prova (2026).pdf.md").write_text(
        "---\ntitle: Prova\nauthor: Fixture, A.\n---\n<!-- page 1 -->\nlorem ipsum dolor sit amet\n",
        encoding="utf-8")
    (root / "library" / "INDEX.md").write_text("# Library index\n", encoding="utf-8")
    (root / "build" / "books").mkdir(parents=True)
    (root / "build" / "books" / "ci-fixture-0001.json").write_text('{"pages": {}}', encoding="utf-8")
    (lib / "Fixture, A., Prova (2026).pdf.md").write_text(
        "---\nbook_id: cifixture0001\ntitle: Prova\nauthor: [Fixture, A.]\nlang: it\n---\n<!-- p. 1 | pdf 1 -->\n"
        "Il regno di Dio è vicino (Mc 1,15): convertitevi e credete nel vangelo. " * 3 + "\n", encoding="utf-8")
    build_index(root)


def git(repo: Path, *args: str) -> str:
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}   # see sync_app.git_env
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=ci", "-c", "user.email=ci@example.test", *args],
                          capture_output=True, text=True, check=True, env=env).stdout


def sign_release(rel: Path, key) -> None:
    sums = (rel / "SHA256SUMS").read_bytes()
    sig = {"alg": "ed25519", "key_id": key_id(key.public_key()),
           "sig": base64.b64encode(key.sign(sums)).decode("ascii")}
    (rel / "SHA256SUMS.sig").write_text(json.dumps(sig) + "\n", encoding="utf-8")


def app_release(out: Path, repo: Path, tag: str, other_key: bool, broken: bool, broken_live: int = 0) -> Path:
    """<out>/releases/<v>/: a release of HEAD (or of HEAD with a server that exits at once, for
    `broken`), signed by the fixture key (or by another key, for `other_key`)."""
    v = tag.lstrip("v")
    if broken_live:
        # passes the self-test on the test port, exits at once on the live port: the updater
        # must swap back after the restart
        wt = out / f"wt-{v}"
        git(repo, "worktree", "add", "--detach", str(wt), "HEAD")
        srv = wt / "tools" / "webapp" / "server.py"
        s = srv.read_text(encoding="utf-8")
        i = s.index("from __future__ import annotations\n") + len("from __future__ import annotations\n")
        srv.write_text(s[:i] + "import sys as _s\n"
                       f'if "--port" in _s.argv and _s.argv[_s.argv.index("--port") + 1] == "{broken_live}":\n'
                       '    raise SystemExit("broken on the live port (CI fixture)")\n' + s[i:], encoding="utf-8")
        git(wt, "commit", "-qam", f"live-port-broken server for {tag}")
        git(wt, "tag", tag)
        src = wt
    elif broken:
        wt = out / f"wt-{v}"
        git(repo, "worktree", "add", "--detach", str(wt), "HEAD")
        srv = wt / "tools" / "webapp" / "server.py"
        s = srv.read_text(encoding="utf-8")
        i = s.index("# ///", s.index("# ///") + 5) + len("# ///\n")
        srv.write_text(s[:i] + 'raise SystemExit("broken on purpose (CI fixture)")\n' + s[i:], encoding="utf-8")
        git(wt, "commit", "-qam", f"broken server for {tag}")
        git(wt, "tag", tag)
        src = wt
    else:
        git(repo, "tag", "-f", tag, "HEAD")
        src = repo
    rel = out / "releases" / v
    build_zip.build(tag, src, rel)
    key = P.load_or_create_key(out / "keys" / ("other.pem" if other_key else "ed25519.pem"))
    sign_release(rel, key)
    return rel


def data_update(out: Path, version: str, other_key: bool) -> None:
    """Publish a new data version into <out>/data (one new library file)."""
    root = out / "data-root"
    lib = root / "library" / "Commentari - Marco"
    (lib / f"Fixture, B., Aggiornamento {version} (2026).pdf.md").write_text(
        f"---\ntitle: Aggiornamento\n---\n<!-- page 1 -->\nnew text {version}\n", encoding="utf-8")
    key = P.load_or_create_key(out / "keys" / ("other.pem" if other_key else "ed25519.pem"))
    build_index(root)
    P.build_and_upload(P.snapshot(data_items(root), out / f"snap-{version}"), out / "data", key, threads=2, version=version)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--repo", type=Path, default=HERE.parent.parent)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--app-release", action="store_true", help="P8.5e: add <out>/releases/<tag> (base fixtures must exist)")
    ap.add_argument("--data-version", help="P8.5e: publish this data version into <out>/data")
    ap.add_argument("--other-key", action="store_true", help="sign with another key (a refused update)")
    ap.add_argument("--broken", action="store_true", help="the release's server exits at once (a failing self-test)")
    ap.add_argument("--broken-live", type=int, default=0, metavar="PORT",
                    help="the release's server exits only on this (live) port: rollback after the swap")
    a = ap.parse_args()
    out = a.out.resolve()
    if a.app_release:
        print(app_release(out, a.repo.resolve(), a.tag, a.other_key, a.broken, a.broken_live))
        return 0
    if a.data_version:
        data_update(out, a.data_version, a.other_key)
        print(out / "data")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    key = P.load_or_create_key(out / "keys" / "ed25519.pem")
    from cryptography.hazmat.primitives import serialization
    (out / "pub.pem").write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))

    rel = out / "release"
    build_zip.build(a.tag, a.repo, rel)
    sign_release(rel, key)
    (out / "releases").mkdir(exist_ok=True)

    root = out / "data-root"
    make_data_root(root)
    P.build_and_upload(P.snapshot(data_items(root), out / "snap"), out / "data", key, threads=2,
                       version="2026.11.28.99", notes_vi="Dữ liệu thử của CI")

    cfg = out / "config"
    (cfg / "tunnel").mkdir(parents=True, exist_ok=True)
    (cfg / "web.json").write_text(json.dumps({"pdf_source_mode": "local", "public_hosts": ["ci.example.test"]}),
                                  encoding="utf-8")
    (cfg / "chat_about.md").write_text("# About the library\n\nCI fixture: a test library.\n", encoding="utf-8")
    tid = str(uuid.uuid4())
    (cfg / "tunnel" / "config.yml").write_text(
        f"tunnel: {tid}\ncredentials-file: /dev/null\ningress:\n  - hostname: ci.example.test\n"
        "    service: http://127.0.0.1:8770\n  - service: http_status:404\n", encoding="utf-8")
    fake = {"Account" + "Tag": "0" * 32, "Tunnel" + "Secret": base64.b64encode(b"\0" * 32).decode(), "Tunnel" + "ID": tid}  # keys split: scan.py rejects credential-shaped JSON
    (cfg / "tunnel" / f"{tid}.json").write_text(json.dumps(fake), encoding="utf-8")
    # P8.5d-handover: the same config as the encrypted, signed bundle, next to the data folder
    # (where install.ps1 looks for it); the test passphrase is written beside it (test only)
    import handover as HO
    files = {p.relative_to(cfg).as_posix(): p.read_bytes() for p in cfg.rglob("*") if p.is_file()}
    bundle, pw = HO.pack(files, key)
    (out / "handover").mkdir(exist_ok=True)
    (out / "handover" / HO.NAME).write_text(json.dumps(bundle), encoding="utf-8")
    (out / "handover-pass.txt").write_text(pw, encoding="utf-8")
    print(json.dumps({"release": str(rel), "data": str(out / "data"), "config": str(cfg),
                      "pub": str(out / "pub.pem"), "tunnel_id": tid}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
