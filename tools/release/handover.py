#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["cryptography>=42", "zstandard>=0.22", "requests>=2.31"]
# ///
"""The owner's configuration for a new Biblica PC, as ONE encrypted and signed file on the
shared OneDrive (P8.5d-handover; it replaces the USB stick).

    # on the owner's Mac (tools/release/pc_handover.sh calls this)
    uv run tools/release/handover.py pack [--out <file>]       # prints the passphrase ONCE
    # on the PC (install.ps1 calls this; the passphrase comes on stdin, never in argv or env)
    uv run tools/release/handover.py unpack <file or share link> <folder> [--pubkey <pem>]

The bundle `biblica-handover.json` holds web.json, chat_about.md, the tunnel config.yml and
the tunnel credentials. P8.23 (decision 0117, server switch): when the owner made the PC its own
tunnel (`~/.config/biblica/pc-tunnel/config.yml`), that tunnel is packed instead of the Mac's, and
`pc-switch.json` (machine name, health host, heartbeat URL) and the Worker's heartbeat secret
(`admin-worker-heartbeat.secret`) go along as `switch.json` and `heartbeat.secret`. Its format is:

    {"format": 1, "kind": "biblica-handover", "id": <random>, "created_at": ...,
     "kdf": {"name": "scrypt", "n": 131072, "r": 8, "p": 1, "salt": <b64>},
     "cipher": {"name": "AES-256-GCM", "nonce": <b64>}, "files": [<names>],
     "ciphertext": <b64>, "signature": {"alg": "ed25519", "key_id": ..., "sig": <b64>}}

- Encryption: AES-256-GCM. The key is scrypt of a random passphrase; the header (everything
  but `ciphertext` and `signature`) is the associated data, so it cannot be changed either.
- The passphrase is 24 base32 characters (120 bits, written in 6 groups of 4). It is printed
  once on the Mac and stored nowhere: the owner sends it to the PC user over chat, apart from
  OneDrive.
- Signature: Ed25519 with the release key (`~/.config/biblica/signing/ed25519.pem`), over the
  canonical JSON of the bundle without `signature`. The PC checks it with
  `tools/release/signing.pub.pem` before it asks for the passphrase.
- Rotation: `pack` again makes a new id, salt, key and passphrase, and replaces the file. The
  PC records the `created_at` of the bundle it applied in `<install>/handover-applied.json`
  and refuses an older one, so an old bundle and its passphrase cannot be replayed. A leaked
  secret is rotated at its source (the tunnel credentials, the web token), then packed again.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "webapp"))

FORMAT = 1
NAME = "biblica-handover.json"
SCRYPT = {"n": 2 ** 17, "r": 8, "p": 1}
B32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
KEY_PATH = Path(os.environ.get("BIBLICA_SIGNING_KEY") or Path.home() / ".config" / "biblica" / "signing" / "ed25519.pem")


class HandoverError(ValueError):
    pass


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def unb64(s: str) -> bytes:
    return base64.b64decode(s, validate=True)


def canonical(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def new_passphrase() -> str:
    raw = "".join(secrets.choice(B32) for _ in range(24))
    return "-".join(raw[i:i + 4] for i in range(0, 24, 4))


def norm_passphrase(p: str) -> str:
    s = "".join(c for c in p.upper() if c.isalnum())
    s = s.replace("0", "O").replace("1", "I").replace("8", "B")     # read-aloud slips
    if len(s) != 24 or any(c not in B32 for c in s):
        raise HandoverError(f"the passphrase has 24 letters and digits 2-7 (6 groups of 4); "
                            f"got {len(s)} usable characters of {len(p)}")
    return s


def derive(passphrase: str, salt: bytes, kdf: dict) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    return Scrypt(salt=salt, length=32, n=kdf["n"], r=kdf["r"], p=kdf["p"]).derive(
        norm_passphrase(passphrase).encode("ascii"))


def header_of(b: dict) -> dict:
    return {k: v for k, v in b.items() if k not in ("ciphertext", "signature")}


# ---------------------------------------------------------------- pack (owner's Mac)

def collect(home: Path | None = None) -> dict[str, bytes]:
    """web.json, chat_about.md, tunnel/config.yml and tunnel/<id>.json from this Mac; P8.23: the PC's own
    tunnel when `~/.config/biblica/pc-tunnel/config.yml` exists, plus switch.json and heartbeat.secret."""
    import re
    home = home or Path.home()
    cfg, cf = home / ".config" / "biblica", home / ".cloudflared"
    out: dict[str, bytes] = {}
    web = cfg / "web.json"
    if not web.is_file():
        raise HandoverError(f"missing {web}")
    out["web.json"] = web.read_bytes()
    if (cfg / "chat_about.md").is_file():
        out["chat_about.md"] = (cfg / "chat_about.md").read_bytes()
    # P8.23: a PC with a tunnel of its own (so the Mac and the PC can be switched); without one, the Mac's tunnel
    # as before (decision 0061: one connector, the Mac retired at the cutover)
    yml = cfg / "pc-tunnel" / "config.yml"
    if not yml.is_file():
        yml = cf / "config.yml"
    for src, name in (("pc-switch.json", "switch.json"), ("admin-worker-heartbeat.secret", "heartbeat.secret")):
        if (cfg / src).is_file():
            out[name] = (cfg / src).read_bytes()
    if yml.is_file():
        text = yml.read_text(encoding="utf-8")
        tid = (re.search(r"(?m)^tunnel:\s*(\S+)", text) or [None, None])[1]
        cred = (re.search(r"(?m)^credentials-file:\s*(.+?)\s*$", text) or [None, None])[1]
        if tid and cred:
            cp = Path(cred.replace("~", str(home), 1)).expanduser()
            if not cp.is_file():
                raise HandoverError("the tunnel credentials file named in config.yml is missing")
            out["tunnel/config.yml"] = text.encode("utf-8")
            out[f"tunnel/{tid}.json"] = cp.read_bytes()
    return out


def load_key(path: Path = KEY_PATH):
    from cryptography.hazmat.primitives import serialization
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise HandoverError(f"{path} is readable by others")
    return serialization.load_pem_private_key(path.read_bytes(), password=None)


def pack(files: dict[str, bytes], key, passphrase: str | None = None) -> tuple[dict, str]:
    """(bundle, passphrase). The passphrase is new unless given (tests)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    import verify as V
    pw = passphrase or new_passphrase()
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    b = {"format": FORMAT, "kind": "biblica-handover", "id": secrets.token_hex(8),
         "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
         "kdf": {"name": "scrypt", **SCRYPT, "salt": b64(salt)},
         "cipher": {"name": "AES-256-GCM", "nonce": b64(nonce)}, "files": sorted(files)}
    plain = json.dumps({n: b64(d) for n, d in files.items()}).encode("utf-8")
    b["ciphertext"] = b64(AESGCM(derive(pw, salt, b["kdf"])).encrypt(nonce, plain, canonical(b)))
    sig = key.sign(canonical(b))
    b["signature"] = {"alg": "ed25519", "key_id": V.key_id(key.public_key()), "sig": b64(sig)}
    return b, pw


