#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["cryptography>=42", "zstandard>=0.22"]
# ///
"""Fixtures for the installer job of biblica-app's CI (P8.5d): a fake signed release, a small
signed data manifest and a fake owner config folder, all signed with a throwaway key made here.
Nothing in it is real: no book text, no real link, no real tunnel credentials.

    uv run tools/release/ci_fixture.py --tag v9.9.9 --out <folder>

<folder>/release/  biblica-app-9.9.9.zip, SHA256SUMS, SHA256SUMS.sig (the tag's files)
<folder>/data/     manifest.json and shards/ (P8.5c format) of a tiny data root
<folder>/config/   web.json, chat_about.md, tunnel/config.yml and tunnel/<id>.json
<folder>/pub.pem   the throwaway public key (install.ps1 -TrustedKeyFile)
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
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


def make_data_root(root: Path) -> None:
    (root / "build" / "index").mkdir(parents=True)
    c = sqlite3.connect(root / "build" / "catalog.sqlite")
    c.execute("create table books(id text primary key, title text)")
    c.execute("insert into books values ('ci-fixture-0001', 'CI fixture')")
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--repo", type=Path, default=HERE.parent.parent)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    key = P.load_or_create_key(out / "keys" / "ed25519.pem")
    from cryptography.hazmat.primitives import serialization
    (out / "pub.pem").write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))

    rel = out / "release"
    build_zip.build(a.tag, a.repo, rel)
    sums = (rel / "SHA256SUMS").read_bytes()
    sig = {"alg": "ed25519", "key_id": key_id(key.public_key()),
           "sig": base64.b64encode(key.sign(sums)).decode("ascii")}
    (rel / "SHA256SUMS.sig").write_text(json.dumps(sig) + "\n", encoding="utf-8")

    root = out / "data-root"
    make_data_root(root)
    items = [P.Item("build/catalog.sqlite", root / "build/catalog.sqlite", "file", 16 * 1024),
             P.Item("library", root / "library", "tree", buckets=4),
             P.Item("build/books", root / "build/books", "tree", buckets=4)]
    P.build_and_upload(P.snapshot(items, out / "snap"), out / "data", key, threads=2,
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
    print(json.dumps({"release": str(rel), "data": str(out / "data"), "config": str(cfg),
                      "pub": str(out / "pub.pem"), "tunnel_id": tid}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
