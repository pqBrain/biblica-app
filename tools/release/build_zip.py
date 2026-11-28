#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build the release zip of biblica-app from a git tag, byte for byte reproducible (P8.5b).

    python tools/release/build_zip.py v0.1.0 --out dist/

Writes `dist/biblica-app-0.1.0.zip` and `dist/SHA256SUMS`. The zip holds the files of the tag
(`git ls-tree`, never the working tree) under `biblica-app-0.1.0/`, plus a `VERSION` file that
the server reports as `app_version`. Entries are sorted, dated 1980-01-01, stored without
compression and with fixed permissions, so the GitHub Actions build and the owner's local build
give the same sha256; the owner signs that SHA256SUMS locally (tools/release/release.sh).
The locked dependency set is `tools/webapp/server.py.lock` inside the zip.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

DATE = (1980, 1, 1, 0, 0, 0)


def git_env(extra: dict | None = None) -> dict:
    """The environment for a git subprocess, without GIT_* (GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE…):
    a pre-push hook in a linked worktree exports GIT_DIR, and `git -C <dir> init` would then
    re-initialise the real repository (core.bare=true in the shared .git/config, 2026-11-28)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(extra or {})
    return env


def git(*args: str, cwd: Path) -> bytes:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, check=True, env=git_env()).stdout


def build(tag: str, repo: Path, out: Path) -> Path:
    m = re.fullmatch(r"v(\d+\.\d+\.\d+)", tag)
    if not m:
        raise SystemExit(f"build_zip: tag must be vX.Y.Z, got {tag!r}")
    version = m.group(1)
    rev = git("rev-parse", f"{tag}^{{commit}}", cwd=repo).decode().strip()
    entries = []
    for line in git("ls-tree", "-r", "-z", rev, cwd=repo).split(b"\0"):
        if not line:
            continue
        info, path = line.split(b"\t", 1)
        mode, typ, sha = info.decode().split()
        if typ != "blob" or mode == "120000":
            raise SystemExit(f"build_zip: unsupported entry {path!r} ({mode} {typ})")
        entries.append((path.decode(), mode, sha))
    root = f"biblica-app-{version}"
    out.mkdir(parents=True, exist_ok=True)
    zpath = out / f"{root}.zip"
    files = [(f"{root}/VERSION", "100644", f"{version}\n".encode())]
    files += [(f"{root}/{p}", mode, git("cat-file", "blob", sha, cwd=repo)) for p, mode, sha in entries]
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_STORED) as z:
        for name, mode, data in sorted(files):
            zi = zipfile.ZipInfo(name, DATE)
            zi.external_attr = ((0o100755 if mode == "100755" else 0o100644) & 0xFFFF) << 16
            zi.create_system = 3
            z.writestr(zi, data)
    digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
    (out / "SHA256SUMS").write_text(f"{digest}  {zpath.name}\n", encoding="utf-8", newline="\n")
    return zpath


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tag")
    ap.add_argument("--repo", type=Path, default=Path("."))
    ap.add_argument("--out", type=Path, default=Path("dist"))
    a = ap.parse_args()
    z = build(a.tag, a.repo, a.out)
    print(f"build_zip: {z} ({z.stat().st_size:,} bytes), {(a.out / 'SHA256SUMS').read_text().split()[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
