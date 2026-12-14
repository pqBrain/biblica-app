"""Tests of tools/release/datasync.py (P8.5d): the data sync over a OneDrive share link, against
the fake SharePoint folder of P8.3b, on P8.5c's synthetic data root.

    uv run --with pytest --with cryptography --with zstandard --with requests pytest -q tools/release/test_datasync.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "webapp"))
import datasync as D  # noqa: E402
import fake_sharepoint as FS  # noqa: E402
import publish as P  # noqa: E402
from test_publish import make_root, publish, publish_lazy, tree_digest  # noqa: E402


@pytest.fixture()
def key(tmp_path, monkeypatch):
    kp = tmp_path / "keys" / "ed25519.pem"
    monkeypatch.setattr(P, "KEY_PATH", kp)
    monkeypatch.setenv("BIBLICA_PUBLISH_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("BIBLICA_PDF_ALLOW_HOSTS", "127.0.0.1")
    return P.load_or_create_key(kp)


def pubfile(tmp_path, key) -> Path:
    from cryptography.hazmat.primitives import serialization
    p = tmp_path / "pub.pem"
    p.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                serialization.PublicFormat.SubjectPublicKeyInfo))
    return p


def test_is_share_link():
    assert D.is_share_link("https://contoso-my.sharepoint.com/:f:/g/personal/x/EAbc?e=1")
    assert not D.is_share_link("https://example.com/data")
    assert not D.is_share_link(r"C:\Users\me\OneDrive - Contoso\Biblica\data")


def test_sync_over_a_share_link_and_resume(tmp_path, key):
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    publish(root, dest, key, version="2026.11.28.1")
    sp = FS.FakeSharePoint(dest).start()
    try:
        link = sp.link
        tgt = tmp_path / "client"
        r = D.sync(link, tgt, pubkey=pubfile(tmp_path, key))
        v = tgt / "versions" / "2026.11.28.1"
        want = {k: h for k, h in tree_digest(root).items() if not k.endswith(".DS_Store")}
        assert r["fetched_shards"] > 0 and tree_digest(v) == want
        assert json.loads((tgt / "current.json").read_text())["data_version"] == "2026.11.28.1"
        assert D.sync(link, tgt, pubkey=pubfile(tmp_path, key))["up_to_date"]
        # an expired session cookie is renewed by re-opening the link
        sp.expire()
        (root / "library" / "INDEX.md").write_text("index 2\n", encoding="utf-8")
        publish(root, dest, key, version="2026.11.28.2")
        r2 = D.sync(link, tgt, pubkey=pubfile(tmp_path, key))
        assert 0 < r2["fetched_shards"] < r["fetched_shards"]
        assert (tgt / "versions/2026.11.28.2/library/INDEX.md").read_text() == "index 2\n"
    finally:
        sp.stop()


def test_wrong_key_refused(tmp_path, key):
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    publish(root, dest, key, version="2026.11.28.1")
    other = P.load_or_create_key(tmp_path / "other" / "k.pem")
    from cryptography.hazmat.primitives import serialization
    op = tmp_path / "other.pub"
    op.write_bytes(other.public_key().public_bytes(serialization.Encoding.PEM,
                                                   serialization.PublicFormat.SubjectPublicKeyInfo))
    sp = FS.FakeSharePoint(dest).start()
    try:
        with pytest.raises((SystemExit, ValueError, P.BadSignature)):
            D.sync(sp.link, tmp_path / "client", pubkey=op)
        assert not (tmp_path / "client" / "current.json").exists()
    finally:
        sp.stop()


def test_folder_source_still_works(tmp_path, key):
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    publish(root, dest, key, version="2026.11.28.1")
    r = D.sync(str(dest), tmp_path / "client", pubkey=pubfile(tmp_path, key))
    assert r["fetched_shards"] > 0
    assert hashlib.sha256((tmp_path / "client/versions/2026.11.28.1/library/INDEX.md").read_bytes()).hexdigest()


def test_publish_dest_is_found_not_hard_coded(tmp_path, monkeypatch):
    """publish.default_dest (P8.5d fix): BIBLICA_PUBLISH_DEST, then the local config, then the one
    <OneDrive>/.../Biblica/data holding a manifest; no folder name of the owner's is in the code."""
    home = tmp_path / "home"
    od = home / "Library" / "CloudStorage" / "OneDrive-Contoso"
    data = od / "Team" / "Biblica" / "data"
    data.mkdir(parents=True)
    (data / "manifest.json").write_text("{}")
    (od / "Other" / "Biblica" / "data").mkdir(parents=True)        # no manifest: not a hit
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    for k in ("BIBLICA_PUBLISH_DEST", "BIBLICA_PUBLISH_CONFIG", "OneDrive", "OneDriveCommercial"):
        monkeypatch.delenv(k, raising=False)
    import os
    if os.name != "nt":
        (home / "OneDrive - Contoso").symlink_to(od)                 # macOS adds this link: same folder
    assert P.default_dest() == data
    cfg = home / ".config" / "biblica" / "publish.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"dest": str(tmp_path / "elsewhere")}))
    assert P.default_dest() == tmp_path / "elsewhere"
    monkeypatch.setenv("BIBLICA_PUBLISH_DEST", str(tmp_path / "env"))
    assert P.default_dest() == tmp_path / "env"
    src = (Path(P.__file__)).read_text(encoding="utf-8")
    banned = ("BIBLI" + "CUM", "Ori" + "ent")                         # split: scan.py rejects the names
    assert not any(b in src for b in banned)


def test_share_sync_leaves_the_books_to_the_server(tmp_path, key, monkeypatch):
    """P8.33: the data sync over a share link does not list or fetch `books/`; the server's
    LazyBooks fetches one book through the same link, checked against the synced manifest."""
    import lazy_books as LB
    root, dest = make_root(tmp_path / "data"), tmp_path / "od"
    publish_lazy(root, dest, key, version="2026.12.14.1")
    sp = FS.FakeSharePoint(dest).start()
    try:
        assert not [k for k in D.ShareSource(sp.link).files() if k.startswith("books/")]
        tgt = tmp_path / "Biblica" / "data"
        r = D.sync(sp.link, tgt, pubkey=pubfile(tmp_path, key))
        v = Path(r["path"])
        assert r["books"] == 5 and not (v / "build" / "books").exists()
        (tgt.parent / "install.json").write_text(json.dumps({"data_source": sp.link}))
        for k in ("BIBLICA_INSTALL_ROOT", "BIBLICA_BOOKS_SOURCE", "BIBLICA_BOOKS_CACHE"):
            monkeypatch.delenv(k, raising=False)
        rel = "build/books/000000000003.json"
        assert LB.LazyBooks().read(v, rel) == (root / rel).read_bytes()
        assert len(list((tgt / "books").glob("*.json.zst"))) == 1
    finally:
        sp.stop()
