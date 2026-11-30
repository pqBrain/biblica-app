# /// script
# requires-python = ">=3.11"
# dependencies = ["requests>=2.31"]
# ///
"""P8.5r: the few source PDFs the e2e journeys open, kept in experiments/e2e-books/<folder>/<file>
so the Reader tests run without the book folders (decision 0078: they are links to the owner's
OneDrive, or absent). The e2e server reads them through BIBLICA_PDF_ROOTS (conftest.py).

    uv run tools/webapp/e2e/fetch_books.py            # fetch what is missing; verify sha256
    uv run tools/webapp/e2e/fetch_books.py --check    # exit 1 when a book is missing

The book ids are in books.txt next to this file. A book is copied from the book folder when it is
there, else downloaded from the folder link of the owner's web config (~/.config/biblica/web.json,
`pdf_source_link`). Copies of copyrighted books: experiments/ is ignored by git.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = ROOT / "experiments" / "e2e-books"
LIST = HERE / "books.txt"
BOOKS_CSV = ROOT / "build" / "triage" / "books.csv"


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def wanted() -> list[str]:
    return [ln.split("#", 1)[0].strip() for ln in LIST.read_text(encoding="utf-8").splitlines()
            if ln.split("#", 1)[0].strip()]


def rows() -> dict[str, dict]:
    with BOOKS_CSV.open(newline="", encoding="utf-8") as f:
        return {r["book_id"]: r for r in csv.DictReader(f)}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def target(r: dict) -> Path:
    return OUT / r["folder"] / r["file"]


def missing(ids: list[str], books: dict[str, dict]) -> list[str]:
    return [i for i in ids if not target(books[i]).is_file()]


def download(todo: list[dict]) -> None:
    sys.path.insert(0, str(HERE.parent))
    import pdf_source as PS
    PS.prefer_ipv4()
    cfg = PS.Config().load()
    link = cfg.get("pdf_source_link")
    if not link:
        raise SystemExit("no pdf_source_link in the web config: copy the books by hand")
    folder = PS.SharePointFolder(link)
    folder.open()
    names = {nfc(r["file"]): r for r in todo}
    for f in folder.list_tree(stop=lambda files: names.keys() <= {nfc(x.name) for x in files}).files:
        r = names.pop(nfc(f.name), None)
        if r is None:
            continue
        dst = target(r)
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".part")
        with folder.request(folder.download_url(f), stream=True) as resp, tmp.open("wb") as w:
            for b in resp.iter_content(1 << 20):
                w.write(b)
        tmp.replace(dst)
    if names:
        raise SystemExit(f"not found on the folder link: {sorted(names)}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    books = rows()
    ids = wanted()
    miss = missing(ids, books)
    if a.check:
        print(json.dumps({"books": len(ids), "missing": miss}))
        return 1 if miss else 0
    remote = []
    for i in miss:
        r = books[i]
        src = ROOT / r["folder"] / r["file"]
        if src.is_file():
            target(r).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target(r))
        else:
            remote.append(r)
    if remote:
        download(remote)
    bad = [i for i in ids if sha256(target(books[i])) != books[i]["sha256"]]
    for i in bad:
        target(books[i]).unlink()
    print(json.dumps({"books": len(ids), "fetched": len(miss), "from_link": len(remote), "sha256_bad": bad}))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
