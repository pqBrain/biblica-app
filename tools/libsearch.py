# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Search helpers for the markdown library (P6.0b, skill `.claude/skills/library-search/`).

    uv run tools/libsearch.py ref "Mc 1,16"            # print an rg regex for a Bible reference
    uv run tools/libsearch.py ref Mark.1.16 --ocr      # also OCR misreadings of the book name
    uv run tools/libsearch.py find "Mk 1:16" [--gospel Mark] [--lang it] [-n 20]
                                                       # rg + tools/bibleref.py: hits whose
                                                       # reference contains the verse (ranges too)
    uv run tools/libsearch.py greek "λογος"            # accent-insensitive regex for Greek
    uv run tools/libsearch.py files --gospel Mark --lang it --year 1990-2020 [-0]
                                                       # library files by front matter
    uv run tools/libsearch.py files --genre Fathers    # also --genre translator, --library v1,
                                                       # --run 2026-11-24-p5 (find, grep too)
    uv run tools/libsearch.py grep "pescatori di uomini" --gospel Mark --lang it [-n 50]
    uv run tools/libsearch.py grep "ἐξουσία" --greek --lang en
                                                       # regex in the filtered files, with citation
    uv run tools/libsearch.py cite "library/…pdf.md:1234"
                                                       # Author, Title (Year), p. N [source, pdf p. M]

Book names come from data/bible_abbrev/<lang>.csv (all languages at once) and, with --ocr,
data/bible_abbrev/ocr.csv. Chapter and verse may be separated by `,` `:` or `.` with optional
spaces (`Mc 1,16`, `Mk 1:16`, `Marc 1, 16`, `Mark 1.16`); a chapter may be a roman number
(`Mark i. 16`). The regex does not know ranges (`1,14-20` holds 16): `find` does.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from oscompat import argv_batches, find_exe  # noqa: E402
ABBREV = ROOT / "data" / "bible_abbrev"
LIB = ROOT / "library"
MARKER_RE = re.compile(r"^<!-- p\. ([^|]*?) \| pdf (\d+)((?: \| [^|>]+)*) -->$")
ROMANS = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv",
          "xv", "xvi", "xvii", "xviii", "xix", "xx", "xxi", "xxii", "xxiii", "xxiv", "xxv",
          "xxvi", "xxvii", "xxviii"]


# ---------------------------------------------------------------- book names

@lru_cache(None)
def aliases(ocr: bool = False) -> dict[str, set[str]]:
    """osis -> every alias of it in every language file (and ocr.csv when asked)."""
    out: dict[str, set[str]] = {}
    files = [p for p in sorted(ABBREV.glob("*.csv")) if p.stem not in ("nonbiblical", "ocr")]
    if ocr:
        files.append(ABBREV / "ocr.csv")
    for p in files:
        with p.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                # scope `only` aliases are valid only in one book's context (vi `Mk` = Micah);
                # `{n}John`-style rows are numbered-book templates: both left out
                if p.stem != "ocr" and r.get("scope") != "any":
                    continue
                for o in (r.get("osis") or "").split("|"):
                    if o and "{" not in o and r.get("alias"):
                        out.setdefault(o, set()).add(r["alias"].strip())
    for o in list(out):
        out[o].add(o)
    return out


def parse_ref(ref: str) -> tuple[str, int, int | None]:
    """`Mc 1,16`, `Mark.1.16`, `Mk 1:16`, `Mark 1` -> (osis, chapter, verse)."""
    m = re.fullmatch(r"([1-4]?[A-Za-z]+)\.(\d+)(?:\.(\d+))?", ref.strip())
    if m and m.group(1) in aliases():
        return m.group(1), int(m.group(2)), int(m.group(3)) if m.group(3) else None
    m = re.fullmatch(r"(.+?)\.?\s*(\d+)(?:\s*[,:.]\s*(\d+))?", ref.strip())
    if not m:
        raise SystemExit(f"cannot read reference {ref!r}")
    name = m.group(1).strip()
    for osis, al in aliases(True).items():
        if name in al or name.rstrip(".") in al or name.lower() in {a.lower() for a in al}:
            return osis, int(m.group(2)), int(m.group(3)) if m.group(3) else None
    raise SystemExit(f"unknown book {name!r} (see data/bible_abbrev/)")


def book_alt(osis: str, ocr: bool = False) -> str:
    names = {a.rstrip(".") for a in aliases(ocr).get(osis, {osis})}
    names |= {a.upper() for a in names if len(a) >= 3}       # running headers: `MARK iv. 12`
    al = sorted(names, key=lambda a: (-len(a), a))
    return "(?:" + "|".join(re.escape(a) for a in al) + ")"


