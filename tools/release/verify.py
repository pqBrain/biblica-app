#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["cryptography>=42"]
# ///
"""Check a signed Biblica release (roadmap P8.5b; used by the updater, P8.5e).

    uv run tools/release/verify.py <folder>      # SHA256SUMS, SHA256SUMS.sig and the files it lists
    uv run tools/release/verify.py <folder> --key other.pub.pem

A release is `biblica-app-X.Y.Z.zip`, `SHA256SUMS` (sha256sum format) and `SHA256SUMS.sig`:

    {"alg": "ed25519", "key_id": "<16 hex>", "sig": "<base64 of the 64-byte signature>"}

The signature covers the exact bytes of SHA256SUMS; every file SHA256SUMS lists must be present
with that sha256. `key_id` is the first 16 hex characters of the sha256 of the raw 32-byte public
key, the same convention as the data manifest of P8.5c (`verify_obj` below checks one).
Exit 0 when everything checks, 1 otherwise. Only the public key is needed:
`tools/release/signing.pub.pem`.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PUB = Path(__file__).resolve().parent / "signing.pub.pem"


def load_public(path: Path = PUB) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(path.read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError(f"{path} is not an Ed25519 public key")
    return key


def key_id(pub: Ed25519PublicKey) -> str:
    raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


def verify_bytes(data: bytes, sig: dict, pub: Ed25519PublicKey) -> None:
    """Raise ValueError unless `sig` is a valid signature of `data` by `pub`."""
    if sig.get("alg") != "ed25519":
        raise ValueError(f"unknown signature algorithm {sig.get('alg')!r}")
    if sig.get("key_id") != key_id(pub):
        raise ValueError(f"signed by key {sig.get('key_id')!r}, expected {key_id(pub)}")
    try:
        pub.verify(base64.b64decode(sig["sig"], validate=True), data)
    except (InvalidSignature, ValueError, KeyError) as e:
        raise ValueError("bad signature") from e


def verify_obj(obj: dict, pub: Ed25519PublicKey) -> None:
    """A signed JSON object (the P8.5c manifest): `signature` over the rest, canonical JSON."""
    rest = {k: v for k, v in obj.items() if k != "signature"}
    data = json.dumps(rest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    verify_bytes(data, obj.get("signature") or {}, pub)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_sums(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        digest, name = line.split(maxsplit=1)
        name = name.lstrip("*")
        if "/" in name or "\\" in name or name.startswith("."):
            raise ValueError(f"unsafe name in SHA256SUMS: {name!r}")
        out[name] = digest.lower()
    return out


def verify_release(folder: Path, pub: Ed25519PublicKey) -> dict[str, str]:
    sums_b = (folder / "SHA256SUMS").read_bytes()
    sig = json.loads((folder / "SHA256SUMS.sig").read_text(encoding="utf-8"))
    verify_bytes(sums_b, sig, pub)
    sums = parse_sums(sums_b.decode("utf-8"))
    if not sums:
        raise ValueError("SHA256SUMS lists no file")
    for name, digest in sums.items():
        p = folder / name
        if not p.is_file():
            raise ValueError(f"{name} listed but missing")
        if sha256_file(p) != digest:
            raise ValueError(f"{name}: sha256 differs from SHA256SUMS")
    return sums


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--key", type=Path, default=PUB)
    a = ap.parse_args()
    try:
        pub = load_public(a.key)
        sums = verify_release(a.folder, pub)
    except (OSError, ValueError) as e:
        print(f"verify: FAILED: {e}")
        return 1
    print(f"verify: OK, key {key_id(pub)}: " + ", ".join(sorted(sums)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