# ---------------------------------------------------------------- unpack (the PC)

def check_signature(b: dict, pub) -> None:
    import verify as V
    if b.get("kind") != "biblica-handover" or b.get("format") != FORMAT:
        raise HandoverError("not a Biblica handover bundle")
    sig = b.get("signature")
    if not sig:
        raise HandoverError("the bundle is not signed")
    try:
        V.verify_bytes(canonical({k: v for k, v in b.items() if k != "signature"}), sig, pub)
    except ValueError as e:
        raise HandoverError(f"signature: {e}") from e


def decrypt(b: dict, passphrase: str) -> dict[str, bytes]:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    kdf = b["kdf"]
    if kdf.get("name") != "scrypt" or b["cipher"].get("name") != "AES-256-GCM":
        raise HandoverError("unknown cipher")
    key = derive(passphrase, unb64(kdf["salt"]), kdf)
    try:
        plain = AESGCM(key).decrypt(unb64(b["cipher"]["nonce"]), unb64(b["ciphertext"]), canonical(header_of(b)))
    except InvalidTag as e:
        raise HandoverError("wrong passphrase (or the bundle was changed)") from e
    files = {n: unb64(d) for n, d in json.loads(plain).items()}
    for n in files:
        if n.startswith(("/", "\\")) or ".." in Path(n).parts or ":" in n:
            raise HandoverError(f"unsafe name in the bundle: {n!r}")
    return files


