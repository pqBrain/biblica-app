#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["cryptography>=42", "zstandard>=0.22", "requests>=2.31"]
# ///
"""Sync the Biblica data from the owner's OneDrive onto this machine (P8.5d installer, P8.5e
updater). It is `tools/publish.py sync` with one more kind of source: a OneDrive or SharePoint
**share link** ("Anyone with the link can view") to the `Biblica/data` folder.

    uv run tools/release/datasync.py SOURCE TARGET [--app-version X.Y.Z] [--reload URL] [--json]

SOURCE can be:
  - a folder: the shared folder synced by the OneDrive client, for example
    `C:\\Users\\me\\OneDrive - Contoso\\Biblica\\data` after "Add shortcut to My files";
  - an http(s) base URL that serves `manifest.json` and `shards/...`;
  - a share link (`https://<tenant>-my.sharepoint.com/:f:/g/...`). It is opened anonymously and
    listed the same way the Reader opens its PDF folder (tools/webapp/pdf_source.py, decision
    0046); shards are downloaded with `download.aspx` and HTTP Range, so a stopped download
    resumes.

Everything else is `publish.sync`: the manifest's Ed25519 signature, `min_app_version`,
the sha256 of every shard and built file, `TARGET/versions/<v>` and the atomic `current.json`,
resumable staging. Nothing is written outside TARGET. The share link is a capability: it is
never printed (only `mask_link`).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "webapp"))
import oscompat as OSC  # noqa: E402
import pdf_source as PS  # noqa: E402
import publish as P  # noqa: E402

MiB = 1024 * 1024


def is_share_link(loc: str) -> bool:
    return loc.startswith(("http://", "https://")) and ("/:f:/" in loc or PS.link_allowed(loc)
                                                      and "sharepoint" in loc.lower())


class ShareSource:
    """`publish.Source` over a OneDrive/SharePoint folder share link."""

    def __init__(self, link: str, timeout: float = 120.0):
        self.loc = link
        self.sp = PS.SharePointFolder(link, timeout=timeout)
        self._files: dict[str, PS.RemoteFile] | None = None

    def files(self) -> dict[str, PS.RemoteFile]:
        if self._files is None:
            listing = self.sp.list_tree(max_depth=3, hints=("shards",), skip=(P.LAZY_DIR,))   # P8.33
            self._files = {f.rel.replace("\\", "/"): f for f in listing.files}
            PS.log(f"datasync: {len(self._files)} files listed under {PS.mask_link(self.loc)} "
                   f"in {listing.seconds} s")
        return self._files

    def _get(self, rel: str) -> PS.RemoteFile:
        f = self.files().get(rel)
        if f is None:
            raise FileNotFoundError(f"{rel} is not in the shared folder")
        return f

    def read(self, rel: str) -> bytes:
        r = self.sp.request(self.sp.download_url(self._get(rel)))
        if r.status_code != 200:
            raise OSError(f"{rel}: HTTP {r.status_code}")
        return r.content

    def fetch(self, rel: str, dst: Path) -> int:
        f = self._get(rel)
        part = dst.with_name(dst.name + ".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        have = part.stat().st_size if part.exists() else 0
        if f.size and have > f.size:
            part.unlink()
            have = 0
        n = 0
        if not (f.size and have == f.size):
            hdr = {"Range": f"bytes={have}-"} if have else {}
            r = self.sp.request(self.sp.download_url(f), headers=hdr, stream=True)
            if r.status_code not in (200, 206):
                raise OSError(f"{rel}: HTTP {r.status_code}")
            mode = "ab" if have and r.status_code == 206 else "wb"
            with open(part, mode) as fh:
                for chunk in r.iter_content(MiB):
                    fh.write(chunk)
                    n += len(chunk)
            r.close()
        OSC.replace(part, dst)
        return n


def install_share_sources() -> None:
    """Make `publish.sync` open share links with ShareSource (folders and base URLs unchanged)."""
    if getattr(P.Source, "_biblica_share", False):
        return
    orig = P.Source

    class Source:                       # noqa: D401 - a factory with publish.Source's interface
        _biblica_share = True

        def __new__(cls, loc: str):
            return ShareSource(loc) if is_share_link(loc) else orig(loc)

    P.Source = Source


def sync(source: str, target: Path, *, pubkey: Path | None = None, app_version: str | None = None,
         reload_url: str | None = None, threads: int = P.MAX_THREADS) -> dict:
    install_share_sources()
    pub = P.load_public(pubkey.read_bytes()) if pubkey else None
    return P.sync(source, target, pub, app_version=app_version, reload_url=reload_url, threads=threads)


def main() -> int:
    OSC.utf8_stdio() if hasattr(OSC, "utf8_stdio") else None
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("target", type=Path)
    ap.add_argument("--pubkey", type=Path, help="public key PEM (default tools/release/signing.pub.pem)")
    ap.add_argument("--app-version")
    ap.add_argument("--reload", metavar="URL")
    ap.add_argument("--threads", type=int, default=P.MAX_THREADS)
    ap.add_argument("--json", action="store_true", help="print the result as one JSON line")
    a = ap.parse_args()
    try:
        r = sync(a.source, a.target, pubkey=a.pubkey, app_version=a.app_version,
                 reload_url=a.reload, threads=a.threads)
    except (OSError, ValueError, PS.AuthError, P.BadSignature) as e:
        print(f"datasync: FAILED: {e}", file=sys.stderr)
        return 1
    print(json.dumps(r, ensure_ascii=False) if a.json else
          f"datasync: data {r['data_version']} in {r.get('path')} "
          f"({'up to date' if r.get('up_to_date') else str(r.get('fetched_shards')) + ' shards fetched'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