def ref_regex(osis: str, chapter: int, verse: int | None, ocr: bool = False) -> str:
    """rg (Rust regex) pattern for a reference; verse None = any verse of the chapter."""
    ch = str(chapter)
    if chapter <= len(ROMANS):
        r = ROMANS[chapter - 1]
        ch = f"(?:{chapter}|{r}|{r.upper()})"
    v = r"\d+" if verse is None else f"{verse}(?:[^0-9]|$)"
    return rf"\b{book_alt(osis, ocr)}\.?\s*{ch}\s*[,:.]\s*{v}"


# ---------------------------------------------------------------- Greek

def _greek_variants() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for cp in list(range(0x0370, 0x0400)) + list(range(0x1F00, 0x2000)):
        ch = chr(cp)
        if not unicodedata.category(ch).startswith("L"):
            continue
        base = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c))
        if len(base) == 1:
            out.setdefault(base.lower(), set()).update({ch, base, base.upper(), base.lower()})
    out["σ"] = out.get("σ", set()) | out.get("ς", set()) | {"ς", "Σ"}
    out["ς"] = out["σ"]
    return out


GREEK = _greek_variants()


def fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower()


def greek_regex(word: str) -> str:
    """Each Greek letter matches every accented, breathing, iota-subscript and case form
    (precomposed or followed by combining marks); other characters match themselves."""
    out = []
    for ch in fold(word):
        if ch in GREEK:
            out.append("[" + "".join(sorted(GREEK[ch])) + r"]\p{M}*")
        else:
            out.append(re.escape(ch))
    return "".join(out)


# ---------------------------------------------------------------- front matter, citation

def front(path: Path) -> dict:
    meta = {}
    with path.open(encoding="utf-8") as f:
        if f.readline().rstrip("\n") != "---":
            return meta
        for line in f:
            line = line.rstrip("\n")
            if line == "---":
                break
            k, _, v = line.partition(": ")
            try:
                meta[k] = json.loads(v)
            except ValueError:
                meta[k] = v
    return meta


def lib_files(lib: Path = LIB) -> list[Path]:
    return sorted(p for p in lib.rglob("*.md")
                  if p.name != "INDEX.md" and ".greek-folded" not in p.parts)


def path_key(p: str) -> str:
    """A library path compared without letter case or Unicode form: the index can hold
    `Padre Nostro/…` for a file that sits in the folder `Padre nostro` (two source folders
    that differ only in case share one folder on macOS)."""
    return unicodedata.normalize("NFC", p).casefold()


_FOLDED: dict[Path, dict[str, Path]] = {}


def lib_path(root: Path, rel: str) -> Path:
    """`root / rel`; on a case-sensitive disk, the file whose path differs only in case."""
    f = root / rel
    if f.exists():
        return f
    k = path_key(f.as_posix())
    if k not in _FOLDED.get(root, {}):
        _FOLDED[root] = {path_key(p.as_posix()): p for p in (root / "library").rglob("*.md")}
    return _FOLDED[root].get(k, f)


def year_bounds(rng: str | None) -> tuple[int, int] | None:
    """`--year` forms: `1980` (that year), `1980-1999`, `1980-` (1980 and later), `-1900`
    (up to 1900); an en or em dash, `..` or `to` work like `-`, spaces are ignored. None when
    there is no range. P6.1b: `1980-` used to mean 1980 only."""
    if rng is None or not str(rng).strip():
        return None
    s = re.sub(r"\s+", "", str(rng)).replace("–", "-").replace("—", "-").replace("..", "-")
    s = re.sub(r"(?i)to", "-", s)
    if "-" not in s:
        if not re.fullmatch(r"\d{1,4}", s):
            raise ValueError(f"bad year range {rng!r}")
        return int(s), int(s)
    lo, _, hi = s.partition("-")
    if not re.fullmatch(r"\d{0,4}", lo) or not re.fullmatch(r"\d{0,4}", hi) or not (lo or hi):
        raise ValueError(f"bad year range {rng!r}")
    return int(lo or 0), int(hi or 9999)


def year_ok(y, rng: str | None) -> bool:
    b = year_bounds(rng)
    if b is None:
        return True
    m = re.search(r"\d{4}", str(y or ""))
    if not m:
        return False
    return b[0] <= int(m.group()) <= b[1]


def genre_ok(m: dict, genre: str | None) -> bool:
    """`--genre Fathers` / `patristic` / `translator` …: any of the file's genres (P6.0e)."""
    if not genre:
        return True
    import frontmeta
    want = {frontmeta.genre_value(g) or g.strip().lower() for g in genre.split(",")}
    return bool(want & set(m.get("genre") or []))