def read_bundle(src: str) -> dict:
    if src.startswith(("http://", "https://")):
        import datasync as DS
        folder = DS.ShareSource(src)
        return json.loads(folder.read(NAME))
    p = Path(src)
    return json.loads((p / NAME if p.is_dir() else p).read_text(encoding="utf-8"))


def unpack(src: str, dest: Path, passphrase: str, pub, applied: Path | None = None) -> dict:
    """Verify, refuse a bundle older than the last one applied, decrypt into `dest`."""
    b = read_bundle(src)
    check_signature(b, pub)
    if applied and applied.is_file():
        last = json.loads(applied.read_text(encoding="utf-8"))
        if b["created_at"] < last.get("created_at", ""):
            raise HandoverError(f"this bundle ({b['created_at']}) is older than the one applied "
                                f"({last['created_at']}): ask the owner for the current one")
    files = decrypt(b, passphrase)
    dest.mkdir(parents=True, exist_ok=True)
    for n, d in files.items():
        p = dest / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(d)
        if os.name != "nt":
            p.chmod(0o600)
    if applied:
        applied.write_text(json.dumps({"id": b["id"], "created_at": b["created_at"]}), encoding="utf-8")
    return {"id": b["id"], "created_at": b["created_at"], "files": sorted(files)}


def default_out() -> Path | None:
    import publish as P
    d = P.default_dest()
    return d.parent / "handover" / NAME if d else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack")
    p.add_argument("--out", type=Path, help=f"default: <OneDrive>/.../Biblica/handover/{NAME}")
    u = sub.add_parser("unpack")
    u.add_argument("source", help="the bundle, its folder, or the folder's share link")
    u.add_argument("dest", type=Path)
    u.add_argument("--pubkey", type=Path, default=HERE / "signing.pub.pem")
    u.add_argument("--applied", type=Path, help="record of the last bundle applied (refuses older ones)")
    v = sub.add_parser("verify")
    v.add_argument("source")
    v.add_argument("--pubkey", type=Path, default=HERE / "signing.pub.pem")
    a = ap.parse_args()
    try:
        if a.cmd == "pack":
            out = a.out or default_out()
            if out is None:
                raise HandoverError("no <OneDrive>/.../Biblica/data found: pass --out")
            b, pw = pack(collect(), load_key())
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(out.name + ".tmp")
            tmp.write_text(json.dumps(b, indent=1), encoding="utf-8")
            os.replace(tmp, out)
            print(f"handover: wrote {out} ({len(b['files'])} files, id {b['id']}, {b['created_at']})")
            print("Mật khẩu (gửi riêng qua Zalo, KHÔNG lưu ở đâu; chỉ hiện một lần):")
            print(f"    {pw}")
            return 0
        import verify as V
        pub = V.load_public(a.pubkey)
        if a.cmd == "verify":
            check_signature(read_bundle(a.source), pub)
            print("handover: signature OK")
            return 0
        raw = sys.stdin.buffer.readline()
        pw = raw.decode("utf-8", "replace").lstrip("\ufeff").strip()
        r = unpack(a.source, a.dest, pw, pub, a.applied)
        print(json.dumps(r))
        return 0
    except (HandoverError, OSError, ValueError, KeyError) as e:
        print(f"handover: FAILED: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
