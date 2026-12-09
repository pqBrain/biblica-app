"""Tests of tools/release/handover.py (P8.5d-handover): the encrypted, signed bundle that
replaces the USB stick. Run on macOS and in windows-latest CI.

    uv run --with pytest --with cryptography --with zstandard --with requests pytest -q tools/release/test_handover.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import handover as H  # noqa: E402

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

FILES = {"web.json": b'{"pdf_source_mode": "local"}', "chat_about.md": "# About\n\nTest library.\n".encode(),
         "tunnel/config.yml": b"tunnel: 0000\n", "tunnel/0000.json": b'{"x": 1}'}


@pytest.fixture(scope="module")
def key():
    return Ed25519PrivateKey.generate()


@pytest.fixture(scope="module")
def packed(key):
    return H.pack(FILES, key)


def write(tmp_path, b) -> Path:
    p = tmp_path / H.NAME
    p.write_text(json.dumps(b), encoding="utf-8")
    return p


def test_round_trip(tmp_path, key, packed):
    b, pw = packed
    assert len(H.norm_passphrase(pw)) == 24 and pw.count("-") == 5
    assert "ciphertext" in b and b"Test library" not in json.dumps(b).encode()
    r = H.unpack(str(write(tmp_path, b)), tmp_path / "out", pw, key.public_key(), tmp_path / "applied.json")
    assert sorted(r["files"]) == sorted(FILES)
    for n, d in FILES.items():
        assert (tmp_path / "out" / n).read_bytes() == d
    # lower case, spaces and a 0 read for O are accepted
    H.unpack(str(tmp_path), tmp_path / "out2", pw.lower().replace("-", " "), key.public_key())


def test_wrong_passphrase(tmp_path, key, packed):
    b, pw = packed
    other = H.new_passphrase()
    with pytest.raises(H.HandoverError, match="wrong passphrase"):
        H.unpack(str(write(tmp_path, b)), tmp_path / "out", other, key.public_key())
    assert not (tmp_path / "out").exists()
    with pytest.raises(H.HandoverError, match="24 letters"):
        H.unpack(str(write(tmp_path, b)), tmp_path / "out", "short", key.public_key())


@pytest.mark.parametrize("change", ["ciphertext", "header", "files"])
def test_tampered_bundle_refused(tmp_path, key, packed, change):
    b, pw = packed
    t = json.loads(json.dumps(b))
    if change == "ciphertext":
        raw = bytearray(H.unb64(t["ciphertext"])); raw[5] ^= 1; t["ciphertext"] = H.b64(bytes(raw))
    elif change == "header":
        t["created_at"] = "2099-01-01T00:00:00Z"
    else:
        t["files"] = ["web.json"]
    with pytest.raises(H.HandoverError, match="signature"):
        H.unpack(str(write(tmp_path, t)), tmp_path / "out", pw, key.public_key())


def test_tampered_and_resigned_by_another_key_refused(tmp_path, key, packed):
    b, pw = packed
    t = json.loads(json.dumps(b))
    t.pop("signature")
    other = Ed25519PrivateKey.generate()
    import verify as V
    t["signature"] = {"alg": "ed25519", "key_id": V.key_id(other.public_key()), "sig": H.b64(other.sign(H.canonical(t)))}
    with pytest.raises(H.HandoverError, match="signature"):
        H.unpack(str(write(tmp_path, t)), tmp_path / "out", pw, key.public_key())


def test_unsigned_bundle_refused(tmp_path, key, packed):
    b, pw = packed
    t = {k: v for k, v in b.items() if k != "signature"}
    with pytest.raises(H.HandoverError, match="not signed"):
        H.unpack(str(write(tmp_path, t)), tmp_path / "out", pw, key.public_key())


def test_rotation_refuses_an_older_bundle(tmp_path, key):
    """A new pack has a new id, salt and passphrase; once it is applied, an older bundle (and
    its passphrase) is refused."""
    old, pw_old = H.pack(FILES, key)
    new, pw_new = H.pack(FILES, key)
    assert pw_old != pw_new and old["id"] != new["id"] and old["kdf"]["salt"] != new["kdf"]["salt"]
    with pytest.raises(H.HandoverError, match="wrong passphrase"):
        H.decrypt(new, pw_old)                                  # the old passphrase opens nothing new
    applied = tmp_path / "applied.json"
    (tmp_path / "new").mkdir()
    H.unpack(str(write(tmp_path / "new", new)), tmp_path / "o1", pw_new, key.public_key(), applied)
    assert json.loads(applied.read_text())["id"] == new["id"]
    # the record says a bundle created later than `old` was applied
    applied.write_text(json.dumps({"id": new["id"], "created_at": "2999-01-01T00:00:00Z"}))
    (tmp_path / "old").mkdir()
    with pytest.raises(H.HandoverError, match="older than the one applied"):
        H.unpack(str(write(tmp_path / "old", old)), tmp_path / "o2", pw_old, key.public_key(), applied)


def test_unsafe_names_refused(tmp_path, key):
    b, pw = H.pack({"../evil.txt": b"x"}, key)
    with pytest.raises(H.HandoverError, match="unsafe"):
        H.unpack(str(write(tmp_path, b)), tmp_path / "out", pw, key.public_key())


def test_collect_reads_the_owner_files(tmp_path):
    home = tmp_path / "home"
    (home / ".config" / "biblica").mkdir(parents=True)
    (home / ".config" / "biblica" / "web.json").write_text("{}")
    (home / ".config" / "biblica" / "chat_about.md").write_text("x")
    (home / ".cloudflared").mkdir()
    (home / ".cloudflared" / "abc.json").write_text("{}")
    (home / ".cloudflared" / "config.yml").write_text(f"tunnel: abc\ncredentials-file: {home}/.cloudflared/abc.json\n")
    f = H.collect(home)
    assert sorted(f) == ["chat_about.md", "tunnel/abc.json", "tunnel/config.yml", "web.json"]


def test_collect_prefers_the_pcs_own_tunnel_and_packs_the_switch_files(tmp_path):
    # P8.23 (decision 0117): the PC gets a tunnel of its own, its switch settings and the heartbeat secret
    home = tmp_path / "home"
    cfg = home / ".config" / "biblica"
    (cfg / "pc-tunnel").mkdir(parents=True)
    (cfg / "web.json").write_text("{}")
    (home / ".cloudflared").mkdir()
    (home / ".cloudflared" / "mac.json").write_text("{}")
    (home / ".cloudflared" / "config.yml").write_text(f"tunnel: mac\ncredentials-file: {home}/.cloudflared/mac.json\n")
    (cfg / "pc-tunnel" / "pc.json").write_text('{"pc": 1}')
    (cfg / "pc-tunnel" / "config.yml").write_text(f"tunnel: pc\ncredentials-file: {cfg}/pc-tunnel/pc.json\n")
    (cfg / "pc-switch.json").write_text('{"machine": "pc-server"}')
    (cfg / "admin-worker-heartbeat.secret").write_text("s")
    f = H.collect(home)
    assert sorted(f) == ["heartbeat.secret", "switch.json", "tunnel/config.yml", "tunnel/pc.json", "web.json"]
    assert f["tunnel/pc.json"] == b'{"pc": 1}'
