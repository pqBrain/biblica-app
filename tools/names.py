# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Bible proper names in the UBKT 2025 standard (P8.6, decision 0070).

The table ``data/names/ubkt-2025.tsv`` (built by ``tools/corpus/names_ubkt.py``) holds one row per
entry of the Ủy ban Kinh Thánh handbook (28.06.2025): the UBKT form, the old Vietnamese form
(CGKPV), Hebrew/Greek, Latin, English and French. This module turns any of those forms, with
or without hyphens, spaces or diacritics, into the UBKT form.

    from names import lookup, to_ubkt, find_in_text
    to_ubkt("Gia-cô-bê")                 # 'Giacôbê'
    to_ubkt("James")                     # 'Giacôbê'
    lookup("Judas")                      # several persons: each Match keeps its reference
    find_in_text("Ông Phao-lô ở Ê-phê-xô")  # spans with the UBKT form

    uv run tools/names.py lookup Phao-lô
    uv run tools/names.py scan docs/*.vi.md      # old forms in Vietnamese text (lint)

A name can belong to several persons or places (the handbook numbers them: "Giu-đa 1..12").
Most share one UBKT form; when they do not, ``to_ubkt`` picks by ``ref`` (a UBKT book
abbreviation such as "Mt" or an OSIS book such as "Matt") and otherwise returns the form of
most entries. ``lookup`` returns every candidate so a caller can choose.
"""
from __future__ import annotations

import csv
import functools
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REL = Path("data") / "names" / "ubkt-2025.tsv"
TSV = ROOT / REL
BOOKS = ROOT / "data" / "names" / "ubkt-books.tsv"
OLD_FORMS = ROOT / "data" / "names" / "old-forms.tsv"

# Columns searched, best first. CGKPV and UBKT are Vietnamese; the rest are other languages.
COLUMNS = ("ubkt", "ubkt_alt", "cgkpv", "latin", "english", "french", "hebrew_greek")


@dataclass(frozen=True)
class Entry:
    id: str
    ubkt: str
    cgkpv: str
    homonym: str
    description: str
    refs: str
    ref_book: str
    ref: str
    hebrew_greek: str
    latin: str
    english: str
    french: str
    ubkt_alt: str = ""
    ubkt_note: str = ""

    @property
    def first_ref(self) -> str:
        return f"{self.ref_book} {self.ref}".strip()

    def brief(self) -> dict:
        d = {"ubkt": self.ubkt, "old": self.cgkpv, "ref": self.first_ref}
        for k in ("homonym", "description", "ubkt_alt", "ubkt_note"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        d["en"] = self.english
        return d


@dataclass(frozen=True)
class Match:
    entry: Entry
    column: str  # which column matched
    level: int  # 0 exact (case and spacing aside), 1 without separators, 2 without diacritics


@dataclass
class Index:
    entries: list[Entry]
    keys: list[dict[str, list[tuple[Entry, str]]]] = field(default_factory=lambda: [{}, {}, {}])
    ubkt_forms: set[str] = field(default_factory=set)


# ---------------------------------------------------------------- normalisation

_GREEK_HEBREW_MARKS = re.compile(r"[֑-ׇ̀-ͯՙ՚᾽-῿ʼʽ’']")


def _strip_marks(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    s = _GREEK_HEBREW_MARKS.sub("", s)
    return unicodedata.normalize("NFC", s).replace("đ", "d").replace("Đ", "D").replace("ς", "σ")


def _base(s: str) -> str:
    s = unicodedata.normalize("NFC", s).replace("\xa0", " ")
    s = re.sub(r"\([^)]*\)", " ", s)  # "Tabor (đã quen)", "Ho (núi)"
    return s.casefold()


def key(s: str, level: int = 0) -> str:
    """Lookup key. 0: casefold, hyphens and spaces as one space. 1: no separators.
    2: no separators and no diacritics (Vietnamese tones, Greek accents, Hebrew points)."""
    s = _base(s)
    s = re.sub(r"[\s\-‐‑–—_.]+", " ", s).strip()
    if level >= 1:
        s = s.replace(" ", "")
    if level >= 2:
        s = _strip_marks(s)
    return s


def _variants(col: str, value: str) -> list[str]:
    if not value:
        return []
    if col in ("english", "french", "latin"):
        return [v for v in re.split(r"\s*[,;/]\s*", value) if v]
    if col == "hebrew_greek":
        # Hebrew and Greek sometimes sit in one cell with no space: "הֹדּוּΙνδος".
        return [m.group(0) for m in re.finditer(r"[֐-׿\s]+|[Ͱ-Ͽἀ-῿\s]+", value) if m.group(0).strip()]
    return [value]


# ---------------------------------------------------------------- loading


DATA_ROOT: Path | None = None  # set by biblica_mcp to its current data root (P8.5a reload)


def table_path() -> Path | None:
    """The handbook table: BIBLICA_NAMES, else the repo's data/names, else the data root
    (DATA_ROOT or BIBLICA_DATA, where the PC gets it with the data release: the public app repo
    does not carry the handbook, decision 0070). None when there is none."""
    import os
    roots = [DATA_ROOT, os.environ.get("BIBLICA_DATA")]
    for p in (os.environ.get("BIBLICA_NAMES"), TSV, *(Path(r) / REL for r in roots if r)):
        if p and Path(p).is_file():
            return Path(p)
    return None


def available() -> bool:
    return table_path() is not None


def load(path: str | None = None) -> Index:
    """The index of the handbook table; empty (every lookup None) when the table is missing."""
    p = path or table_path()
    return _load(str(p) if p else "")


@functools.lru_cache(maxsize=4)
def _load(path: str) -> Index:
    if not path:
        return Index([])
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    entries = []
    for r in rows:
        if not r["ubkt"]:
            continue
        entries.append(Entry(
            id=r["id"], ubkt=r["ubkt"], cgkpv=r["cgkpv"], homonym=r["homonym"],
            description=r["description"], refs=r["refs"], ref_book=r["ref_book"], ref=r["ref"],
            hebrew_greek=r["hebrew_greek"], latin=r["latin"], english=r["english"],
            french=r["french"], ubkt_alt=r["ubkt_alt"], ubkt_note=r["ubkt_note"],
        ))
    idx = Index(entries)
    for e in entries:
        idx.ubkt_forms.add(key(e.ubkt))
        if e.ubkt_alt:
            idx.ubkt_forms.add(key(e.ubkt_alt))
        for col in COLUMNS:
            for v in _variants(col, getattr(e, col)):
                for lvl in range(3):
                    k = key(v, lvl)
                    if k:
                        idx.keys[lvl].setdefault(k, []).append((e, col))
    return idx


@functools.lru_cache(maxsize=1)
def book_table() -> dict[str, dict]:
    """UBKT book abbreviation -> {osis, name, old}. From data/names/ubkt-books.tsv."""
    with BOOKS.open(encoding="utf-8", newline="") as f:
        return {r["abbr"]: r for r in csv.DictReader(f, delimiter="\t")}


def _osis_of(book: str) -> str:
    """OSIS book of a UBKT abbreviation ("2 Sb" -> "2Chr") or of an OSIS id itself."""
    b = re.sub(r"^([1-4])\s*", r"\1 ", book.strip())
    t = book_table()
    if b in t:
        return t[b]["osis"]
    if b == "Ôv":
        return "Obad"
    return book.replace(" ", "")


# ---------------------------------------------------------------- lookup


def lookup(form: str, *, columns: tuple[str, ...] = COLUMNS, max_level: int = 2) -> list[Match]:
    """Every entry whose form in ``columns`` matches ``form``, at the strictest level that
    finds any. Matches on the UBKT and CGKPV columns come before other languages."""
    idx = load()
    for lvl in range(max_level + 1):
        hits = idx.keys[lvl].get(key(form, lvl), [])
        hits = [(e, c) for e, c in hits if c in columns]
        if hits:
            order = {c: i for i, c in enumerate(COLUMNS)}
            seen, out = set(), []
            for e, c in sorted(hits, key=lambda h: order[h[1]]):
                if e.id not in seen:
                    seen.add(e.id)
                    out.append(Match(e, c, lvl))
            return out
    return []


def to_ubkt(form: str, ref: str | None = None, *, columns: tuple[str, ...] = COLUMNS) -> str | None:
    """The UBKT form of ``form``, or None when the handbook does not have it.

    ``ref`` (e.g. "Mt 10,3", "Matt", "2 Sb") breaks ties between different persons whose
    UBKT forms differ: the entry whose references name that book wins."""
    ms = lookup(form, columns=columns)
    if not ms:
        return None
    forms = Counter(m.entry.ubkt for m in ms)
    if len(forms) == 1:
        return ms[0].entry.ubkt
    if ref:
        book = re.match(r"\s*((?:[1-4]\s?)?[^\W\d_]+)", ref)
        osis = _osis_of(book.group(1)) if book else ""
        for m in ms:
            books = {_osis_of(b) for b in re.findall(r"(?:^|;\s*)((?:[1-4] )?[A-ZĐÔ][a-zđ]{0,3}) ?\d", m.entry.refs)}
            if osis in books:
                return m.entry.ubkt
    # A match on the Vietnamese columns beats a foreign-language one.
    return _majority([m for m in ms if m.column == ms[0].column])


def _majority(ms: list[Match]) -> str:
    """The UBKT form of most matches; a gentilic ("Người Nazaret") only when nothing else."""
    c = Counter(m.entry.ubkt for m in ms)
    return max(c, key=lambda u: (not u.startswith("Người "), c[u], -list(c).index(u)))


def is_ubkt(form: str) -> bool:
    return key(form) in load().ubkt_forms


# ---------------------------------------------------------------- text

# A Vietnamese name: one or more capitalised syllables joined by hyphens or spaces.
_SYL = r"[A-ZÀ-ỸĐ][a-zà-ỹđ]*"
_NAME_RE = re.compile(rf"(?<![\w-]){_SYL}(?:(?:-|\s)(?:{_SYL}|[a-zà-ỹđ]+(?=-)))*(?:-[a-zà-ỹđ]+)*(?![\w-])")


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    text: str
    ubkt: str
    entries: tuple[Entry, ...]

    @property
    def old(self) -> bool:
        return key(self.text) != key(self.ubkt)


def find_in_text(text: str, *, columns: tuple[str, ...] = ("cgkpv", "ubkt", "ubkt_alt"),
                 max_words: int = 4) -> list[Span]:
    """Names of the handbook in ``text`` (longest match first), each with its UBKT form.

    By default only the Vietnamese columns are matched (exact, case and separators aside),
    which is what a lint of Vietnamese text needs. Pass more columns for foreign text."""
    out: list[Span] = []
    for m in _NAME_RE.finditer(text):
        words = re.split(r"(\s+)", m.group(0))
        toks = words[::2]
        seps = words[1::2]
        i, pos = 0, m.start()
        offs = []
        p = m.start()
        for j, t in enumerate(toks):
            offs.append(p)
            p += len(t) + (len(seps[j]) if j < len(seps) else 0)
        while i < len(toks):
            found = None
            for n in range(min(max_words, len(toks) - i), 0, -1):
                s, e = offs[i], offs[i + n - 1] + len(toks[i + n - 1])
                cand = text[s:e]
                ms = lookup(cand, columns=columns, max_level=0)
                if ms:
                    found = (n, s, e, cand, ms)
                    break
            if found:
                n, s, e, cand, ms = found
                ub = _majority(ms)
                if key(cand) in load().ubkt_forms:
                    ub = cand
                out.append(Span(s, e, cand, ub, tuple(x.entry for x in ms)))
                i += n
            else:
                i += 1
    return out


def glossary(text: str, *, limit: int = 40, foreign: bool = True) -> list[dict]:
    """Entries for the names in ``text`` (Vietnamese and, with ``foreign``, English, Latin,
    French forms), at most ``limit``, one per UBKT form: what a prompt needs, not the list."""
    cols = COLUMNS[:-1] if foreign else ("cgkpv", "ubkt", "ubkt_alt")
    seen: dict[str, dict] = {}
    for sp in find_in_text(text, columns=cols):
        if len(sp.text) < 3 or sp.ubkt in seen:
            continue
        e = sp.entries[0]
        seen[sp.ubkt] = {"form": sp.text, "ubkt": sp.ubkt, "old": e.cgkpv,
                         "en": e.english, "ref": e.first_ref}
        if len(seen) >= limit:
            break
    return list(seen.values())


def glossary_line(text: str, limit: int = 40) -> str:
    """One compact line for a system prompt: "Phao-lô/Paul → Phaolô; …"."""
    g = glossary(text, limit=limit)
    parts = []
    for d in g:
        src = d["form"] if key(d["form"]) != key(d["ubkt"]) else d["old"]
        if key(src) == key(d["ubkt"]):
            continue
        parts.append(f"{src} → {d['ubkt']}")
    return "; ".join(parts)


# ---------------------------------------------------------------- lint

@functools.lru_cache(maxsize=1)
def old_forms() -> dict[str, str]:
    """Old form -> UBKT form for the lint: every hyphenated CGKPV form that is not itself a
    UBKT form of some entry, plus the curated list in data/names/old-forms.tsv (Protestant
    and older Catholic spellings without hyphens, book names)."""
    idx = load()
    out: dict[str, str] = {}
    by_old: dict[str, Counter] = {}
    for e in idx.entries:
        if "-" in e.cgkpv and key(e.cgkpv) not in idx.ubkt_forms:
            by_old.setdefault(e.cgkpv.split(" (")[0], Counter())[e.ubkt] += 1
    for k, c in by_old.items():
        out[k] = c.most_common(1)[0][0]
    if OLD_FORMS.exists():
        with OLD_FORMS.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader((ln for ln in f if not ln.startswith("#")), delimiter="\t"):
                out[r["old"]] = r["ubkt"]
    return out


@functools.lru_cache(maxsize=1)
def _old_re() -> re.Pattern:
    forms = sorted(old_forms(), key=len, reverse=True) or ["\uffff"]
    alt = "|".join(re.escape(f) for f in forms)
    return re.compile(rf"(?<![\w-])(?:{alt})(?![\w-])")


def scan(text: str) -> list[tuple[int, str, str]]:
    """(offset, old form, UBKT form) for each old form in Vietnamese ``text``."""
    of = old_forms()
    return [(m.start(), m.group(0), of[m.group(0)]) for m in _old_re().finditer(text)]


def _line_col(text: str, off: int) -> int:
    return text.count("\n", 0, off) + 1


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="UBKT 2025 Bible names")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("lookup", help="UBKT form and candidates of a name")
    a.add_argument("form", nargs="+")
    a.add_argument("--ref")
    a.add_argument("--json", action="store_true")
    s = sub.add_parser("scan", help="old forms in Vietnamese files (lint)")
    s.add_argument("files", nargs="+", type=Path)
    g = sub.add_parser("glossary", help="names in a text, as a prompt line")
    g.add_argument("text")
    args = ap.parse_args(argv)
    if args.cmd == "lookup":
        form = " ".join(args.form)
        ms = lookup(form)
        res = {"form": form, "ubkt": to_ubkt(form, args.ref),
               "candidates": [dict(m.entry.brief(), column=m.column, level=m.level) for m in ms]}
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=1))
        else:
            print(f"{form} → {res['ubkt']}")
            for c in res["candidates"][:20]:
                print("  ", c["ubkt"], "|", c["old"], c.get("homonym", ""), "|", c["ref"], "|",
                      c.get("description", ""), f"[{c['column']}/{c['level']}]")
        return 0 if ms else 1
    if args.cmd == "glossary":
        print(glossary_line(args.text))
        return 0
    bad = 0
    for p in args.files:
        t = p.read_text(encoding="utf-8")
        for off, old, new in scan(t):
            bad += 1
            print(f"{p}:{_line_col(t, off)}: {old} → {new}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