def select(gospel=None, lang=None, author=None, year=None, pipeline=None, lib: Path = LIB,
           genre=None, library=None, run=None) -> list[Path]:
    out = []
    for p in lib_files(lib):
        m = front(p)
        if not genre_ok(m, genre):
            continue
        if library and (m.get("library") or "v0") != library:
            continue
        if run and not str(m.get("run_id") or "").startswith(run):
            continue
        if gospel and not any(gospel.lower() in g.lower() for g in m.get("gospel") or []):
            continue
        if lang and (m.get("lang") or "") != lang:
            continue
        if author and not any(re.search(r"\b" + re.escape(fold(author)), fold(a))
                              for a in (m.get("author") or []) + (m.get("editor") or [])):
            continue
        if pipeline and not str(m.get("pipeline") or "").startswith(pipeline):
            continue
        if not year_ok(m.get("year"), year):
            continue
        out.append(p)
    return out


def page_at(path: Path, line_no: int) -> tuple[str | None, int | None, list[str]]:
    """Printed page, pdf page and flags of the marker above line `line_no` (1-based)."""
    printed, pdf, flags = None, None, []
    with path.open(encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if i > line_no:
                break
            if line.startswith("<!-- p."):
                m = MARKER_RE.match(line.rstrip("\n"))
                if m:
                    printed, pdf = m.group(1) or None, int(m.group(2))
                    flags = [x.strip() for x in m.group(3).split("|") if x.strip()]
    return printed, pdf, flags


def citation(path: Path, line_no: int) -> str:
    m = front(path)
    printed, pdf, flags = page_at(path, line_no)
    au = "; ".join(m.get("author") or m.get("editor") or []) or "[anon.]"
    title = m.get("title") or path.stem
    if m.get("subtitle"):
        title += f". {m['subtitle']}"
    vol = f", vol. {m['volume']}" if m.get("volume") else ""
    pg = f", p. {printed}" if printed else (", p. [unknown]" if pdf else "")
    where = f"{m.get('source')}" + (f", pdf p. {pdf}" if pdf else "")
    warn = " (printed page inferred)" if "inferred" in flags else ""
    return f"{au}, {title}{vol} ({m.get('year') or 'n.d.'}){pg}{warn} [{where}]"


# ---------------------------------------------------------------- find

def contains(r, osis: str, chapter: int, verse: int | None) -> bool:
    if r.book != osis or r.chapter is None:
        return False
    ec = r.end_chapter or r.chapter
    if not (r.chapter <= chapter <= ec):
        return False
    if verse is None or r.verse is None:
        return True
    start = r.verse if r.chapter == chapter else 1
    if r.end_verse is not None:
        end = r.end_verse if ec == chapter else 999
    elif r.ff:                       # `f.` / `s.`: one more verse; `ff.` / `ss.` / `sqq.`: up to 5
        many = re.search(r"(ff|ss|sqq|sgg)\.?\s*$", r.text)
        end = r.verse + (5 if many else 1)
    else:
        end = r.verse if r.chapter == chapter and ec == chapter else 999
    return start <= verse <= end


def rg_path() -> str | None:
    """ripgrep: $RG when set, else PATH (`rg.exe` on Windows), else the usual install places
    (Homebrew, winget, Scoop, Cargo; oscompat.find_exe). BIBLICA_NO_RG=1 forces Python re."""
    if os.environ.get("BIBLICA_NO_RG") == "1":
        return None
    return find_exe("rg", "RG")


def grep(pat: str, files: list[Path], max_count: int | None = None, threads: int | None = None,
         multiline: bool = False):
    """(path, line number, line) for every line matching `pat`: rg when it is on PATH (or
    $RG), else Python's re (same pattern; slower, about 1 s per 100 MB). `max_count` stops
    after that many matching lines per file (rg `-m`); `threads` caps rg's threads (`-j`);
    `multiline` lets whitespace classes cross line ends (rg `-U`; the Python fallback stays line by line)."""
    rg = rg_path()
    if rg:
        cap = ((["-m", str(max_count)] if max_count else []) + (["-j", str(threads)] if threads else [])
               + (["-U"] if multiline else []))
        fixed = [rg, "--json", *cap, "-e", pat, "--"]
        # one rg per batch: a Windows command line holds at most 32,767 characters, and the
        # library's 520 file paths are longer than that (P8.5a)
        for batch in argv_batches(fixed, [str(p) for p in files]):
            if not batch:
                continue
            proc = subprocess.run(fixed + batch, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            if proc.returncode == 2:            # a bad pattern or an unreadable file: say so, the
                why = proc.stderr.strip().split("\n")        # hits below may not be all of them
                print(f"libsearch: rg failed, hits are missing: {' '.join(why)[:300]}", file=sys.stderr)
            for line in filter(None, proc.stdout.split("\n")):    # a line may hold U+2028 or U+0085
                ev = json.loads(line)
                if ev["type"] == "match":
                    d = ev["data"]
                    yield (Path(d["path"].get("text") or d["path"].get("bytes", "")), d["line_number"],
                           d["lines"].get("text") or "")
        return
    rx = re.compile(pat)
    for p in files:
        n = 0
        with p.open(encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                if rx.search(line):
                    yield p, i, line
                    n += 1
                    if max_count and n >= max_count:
                        break


def cmd_find(a) -> int:
    from bibleref import find_refs
    osis, ch, v = parse_ref(a.ref)
    files = select(a.gospel, a.lang, a.author, a.year, genre=a.genre, library=a.library, run=a.run)
    if not files:
        print("no files match the filters", file=sys.stderr)
        return 1
    pat = ref_regex(osis, ch, None, a.ocr)
    hits = 0
    langs: dict[Path, str | None] = {}
    for path, ln, text in grep(pat, files):
        if path not in langs:
            langs[path] = front(path).get("lang")
        refs = [r for r in find_refs(text, lang=langs[path]) if contains(r, osis, ch, v)
                and (not a.start or (r.chapter == ch and (v is None or r.verse == v)))]
        if not refs:
            continue
        hits += 1
        rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        print(f"{rel}:{ln}: {', '.join(r.text for r in refs)}")
        print(f"    {text.strip()[:200]}")
        print(f"    -> {citation(path, ln)}")
        if hits >= a.n:
            break
    print(f"# {hits} hits shown for {osis}.{ch}{'.' + str(v) if v else ''} in {len(files)} files", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("ref")
    r.add_argument("ref")
    r.add_argument("--ocr", action="store_true")
    g = sub.add_parser("greek")
    g.add_argument("word")
    c = sub.add_parser("cite")
    c.add_argument("where", help="FILE:LINE (as rg -n prints it)")
    for name in ("files", "find", "grep"):
        s = sub.add_parser(name)
        if name == "grep":
            s.add_argument("pattern", help="regex (Rust syntax with rg, Python re otherwise)")
            s.add_argument("-n", type=int, default=50)
            s.add_argument("--greek", action="store_true", help="pattern is one Greek word: accent-insensitive")
        if name == "find":
            s.add_argument("ref")
            s.add_argument("--ocr", action="store_true")
            s.add_argument("-n", type=int, default=20)
            s.add_argument("--start", action="store_true",
                           help="only references that start at the verse (no wider ranges)")
        s.add_argument("--gospel")
        s.add_argument("--lang")
        s.add_argument("--author")
        s.add_argument("--year", help="1980 or 1980-1999")
        s.add_argument("--genre", help="exegetical, patristic (Fathers), \"translator's handbook\" "
                                       "(translator), background, homiletic, devotional, study, thesis, \"bible text\"; "
                                       "comma for any of several")
        s.add_argument("--library", help="generation: v1 (after P5) or v0")
        s.add_argument("--run", help="run_id prefix, e.g. 2026-11-24-p5")
        if name == "files":
            s.add_argument("--pipeline")
            s.add_argument("-0", dest="nul", action="store_true", help="NUL-separated (for xargs -0)")
    a = ap.parse_args(argv)
    if a.cmd == "ref":
        osis, ch, v = parse_ref(a.ref)
        print(ref_regex(osis, ch, v, a.ocr))
    elif a.cmd == "greek":
        print(greek_regex(a.word))
    elif a.cmd == "cite":
        f, _, ln = a.where.rpartition(":")
        print(citation(Path(f), int(ln)))
    elif a.cmd == "files":
        ps = select(a.gospel, a.lang, a.author, a.year, a.pipeline, genre=a.genre, library=a.library,
                    run=a.run)
        sys.stdout.write(("\0" if a.nul else "\n").join(str(p.relative_to(ROOT)) for p in ps)
                         + ("\0" if a.nul else "\n") if ps else "")
    elif a.cmd == "find":
        return cmd_find(a)
    elif a.cmd == "grep":
        files = select(a.gospel, a.lang, a.author, a.year, genre=a.genre, library=a.library, run=a.run)
        pat = greek_regex(a.pattern) if a.greek else a.pattern
        if a.greek and not rg_path():
            pat = pat.replace(r"\p{M}*", "[\u0300-\u036f]*")      # Python re has no \p{M}
        for k, (path, ln, text) in enumerate(grep(pat, files)):
            if k >= a.n:
                break
            rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
            print(f"{rel}:{ln}: {text.strip()[:200]}\n    -> {citation(path, ln)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
