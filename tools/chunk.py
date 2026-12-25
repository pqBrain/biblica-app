# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Turn book JSON into search chunks (P6.2, docs/schema.md "Search chunks", decision 0016).

    uv run tools/chunk.py build build/books/*.json                 # -> build/render/chunks/
    uv run tools/chunk.py build --books-dir build/pilot/books --out build/pilot/render/chunks
    uv run tools/chunk.py check build/books/a8982d05c172.json      # invariants on the output
    uv run tools/chunk.py stats                                     # numbers for report.md

The only input is a book JSON file (docs/book.schema.json). Engine outputs are never read, so
the chunker works the same for OCR, text-layer, DOCX or open-text books. Bible knowledge is
data: one pericope table per Bible book (`data/pericopes/<OSIS book>.csv`), one table of
Gospel parallels (`data/parallels.csv`) and the rules in `data/chunk_rules.json` (heading words
per language, sizes, kinds). A new Gospel or a new language is a new row or file there.

How a book is cut:

1. Blocks are read in order. Running headers and page numbers are left out; every other block
   lands in exactly one chunk (`text_errors` checks it word by word; `build` stops on a loss).
2. **Sections** start at headings. A heading run (consecutive headings) closes the current
   piece and updates a heading stack; the nearest heading that matches a kind rule gives the
   section its kind (introduction, excursus, bibliography, index, notes, front matter), else
   `commentary` once the commentary on the Bible text has started and `introduction` before.
3. **Pericopes**: a heading run that cites a verse range of the commented book (`4:26-34 The
   mystery of the buried seed`) sets the passage; a chapter heading (`MARK 4`, `CHAPTER 13`)
   sets the chapter only. In verse-by-verse commentaries a paragraph opening with a verse
   number (`15. Is waxed gross`) starts a new piece when it enters a new pericope of the table.
   A piece with no passage from a heading or cue takes the table pericope most cited in it.
4. **Size**: pieces under `tokens.min` merge into the next piece of the same chapter and kind;
   pieces over `tokens.max` split at paragraph boundaries, never after a heading and never
   between two blocks of one sentence (a block that does not end a sentence, or a next block
   starting in lower case). A single paragraph over the maximum stays whole.
5. Footnotes become `footnote` chunks next to the chunk that calls them (`parent_id`).

Every chunk carries `parent_id` (the pericope-level piece it came from, equal to `chunk_id`
when the piece fits in one chunk; for a footnote chunk, the calling chunk), `section_id`,
pages, printed pages, boxes, OSIS refs, pericope, parallels, language, worst page quality,
review flags and `context` (author, title, section, passage) to prefix when embedding.

Reruns are byte-identical. `<book_id>.manifest.json` beside the chunks records the book JSON
hash, `chunker_version`, the hash of the rules and tables and of the review state, so a
rerun skips books whose inputs did not change.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sqlite3
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bibleref import VERSES, find_refs, valid as verse_valid  # noqa: E402
from book_json import CANON_POS  # noqa: E402

CHUNKER_VERSION = "1"
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RULES_PATH = DATA / "chunk_rules.json"
PERICOPE_DIR = DATA / "pericopes"
PARALLELS_PATH = DATA / "parallels.csv"
DEFAULT_OUT = ROOT / "build" / "render" / "chunks"
DEFAULT_LEDGER = ROOT / "build" / "ledger.sqlite"
CHUNK_SCHEMA_PATH = ROOT / "docs" / "chunk.schema.json"

KINDS = ["commentary", "introduction", "excursus", "footnote", "bibliography", "index",
         "front_matter"]
HEADINGS = {"heading", "pericope_heading"}
OSIS_RE = re.compile(r"^([1-4]?[A-Z][A-Za-z]+)\.(\d+)(?:\.(\d+))?"
                     r"(?:-([1-4]?[A-Z][A-Za-z]+)\.(\d+)(?:\.(\d+))?)?$")
GREEK_RE = re.compile(r"[Ͱ-Ͽἀ-῿]")
HEBREW_RE = re.compile(r"[֐-׿]")
WORD_RE = re.compile(r"\w+")
PUNCT_RE = re.compile(r"[^\w\s]")
SENT_SPLIT_RE = re.compile(r"(?<=[.?!…])[\"”’»)\]]*\s+(?=[\"“«(\[]?[^\W\d_])")
SENT_END_RE = re.compile(r"[.?!:;…\"”’»)\]]$")
LETTER_RE = re.compile(r"[^\W\d_]")


# ---------------------------------------------------------------------------------------------
# Helpers

def est_tokens(text: str) -> int:
    """Token estimate: 1.3 per word plus 1 per punctuation mark (close to BPE on prose)."""
    return math.ceil(1.3 * len(WORD_RE.findall(text)) + len(PUNCT_RE.findall(text)))


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def parse_osis(s: str):
    """(book, (ch, v), (ch, v)) for a reference inside one book; v=0/999 for whole chapters.
    None for a cross-book range or a malformed string."""
    m = OSIS_RE.match(s)
    if not m:
        return None
    b1, c1, v1, b2, c2, v2 = m.groups()
    if b2 and b2 != b1:
        return None
    c1 = int(c1)
    start = (c1, int(v1) if v1 else 0)
    if b2:
        end = (int(c2), int(v2) if v2 else 999)
    else:
        end = (c1, int(v1) if v1 else 999)
    return b1, start, end


def osis_ok(s: str) -> bool:
    """Well-formed OSIS whose chapters and verses exist (bibleref counts)."""
    m = OSIS_RE.match(s)
    if not m:
        return False
    b1, c1, v1, b2, c2, v2 = m.groups()
    if b1 not in CANON_POS or (b2 and b2 not in CANON_POS):
        return False
    if not verse_valid(b1, int(c1), int(v1) if v1 else None):
        return False
    return not b2 or verse_valid(b2, int(c2), int(v2) if v2 else None)


def fmt_osis(book: str, start, end) -> str:
    (c1, v1), (c2, v2) = start, end
    if v1 == 0 and v2 == 999:
        return f"{book}.{c1}" if c1 == c2 else f"{book}.{c1}-{book}.{c2}"
    if (c1, v1) == (c2, v2):
        return f"{book}.{c1}.{v1}"
    return f"{book}.{c1}.{v1}-{book}.{c2}.{v2}"


def readable(osis: str | None) -> str | None:
    """Mark.4.26-Mark.4.34 -> 'Mark 4:26-34'."""
    if not osis:
        return None
    p = parse_osis(osis)
    if not p:
        return osis
    book, (c1, v1), (c2, v2) = p
    if v1 == 0:
        return f"{book} {c1}" if c1 == c2 else f"{book} {c1}-{c2}"
    if (c1, v1) == (c2, v2):
        return f"{book} {c1}:{v1}"
    if c1 == c2:
        return f"{book} {c1}:{v1}-{v2}"
    return f"{book} {c1}:{v1}-{c2}:{v2}"


def ref_sort_key(osis: str):
    p = parse_osis(osis)
    book = osis.split(".")[0]
    if p:
        return (CANON_POS.get(book, 999), p[1], p[2], osis)
    return (CANON_POS.get(book, 999), (0, 0), (0, 0), osis)


def sort_refs(refs) -> list[str]:
    return sorted(set(refs), key=ref_sort_key)


def overlaps(a, b) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


# ---------------------------------------------------------------------------------------------
# Data: rules, pericope tables, parallels

def load_rules(path: Path = RULES_PATH) -> dict:
    r = json.loads(path.read_text(encoding="utf-8"))
    flags = re.IGNORECASE
    r["_heading_kind"] = [(kind, re.compile(rf"^(?:{p})$", flags))
                          for kind, pats in r["heading_kind"].items() if not kind.startswith("_")
                          for p in pats]
    r["_chapter"] = [re.compile(rf"^(?:{p})$", flags) for p in r["chapter_heading"]["patterns"]]
    r["_cue"] = [re.compile(p) for p in r["verse_cue"]["patterns"]]
    r["_range"] = [re.compile(p, flags) for p in r["bare_range"]["patterns"]]
    return r


@dataclass
class Pericope:
    id: str
    book: str
    start: tuple
    end: tuple
    title: str

    @property
    def osis(self) -> str:
        return fmt_osis(self.book, self.start, self.end)


@dataclass
class Bible:
    """Pericope tables (one per Bible book) and the Gospel parallels table."""
    pericopes: dict = field(default_factory=dict)     # book -> [Pericope] in order
    parallels: list = field(default_factory=list)     # [(id, title, {book: [(start, end)]}, {book: [osis]})]

    @classmethod
    def load(cls, pericope_dir: Path = PERICOPE_DIR, parallels: Path = PARALLELS_PATH) -> "Bible":
        bib = cls()
        for f in sorted(pericope_dir.glob("*.csv")):
            rows = []
            with f.open(encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    s, e = parse_osis(r["start"]), parse_osis(r["end"])
                    rows.append(Pericope(r["id"], s[0], s[1], e[2], r["title"]))
            bib.pericopes[f.stem] = rows
        if parallels.exists():
            with parallels.open(encoding="utf-8", newline="") as fh:
                rd = csv.DictReader(fh)
                books = [c for c in rd.fieldnames if c not in ("id", "title")]
                for r in rd:
                    spans, osis = {}, {}
                    for b in books:
                        for ref in filter(None, (x.strip() for x in (r[b] or "").split(";"))):
                            p = parse_osis(ref)
                            spans.setdefault(b, []).append((p[1], p[2]))
                            osis.setdefault(b, []).append(ref)
                    bib.parallels.append((r["id"], r["title"], spans, osis))
        return bib

    def at(self, book: str, ch: int, v: int) -> Pericope | None:
        for p in self.pericopes.get(book, []):
            if p.start <= (ch, v) <= p.end:
                return p
        return None

    def overlapping(self, osis: str) -> list[Pericope]:
        p = parse_osis(osis)
        if not p or p[1][1] == 0:          # whole chapters: too broad to normalise
            return []
        return [x for x in self.pericopes.get(p[0], []) if overlaps((x.start, x.end), (p[1], p[2]))]

    def parallels_for(self, osis: str) -> list[dict]:
        p = parse_osis(osis)
        if not p or p[1][1] == 0:
            return []
        out = []
        for pid, _title, spans, refs in self.parallels:
            if any(overlaps(sp, (p[1], p[2])) for sp in spans.get(p[0], [])):
                other = [r for b, rs in refs.items() if b != p[0] for r in rs]
                if other:
                    out.append({"id": pid, "osis": other})
        return out


def data_hash() -> str:
    """Hash of everything besides the book that changes the output: rules, tables, code."""
    h = hashlib.sha256()
    files = [RULES_PATH, PARALLELS_PATH, Path(__file__).resolve()] + sorted(PERICOPE_DIR.glob("*.csv"))
    for f in files:
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


# ---------------------------------------------------------------------------------------------
# Review state (decision 0011 locks; ledger page flags). Optional and read-only.

def review_state(book_id: str, ledger: Path | None, rules: dict) -> dict | None:
    """{"book_locked": bool, "pages": [pdf_page, ...]} or None when no ledger is available."""
    if not ledger or not Path(ledger).exists():
        return None
    con = sqlite3.connect(f"file:{ledger}?mode=ro", uri=True, timeout=30)
    try:
        row = con.execute("""
            SELECT count(*), coalesce(sum(p.status = 'failed'), 0),
                   coalesce(sum(p.status = 'needs_review' AND p.review_status <> 'reviewed'), 0)
            FROM pages p JOIN books b ON b.sha256 = p.sha256
            WHERE b.book_id = ? AND p.status IN ('done', 'failed', 'needs_review')""",
                          (book_id,)).fetchone()
        pages = [r[0] for r in con.execute("""
            SELECT p.pdf_page FROM pages p JOIN books b ON b.sha256 = p.sha256
            WHERE b.book_id = ? AND p.review_status = 'open' ORDER BY p.pdf_page""", (book_id,))]
    except sqlite3.Error:
        return None
    finally:
        con.close()
    n, failed, review = row
    rv = rules["review"]
    locked = bool(n) and (failed / n > rv["book_fail_max"] or review / n > rv["book_review_max"])
    return {"book_locked": locked, "pages": pages}


# ---------------------------------------------------------------------------------------------
# Chunking

@dataclass
class Unit:
    """One block in reading order, with its page."""
    block: dict
    page: dict
    order: int
    span: tuple | None = None           # [start, end) in full_text when only part of the block
    as_heading: bool = False            # a short body block that announces a passage

    @property
    def is_heading(self) -> bool:
        return self.type in HEADINGS or self.as_heading

    @property
    def id(self) -> str:
        return self.block["id"]

    @property
    def type(self) -> str:
        return self.block["type"]

    @property
    def full_text(self) -> str:
        b = self.block
        if b.get("verses"):
            return "\n".join(f"[{v['ref'].split('.', 1)[1].replace('.', ':')}] {v['text']}"
                             for v in b["verses"])
        return b.get("text") or ""

    @property
    def text(self) -> str:
        t = self.full_text
        return t if self.span is None else t[self.span[0]:self.span[1]].strip()


@dataclass
class Piece:
    """A pericope-level run of units before size rules apply."""
    kind: str
    section: list                       # heading texts, outermost first
    section_id: str | None
    chapter: int | None
    pericope: str | None = None
    pericope_source: str | None = None
    label: str | None = None            # passage title from a heading
    units: list = field(default_factory=list)

    def tokens(self) -> int:
        return sum(est_tokens(u.text) for u in self.units)

    def has_text(self) -> bool:
        return any(not u.is_heading for u in self.units)


def heading_kind(text: str, rules: dict) -> str | None:
    t = text.strip().strip(".:;,!?·*—–- ").strip()
    for kind, rx in rules["_heading_kind"]:
        if rx.match(t):
            return kind
    return None


def chapter_of_heading(text: str, rules: dict) -> int | None:
    t = text.strip().strip(".:;,").strip()
    for rx in rules["_chapter"]:
        m = rx.match(t)
        if m:
            n = m.group("n")
            if n.isdigit():
                return int(n)
            from bibleref import roman_to_int
            return roman_to_int(n)
    return None


def verse_cue(text: str, rules: dict) -> int | None:
    for rx in rules["_cue"]:
        m = rx.match(text)
        if m:
            return int(m.group("v"))
    return None


def bare_ranges(text: str, book: str, chapter: int | None, rules: dict) -> list[str]:
    """Verse ranges without a book name in a heading or running header, as OSIS of `book`."""
    out = []
    for rx in rules["_range"]:
        for m in rx.finditer(text):
            g = m.groupdict()
            c = int(g["c"]) if g.get("c") else chapter
            if c is None:
                continue
            v = int(g["v"])
            c2 = int(g["c2"]) if g.get("c2") else c
            v2 = int(g["v2"]) if g.get("v2") else v
            if (c2, v2) < (c, v) or not verse_valid(book, c, v) or not verse_valid(book, c2, v2):
                continue
            out.append(fmt_osis(book, (c, v), (c2, v2)))
        if out:
            return out
    return out


def union_osis(refs: list[str]) -> str | None:
    """Span from the first start to the last end of verse-level refs in one book."""
    parsed = [parse_osis(r) for r in refs]
    parsed = [p for p in parsed if p and p[1][1] != 0]
    if not parsed:
        return None
    book = parsed[0][0]
    same = [p for p in parsed if p[0] == book]
    return fmt_osis(book, min(p[1] for p in same), max(p[2] for p in same))


def norm_title(text: str) -> str:
    return " ".join(re.findall(r"[^\W\d_]+", text.casefold()))


LEAD_REF_RE = re.compile(r"^\s*(?:[1-4]?\s?[A-Za-z]+\.?\s+)?\d+\s?[:,.]\s?\d+"
                         r"(?:\s?[-–]\s?\d+(?:\s?[:,.]\s?\d+)?)?[a-z]?\s*[.,:;]?\s*")


def clean_label(text: str) -> str | None:
    """Passage title from a heading, without its leading reference ('4:26-34 The mystery ...')."""
    t = LEAD_REF_RE.sub("", text.strip(), count=1).strip()
    return t[:80] if len(LETTER_RE.findall(t)) >= 3 else None


def cut_points(units: list[Unit]) -> list[bool]:
    """ok[i]: a chunk may end after unit i (paragraph boundary, not inside a sentence)."""
    ok = []
    for i, u in enumerate(units):
        if u.is_heading:
            ok.append(False)
            continue
        if i + 1 < len(units) and units[i + 1].block is u.block:
            ok.append(True)             # between two sentences of one block
            continue
        t = u.text.rstrip()
        ends = bool(SENT_END_RE.search(t)) or u.type in ("scripture_quote", "table", "list")
        nxt = units[i + 1].text.lstrip() if i + 1 < len(units) else ""
        cont = bool(nxt) and nxt[0].islower()
        ok.append(ends and not cont)
    return ok


def sentence_slices(u: Unit, abbrevs: set) -> list[Unit]:
    """A block cut at its sentence ends into consecutive slices that tile its text."""
    if u.block.get("verses") or u.is_heading:
        return [u]
    t = u.full_text
    cuts = [0]
    for m in SENT_SPLIT_RE.finditer(t):
        word = re.findall(r"[^\W\d_]+\.?$|\d+\.?$", t[max(0, m.start() - 12):m.start()].strip())
        if word and word[-1].rstrip(".").casefold() in abbrevs:
            continue
        cuts.append(m.end())
    cuts.append(len(t))
    cuts = sorted(set(cuts))
    if len(cuts) <= 2:
        return [u]
    return [Unit(u.block, u.page, u.order, (a, b), u.as_heading) for a, b in zip(cuts, cuts[1:])]


def coalesce(units: list[Unit]) -> list[Unit]:
    """Join consecutive slices of one block back into a single unit."""
    out: list[Unit] = []
    for u in units:
        if out and out[-1].block is u.block and out[-1].span and u.span:
            a = out[-1].span[0]
            out[-1] = Unit(u.block, u.page, u.order, (a, u.span[1]), u.as_heading)
        else:
            out.append(u)
    for i, u in enumerate(out):
        if u.span and u.span == (0, len(u.full_text)):
            out[i] = Unit(u.block, u.page, u.order, None, u.as_heading)
    return out


def split_piece(units: list[Unit], tmin: int, tmax: int, abbrevs: set) -> list[list[Unit]]:
    """Split at block boundaries first; a part still over the maximum (one long block, or blocks
    that run on across pages mid-sentence) is split again at sentence ends inside blocks."""
    out = []
    for part in split_units(units, tmin, tmax):
        if sum(est_tokens(u.text) for u in part) <= tmax:
            out.append(part)
            continue
        sliced = [s for u in part for s in sentence_slices(u, abbrevs)]
        out += [coalesce(p) for p in split_units(sliced, tmin, tmax)]
    return out


def split_units(units: list[Unit], tmin: int, tmax: int) -> list[list[Unit]]:
    toks = [est_tokens(u.text) for u in units]
    total = sum(toks)
    if total <= tmax or len(units) == 1:
        return [units]
    n = math.ceil(total / tmax)
    target = total / n
    ok = cut_points(units)
    parts, cur, acc, done = [], [], 0, 0
    for i, u in enumerate(units):
        cur.append(u)
        acc += toks[i]
        done += toks[i]
        rest = total - done
        if i + 1 == len(units) or not ok[i] or rest < tmin / 2:
            continue
        if acc >= target or (acc >= tmin and acc + toks[i + 1] > tmax):
            parts.append(cur)
            cur, acc = [], 0
    if cur:
        parts.append(cur)
    return parts


class Chunker:
    def __init__(self, book: dict, rules: dict, bible: Bible, review: dict | None = None):
        self.doc = book
        self.meta = book["book"]
        self.rules = rules
        self.bible = bible
        self.review = review
        self.covers = list(self.meta.get("covers") or [])
        self.lang = (self.meta.get("lang") or ["und"])
        self.excluded = set(rules["excluded_block_types"])
        self.type_kind = rules["block_type_kind"]
        self.abbrevs = {a.casefold() for a in rules["abbreviations"]}

    # -- pass 1: pieces --------------------------------------------------------------------
    def units(self) -> list[Unit]:
        out, i = [], 0
        for pg in self.doc["pages"]:
            for b in pg["blocks"]:
                out.append(Unit(b, pg, i))
                i += 1
        return out

    def covered_refs(self, u: Unit, chapter: int | None, parse_text: bool) -> list[str]:
        """OSIS refs of the commented book(s) in a block. With parse_text (headings and
        running headers only), refs the book JSON does not carry are read from the text, and
        bare ranges ('1.29–31', '4,26-34', 'verses 1-17' within a known chapter) are accepted."""
        refs = [r["osis"] for r in u.block.get("refs") or []]
        if not refs and parse_text and u.block.get("text"):
            refs = [r.osis for r in find_refs(u.block["text"], lang=self.lang[0],
                                              context_book=self.covers[0] if self.covers else None,
                                              context_chapter=chapter) if r.osis]
            if not refs and self.covers:
                refs = bare_ranges(u.block["text"], self.covers[0], chapter, self.rules)
        return [r for r in refs if r.split(".")[0] in self.covers and osis_ok(r)]

    def page_hints(self, units: list[Unit]) -> tuple[dict, dict]:
        """Per pdf_page: chapter of the commented book and kind, read from running headers
        ('Mark 2', 'Introduction'). A page without a header takes the next page's chapter
        (a chapter often opens on a page without one); otherwise the page gives no hint."""
        own_ch, own_kind = {}, {}
        for u in units:
            if u.type != "running_header" or not self.covers:
                continue
            n = u.page["pdf_page"]
            hits = [r.osis for r in find_refs(u.text, lang=self.lang[0], context_book=None)
                    if r.osis and r.book in self.covers]
            hits = hits or bare_ranges(u.text, self.covers[0], None, self.rules)
            for h in hits:
                p = parse_osis(h)
                if p and p[1][0] == p[2][0]:        # one chapter (not a section 1.21-7.23)
                    own_ch.setdefault(n, p[1][0])
            k = heading_kind(u.text.split("\n")[0], self.rules)
            if k:
                own_kind.setdefault(n, k)
        pages = [pg["pdf_page"] for pg in self.doc["pages"]]
        chap = {}
        for i, n in enumerate(pages):
            c = own_ch.get(n)
            if c is None and n not in own_kind and i + 1 < len(pages):
                c = own_ch.get(pages[i + 1])
            if c is not None:
                chap[n] = c
        return chap, own_kind

    def title_ranges(self, units: list[Unit]) -> dict[str, str]:
        """Heading title -> verse range, from opener lists where a heading is followed by a block
        that starts with a range ('FORGIVES THE UNFORGIVABLE' / '2:1-12 Jesus heals ...')."""
        out: dict[str, str] = {}
        seq = [u for u in units if u.type not in self.excluded]
        for a, b in zip(seq, seq[1:]):
            if a.type != "heading" or b.type not in ("body", "pericope_heading"):
                continue
            first = next(iter(b.block.get("refs") or []), None)
            if not first or not first.get("span") or first["span"][0] > 2:
                continue
            p = parse_osis(first["osis"])
            if p and p[0] in self.covers and p[1][1] != 0 and p[1] != p[2] and osis_ok(first["osis"]):
                out.setdefault(norm_title(a.text), first["osis"])
        return out

    def announces_passage(self, u: Unit) -> bool:
        """A short body block that opens or ends with a verse range of the commented book
        ('2:1-12 Jesus heals the paralytic.', 'Le grand précepte de la Torah (Mt 22, 34-40).'):
        a heading the layout step read as body."""
        rule = self.rules["passage_announcement"]
        if u.type != "body" or len(WORD_RE.findall(u.text)) > rule["max_words"]:
            return False
        t = u.text.rstrip()
        tail = len(t.rstrip(rule["trailing"]))
        for r in u.block.get("refs") or []:
            p = parse_osis(r["osis"])
            if (not p or p[0] not in self.covers or p[1][1] == 0 or p[1] == p[2]
                    or not r.get("span")):
                continue
            if r["span"][0] <= 2 or r["span"][1] >= tail - 1:
                return True
        return False

    def pieces(self, units: list[Unit]) -> tuple[list[Piece], list[Unit]]:
        rules = self.rules
        page_ch, page_kind = self.page_hints(units)
        titles = self.title_ranges(units)
        apparatus = set(rules["not_for_rag"]) | {"footnote"}
        stack: list[tuple] = []         # (level, text, kind, block id, chapter it names)
        started = False                 # commentary on the Bible text has begun
        chapter: int | None = None
        cue_v: int | None = None
        pieces: list[Piece] = []
        notes: list[Unit] = []
        cur: Piece | None = None
        run: list[Unit] = []
        state = {"kind": "introduction", "auto": False}

        def section_kind(page: int | None) -> tuple[str, bool]:
            """(kind, explicit): an apparatus heading (index, bibliography, notes, front matter)
            rules everything below it; else the nearest heading with a kind; else the running
            header's kind; else commentary once started, introduction before."""
            for _lvl, _t, k, _id, _c in stack:
                if k in apparatus:
                    return k, True
            for _lvl, _t, k, _id, _c in reversed(stack):
                if k:
                    return k, True
            if page in page_kind:
                return page_kind[page], True
            return ("commentary" if started else "introduction"), False

        def new_piece(kind, pericope=None, source=None, label=None) -> Piece:
            nonlocal cur
            cur = Piece(kind, [x[1] for x in stack], stack[0][3] if stack else None,
                        chapter, pericope, source, label)
            pieces.append(cur)
            return cur

        def set_chapter(c: int | None) -> None:
            nonlocal chapter, cue_v, started
            if c and c != chapter:
                chapter, cue_v = c, None
                # a chapter heading of another chapter no longer names the section
                stack[:] = [x for x in stack if x[4] in (None, c)]
            if c:
                started = True
                if state["auto"]:
                    state["kind"], state["auto"] = "commentary", False

        def flush_run():
            nonlocal run, cue_v, chapter
            if not run:
                return
            page = run[0].page["pdf_page"]
            for u in run:
                if u.type == "heading":
                    lvl = u.block.get("level") or 1
                    while stack and stack[-1][0] >= lvl:
                        stack.pop()
                    c = chapter_of_heading(u.text, rules)
                    if c is None:
                        c = next((parse_osis(r)[1][0] for r in self.covered_refs(u, None, False)
                                  if parse_osis(r)[1][1] == 0), None)
                    stack.append((lvl, u.text.strip(), heading_kind(u.text, rules), u.id, c))
            kind, explicit = section_kind(page)
            pericope = source = label = None
            if kind not in apparatus:
                set_chapter(page_ch.get(page))
                refs, chap_refs = [], []
                for u in run:
                    rs = self.covered_refs(u, chapter, parse_text=True)
                    refs += [r for r in rs if parse_osis(r)[1][1] != 0]
                    chap_refs += [r for r in rs if parse_osis(r)[1][1] == 0]
                    c = chapter_of_heading(u.text, rules)
                    if c and self.covers and verse_valid(self.covers[0], c):
                        chap_refs.append(f"{self.covers[0]}.{c}")
                if not refs:
                    refs = [titles[t] for t in (norm_title(u.text) for u in run) if t in titles]
                if chap_refs:
                    set_chapter(parse_osis(chap_refs[0])[1][0])
                if refs:
                    pericope, source = union_osis(refs), "heading"
                    p = parse_osis(pericope)
                    if p[1] != p[2]:            # a range, not an epigraph verse
                        set_chapter(p[1][0])
                        if p[1][0] == chapter:
                            cue_v = p[1][1]     # later cues may not go back before the range
                    ph = next((u.text for u in run if u.type == "pericope_heading" or u.as_heading),
                              None)
                    label = clean_label(ph) if ph else None
                elif chapter and self.covers:
                    v = verse_cue(run[-1].text, rules)
                    p = self.bible.at(self.covers[0], chapter, v) if v else None
                    if p and (cue_v is None or v >= cue_v):
                        cue_v = v
                        pericope, source = p.osis, "verse_cue"
                if not explicit:
                    kind = "commentary" if started else "introduction"
                    # a top-level heading with no passage after the commentary began:
                    # an appendix or excursus, until the next chapter evidence
                    if (started and not refs and not chap_refs and not page_ch.get(page)
                            and any(u.type == "heading" and (u.block.get("level") or 1) == 1
                                    for u in run)):
                        kind, state["auto"] = "excursus", True
                        chapter = None
                    elif state["auto"]:
                        kind = "excursus"
                if kind == "excursus":
                    state["auto"] = True        # sticky until the next chapter evidence
            state["kind"] = kind
            new_piece(kind, pericope, source, label)
            cur.units.extend(run)
            run = []

        for u in units:
            if u.type in self.excluded:
                continue
            if u.type in HEADINGS or self.announces_passage(u):
                u.as_heading = u.type not in HEADINGS
                if run and run[-1].page is not u.page:
                    flush_run()
                run.append(u)
                continue
            flush_run()
            if u.type == "footnote":
                notes.append(u)
                continue
            if state["kind"] not in apparatus:
                set_chapter(page_ch.get(u.page["pdf_page"]))
                if state["kind"] == "introduction" and started and not any(x[2] for x in stack):
                    state["kind"] = "commentary"
            pk = page_kind.get(u.page["pdf_page"])
            eff = self.type_kind.get(u.type) or (pk if pk in apparatus else state["kind"])
            if cur is None or eff != cur.kind:
                new_piece(eff)
            # verse cue: a quoted passage '[13] Then Jesus went out' or a verse-by-verse note
            # '15. Is waxed gross', within the current chapter
            if (cur.kind == "commentary" and chapter and self.covers
                    and cur.pericope_source != "heading" and u.type in ("body", "scripture_quote")):
                v = verse_cue(u.text, rules)
                if v and verse_valid(self.covers[0], chapter, v) and (cue_v is None or v >= cue_v):
                    p = self.bible.at(self.covers[0], chapter, v)
                    cue_v = v
                    if p and p.osis != cur.pericope:
                        if cur.has_text():
                            new_piece(cur.kind, p.osis, "verse_cue")
                        else:
                            cur.pericope, cur.pericope_source = p.osis, "verse_cue"
            cur.units.append(u)
        flush_run()
        return [p for p in pieces if p.units], notes

    # -- pass 2: passage for pieces without one --------------------------------------------
    def fill_pericope(self, pc: Piece, prev: Piece | None = None) -> None:
        """Passage for a piece with none from a heading or cue: the table pericope its own
        references cite most (within its chapter); else the passage of a verse-by-verse piece
        just before it in the same chapter (a heading that interrupts the notes); else the
        chapter."""
        if pc.pericope or not self.covers or pc.kind != "commentary":
            return
        votes: dict[str, int] = {}
        order: dict[str, int] = {}
        for u in pc.units:
            for r in self.covered_refs(u, pc.chapter, parse_text=False):
                p = parse_osis(r)
                if not p or p[1][1] == 0 or (pc.chapter and p[1][0] != pc.chapter):
                    continue
                per = self.bible.at(p[0], *p[1])
                if per:
                    votes[per.osis] = votes.get(per.osis, 0) + 1
                    order.setdefault(per.osis, len(order))
        if votes:
            pc.pericope = max(votes, key=lambda k: (votes[k], -order[k]))
            pc.pericope_source = "refs"
        elif (prev and prev.kind == "commentary" and prev.chapter == pc.chapter and pc.chapter
              and prev.pericope_source == "verse_cue"):
            pc.pericope, pc.pericope_source = prev.pericope, "previous"
        elif pc.chapter:
            pc.pericope, pc.pericope_source = f"{self.covers[0]}.{pc.chapter}", "chapter"

    def merge_small(self, pieces: list[Piece]) -> list[Piece]:
        tmin, tmax = self.rules["tokens"]["min"], self.rules["tokens"]["max"]
        out: list[Piece] = []
        i = 0
        while i < len(pieces):
            pc = pieces[i]
            while i + 1 < len(pieces):
                nx = pieces[i + 1]
                same = (nx.kind == pc.kind and nx.chapter == pc.chapter
                        and (pc.chapter is not None or nx.section_id == pc.section_id))
                small = pc.tokens() < tmin or not pc.has_text()
                tiny = pc.tokens() < tmin / 2 or not pc.has_text()
                if not (same and small and (pc.tokens() + nx.tokens() <= tmax or tiny)):
                    break
                pc = self.join(pc, nx)
                i += 1
            out.append(pc)
            i += 1
        return out

    @staticmethod
    def join(a: Piece, b: Piece) -> Piece:
        """Merge two neighbouring pieces. When the passages overlap (a chapter-opener list naming
        the whole chapter) and one piece is at least three times the other, the larger piece's
        passage is kept; otherwise the passage is the span of both."""
        ta, tb = a.tokens(), b.tokens()
        pa, pb = parse_osis(a.pericope or ""), parse_osis(b.pericope or "")
        if pa and pb and a.pericope != b.pericope and (ta >= 3 * tb or tb >= 3 * ta) and (
                pa[0] != pb[0] or overlaps((pa[1], pa[2]), (pb[1], pb[2]))):
            big = a if ta >= tb else b
            return Piece(a.kind, big.section,
                         a.section_id, a.chapter, big.pericope, big.pericope_source,
                         big.label, a.units + b.units)
        per = a.pericope or b.pericope
        src = a.pericope_source if a.pericope else b.pericope_source
        if a.pericope and b.pericope and a.pericope != b.pericope:
            pa, pb = parse_osis(a.pericope), parse_osis(b.pericope)
            if pa and pb and pa[0] == pb[0] and pa[1][1] and pb[1][1]:
                per = fmt_osis(pa[0], min(pa[1], pb[1]), max(pa[2], pb[2]))
        section = a.section if a.has_text() else b.section
        return Piece(a.kind, section, a.section_id, a.chapter, per, src, a.label or b.label,
                     a.units + b.units)

    # -- output -------------------------------------------------------------------------------
    def author_short(self) -> str:
        au = self.meta.get("authors") or []
        if not au:
            return ""
        fam = au[0].split(",")[0].strip()
        return fam + (" et al." if len(au) > 2 else f" and {au[1].split(',')[0].strip()}"
                      if len(au) == 2 else "")

    def lang_of(self, text: str) -> str:
        if len(self.lang) <= 1:
            return self.lang[0] if self.lang else "und"
        words = [w.lower() for w in WORD_RE.findall(text)]
        sw = self.rules["lang_stopwords"]
        score = {lg: sum(w in set(sw.get(lg, [])) for w in words) for lg in self.lang}
        return max(self.lang, key=lambda lg: (score[lg], -self.lang.index(lg)))

    def context(self, kind: str, section: list, pericope: str | None, label: str | None,
                pericope_ids: list) -> str:
        head = self.author_short()
        title = self.meta.get("title") or ""
        year = self.meta.get("year")
        parts = [f"{head}, {title}" + (f" ({year})" if year else "")]
        sec = [s for s in section if len(LETTER_RE.findall(s)) >= 3][-3:]
        if sec:
            parts.append(" > ".join(s[:80] for s in sec))
        if pericope:
            passage = readable(pericope)
            if label:
                passage += f", {label[:80]}"
            elif pericope_ids:
                passage += f", {pericope_ids[0].title}"
            parts.append(passage)
        if kind not in ("commentary",):
            parts.append(kind.replace("_", " ").capitalize())
        return ". ".join(p.rstrip(". ") for p in parts if p) + "."

    def record(self, units: list[Unit], kind: str, parent_id: str | None, pc: Piece) -> dict:
        bid = self.meta["id"]
        first, last = units[0], units[-1]
        cid = (f"{bid}:{first.id}" + (f"~{first.span[0]}" if first.span and first.span[0] else "")
               + f"-{last.id}")
        text = "\n\n".join(u.text for u in units)
        spans = {u.id: list(u.span) for u in units if u.span}
        refs = sort_refs(r["osis"] for u in units for r in (u.block.get("refs") or [])
                         if osis_ok(r["osis"]))
        pers = self.bible.overlapping(pc.pericope) if pc.pericope else []
        pages, printed, locs = [], [], []
        seen = set()
        for u in units:
            key = (u.page["pdf_page"], u.page.get("spread_half"))
            if key not in seen:
                seen.add(key)
                pages.append(u.page["pdf_page"])
                printed.append(u.page.get("printed_page"))
            box = u.block.get("bbox")
            if locs and locs[-1]["_key"] == key:
                if box:
                    lb = locs[-1]["bbox"]
                    locs[-1]["bbox"] = box[:] if lb is None else [
                        min(lb[0], box[0]), min(lb[1], box[1]), max(lb[2], box[2]), max(lb[3], box[3])]
            else:
                locs.append({"_key": key, "pdf_page": key[0], "bbox": box[:] if box else None})
        for loc in locs:
            del loc["_key"]
            if loc["bbox"]:
                loc["bbox"] = [round(x, 1) for x in loc["bbox"]]
        quals = [u.page.get("quality") for u in units if u.page.get("quality") is not None]
        qpages = {}
        for u in units:
            qpages[u.page["pdf_page"]] = u.page
        reasons = None
        if self.review is not None:
            reasons = []
            if self.review["book_locked"]:
                reasons.append("book_locked")
            flagged = set(self.review["pages"])
            if any(p in flagged for p in pages):
                reasons.append("page_flagged")
        rec = {
            "chunk_id": cid,
            "book_id": bid,
            "work_id": self.meta.get("work_id"),
            "edition_id": self.meta.get("edition_id"),
            "kind": kind,
            "rag": kind not in self.rules["not_for_rag"],
            "parent_id": parent_id or cid,
            "section_id": f"{bid}:{pc.section_id}" if pc.section_id else None,
            "authors": self.meta.get("authors") or [],
            "title": self.meta.get("title"),
            "year": self.meta.get("year"),
            "context": self.context(kind, pc.section, pc.pericope, pc.label, pers),
            "section": pc.section,
            "pericope": pc.pericope,
            "pericope_source": pc.pericope_source,
            "pericope_ids": [p.id for p in pers],
            "parallels": self.bible.parallels_for(pc.pericope) if pc.pericope else [],
            "text": text,
            "tokens": est_tokens(text),
            "lang": self.lang_of(text),
            "has_greek": bool(GREEK_RE.search(text)),
            "has_hebrew": bool(HEBREW_RE.search(text)),
            "refs": refs,
            "block_ids": [u.id for u in units],
            "spans": spans,
            "pdf_page": pages,
            "printed_page": printed,
            "locations": locs,
            "quality_min": round(min(quals), 4) if quals else None,
            "routes": sorted({u.page.get("route") for u in units if u.page.get("route")}),
            "needs_review": None if reasons is None else bool(reasons),
            "review_reasons": reasons,
            "chunker_version": CHUNKER_VERSION,
        }
        return rec

    def run(self) -> list[dict]:
        units = self.units()
        pieces, notes = self.pieces(units)
        prev = None
        for pc in pieces:
            self.fill_pericope(pc, prev)
            prev = pc
        pieces = self.merge_small(pieces)
        tmin, tmax = self.rules["tokens"]["min"], self.rules["tokens"]["max"]
        chunks: list[dict] = []
        owner: dict[str, int] = {}           # block id -> chunk index
        piece_of: list[Piece] = []
        for pc in pieces:
            parts = split_piece(pc.units, tmin, tmax, self.abbrevs)
            parent = f"{self.meta['id']}:{pc.units[0].id}-{pc.units[-1].id}"
            for part in parts:
                rec = self.record(part, pc.kind, parent if len(parts) > 1 else None, pc)
                for u in part:
                    owner.setdefault(u.id, len(chunks))
                chunks.append(rec)
                piece_of.append(pc)
        # footnotes: to the chunk that calls them, else the last chunk before them
        order_owner = sorted(((u.order, owner[u.id]) for u in units if u.id in owner))
        calls: dict[tuple[int, str], int] = {}
        for u in units:
            for m in u.block.get("footnote_calls") or []:
                if u.id in owner:
                    calls.setdefault((u.page["pdf_page"], m), owner[u.id])
        groups: dict[int, list[Unit]] = {}
        last = None
        for u in notes:
            tgt = calls.get((u.page["pdf_page"], u.block.get("marker")))
            if tgt is None and u.block.get("marker") is None and last is not None:
                tgt = last
            if tgt is None:
                before = [ci for o, ci in order_owner if o < u.order]
                after = [ci for o, ci in order_owner if o > u.order]
                tgt = before[-1] if before else (after[0] if after else None)
            last = tgt
            groups.setdefault(-1 if tgt is None else tgt, []).append(u)
        extra: list[tuple[int, dict]] = []
        for tgt, us in groups.items():
            pc = piece_of[tgt] if tgt >= 0 else Piece("footnote", [], None, None)
            parent = chunks[tgt]["chunk_id"] if tgt >= 0 else None
            for part in split_piece(us, tmin, tmax, self.abbrevs):
                extra.append((tgt, self.record(part, "footnote", parent, pc)))
        # footnote chunks follow the chunk they belong to
        out: list[dict] = []
        by_tgt: dict[int, list[dict]] = {}
        for tgt, rec in extra:
            by_tgt.setdefault(tgt, []).append(rec)
        out += by_tgt.get(-1, [])
        for i, rec in enumerate(chunks):
            out.append(rec)
            out += by_tgt.get(i, [])
        return out


def chunk_book(book: dict, rules: dict | None = None, bible: Bible | None = None,
               review: dict | None = None) -> list[dict]:
    return Chunker(book, rules or load_rules(), bible or Bible.load(), review).run()


# ---------------------------------------------------------------------------------------------
# Invariants

class LostText(RuntimeError):
    """The chunks do not hold every word of the book once, in reading order."""


def text_errors(book: dict, chunks: list[dict], rules: dict | None = None) -> list[str]:
    """Lost, repeated or reordered text (empty = none): every block that is not left out is in
    one chunk (a split block's parts tile it), every word of a chunk's blocks is in its text,
    and the blocks run in reading order (footnotes follow the chunk that calls them)."""
    rules = rules or load_rules()
    errs = []
    excluded = set(rules["excluded_block_types"])
    blocks = {b["id"]: b for p in book["pages"] for b in p["blocks"] if b["type"] not in excluded}
    want = list(blocks)
    n_blocks = sum(1 for p in book["pages"] for b in p["blocks"] if b["type"] not in excluded)
    if n_blocks != len(blocks):
        errs.append(f"{n_blocks - len(blocks)} blocks share an id with another block")
    seen: dict[str, str] = {}
    parts: dict[str, list] = {}
    for c in chunks:
        if len(set(c["block_ids"])) != len(c["block_ids"]):
            errs.append(f"{c['chunk_id']}: a block listed twice")
        for bid in c["block_ids"]:
            if bid in c.get("spans", {}):
                parts.setdefault(bid, []).append((tuple(c["spans"][bid]), c["chunk_id"]))
                seen.setdefault(bid, c["chunk_id"])
                continue
            if bid in seen:
                errs.append(f"block {bid} in {seen[bid]} and {c['chunk_id']}")
            seen[bid] = c["chunk_id"]
    for bid, ps in parts.items():
        # a split block: its parts tile its text exactly, and it is in no chunk whole
        n = len(Unit(blocks[bid], {}, 0).full_text) if bid in blocks else -1
        ps.sort()
        pos = 0
        for (a, b), _cid in ps:
            if a != pos or b <= a:
                errs.append(f"block {bid}: parts do not tile its text at {a}")
                break
            pos = b
        if pos != n:
            errs.append(f"block {bid}: parts end at {pos}, text has {n} characters")
        whole = sum(1 for c in chunks if bid in c["block_ids"] and bid not in c.get("spans", {}))
        if whole:
            errs.append(f"block {bid}: split, and also whole in a chunk")
    missing = [b for b in want if b not in seen]
    if missing:
        errs.append(f"{len(missing)} blocks in no chunk, e.g. {missing[:5]}")
    extra = [b for b in seen if b not in blocks]
    if extra:
        errs.append(f"{len(extra)} excluded or unknown blocks in chunks, e.g. {extra[:5]}")
        return errs
    place = {bid: i for i, bid in enumerate(want)}
    last = (-1, 0)
    for c in chunks:
        words: list[str] = []
        for bid in c["block_ids"]:
            t = Unit(blocks[bid], {}, 0).full_text
            a, b = c.get("spans", {}).get(bid) or (0, len(t))
            words += t[a:b].split()
            if blocks[bid]["type"] != "footnote":
                if (place[bid], a) <= last:
                    errs.append(f"{c['chunk_id']}: block {bid} is out of reading order")
                last = (place[bid], a)
        if words != c["text"].split():
            errs.append(f"{c['chunk_id']}: its text has {len(c['text'].split())} words, its blocks {len(words)}")
    return errs


def check_chunks(book: dict, chunks: list[dict], rules: dict | None = None) -> list[str]:
    """Errors (empty = all invariants hold). See decision 0016."""
    rules = rules or load_rules()
    errs = text_errors(book, chunks, rules)
    ids = [c["chunk_id"] for c in chunks]
    if len(set(ids)) != len(ids):
        errs.append("duplicate chunk_id")
    idset = set(ids)
    for c in chunks:
        cid = c["chunk_id"]
        if not c["locations"] or any("pdf_page" not in loc for loc in c["locations"]):
            errs.append(f"{cid}: no location")
        if c["kind"] not in KINDS:
            errs.append(f"{cid}: unknown kind {c['kind']}")
        if c["parent_id"] not in idset and not any(
                x["parent_id"] == c["parent_id"] and x is not c for x in chunks):
            errs.append(f"{cid}: parent {c['parent_id']} is neither a chunk nor a shared parent")
        for r in c["refs"] + ([c["pericope"]] if c["pericope"] else []) + [
                r for p in c["parallels"] for r in p["osis"]]:
            if not osis_ok(r):
                errs.append(f"{cid}: invalid OSIS {r}")
        if len(c["pdf_page"]) != len(c["printed_page"]):
            errs.append(f"{cid}: pdf_page and printed_page differ in length")
        if c["rag"] == (c["kind"] in rules["not_for_rag"]):
            errs.append(f"{cid}: rag flag disagrees with kind")
    return errs


def schema_errors(chunk: dict) -> list[str]:
    from book_json import mini_validate
    schema = json.loads(CHUNK_SCHEMA_PATH.read_text(encoding="utf-8"))
    return mini_validate(chunk, schema, schema)


# ---------------------------------------------------------------------------------------------
# CLI

def _build_one(args) -> dict:
    path, out_dir, ledger, force = args
    path = Path(path)
    t0 = time.perf_counter()
    book_hash = sha256_file(path)
    book = json.loads(path.read_text(encoding="utf-8"))
    bid = book["book"]["id"]
    rules = load_rules()
    review = review_state(bid, ledger, rules)
    manifest = {
        "book_id": bid,
        "book_json": str(path),
        "book_json_sha256": book_hash,
        "chunker_version": CHUNKER_VERSION,
        "data_sha256": data_hash(),
        "review_sha256": hashlib.sha256(dumps(review).encode()).hexdigest()[:16],
    }
    out = Path(out_dir) / f"{bid}.jsonl"
    man_path = Path(out_dir) / f"{bid}.manifest.json"
    if not force and out.exists() and man_path.exists():
        old = json.loads(man_path.read_text(encoding="utf-8"))
        if all(old.get(k) == v for k, v in manifest.items() if k != "book_json"):
            return {"book_id": bid, "skipped": True, "chunks": old.get("chunks"), "seconds": 0.0}
    chunks = chunk_book(book, rules, Bible.load(), review)
    lost = text_errors(book, chunks, rules)
    if lost:                                # never write a book with a hole in it
        raise LostText(f"{path}: {len(lost)} errors: " + "; ".join(lost[:5]))
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(dumps(c) + "\n" for c in chunks), encoding="utf-8")
    tmp.replace(out)
    kinds: dict[str, int] = {}
    for c in chunks:
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    manifest |= {"chunks": len(chunks), "by_kind": dict(sorted(kinds.items()))}
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {"book_id": bid, "skipped": False, "chunks": len(chunks),
            "seconds": round(time.perf_counter() - t0, 3)}


def read_chunks(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]


def stats(chunks_by_book: dict[str, list[dict]]) -> str:
    def pct(xs, q):
        xs = sorted(xs)
        return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else 0
    lines = ["| book | chunks | rag | commentary | footnote | intro/excursus | index/bibl/front | "
             "tokens p10 / p50 / p90 / max (rag) | rag chunks with refs | with pericope | "
             "with parallels | needs_review |",
             "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|"]
    for bid, cs in chunks_by_book.items():
        rag = [c for c in cs if c["rag"]]
        k = {kd: sum(c["kind"] == kd for c in cs) for kd in KINDS}
        toks = [c["tokens"] for c in rag]
        body = [c for c in rag if c["kind"] != "footnote"]
        lines.append(
            f"| {bid} | {len(cs)} | {len(rag)} | {k['commentary']} | {k['footnote']} | "
            f"{k['introduction'] + k['excursus']} | {k['index'] + k['bibliography'] + k['front_matter']} | "
            f"{pct(toks, .1)} / {pct(toks, .5)} / {pct(toks, .9)} / {max(toks, default=0)} | "
            f"{sum(bool(c['refs']) for c in rag) / max(len(rag), 1):.0%} | "
            f"{sum(bool(c['pericope']) for c in body) / max(len(body), 1):.0%} | "
            f"{sum(bool(c['parallels']) for c in body) / max(len(body), 1):.0%} | "
            f"{sum(bool(c['needs_review']) for c in cs)} |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="chunk book JSON files")
    b.add_argument("books", nargs="*", type=Path)
    b.add_argument("--books-dir", type=Path)
    b.add_argument("--out", type=Path, default=DEFAULT_OUT)
    b.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER,
                   help="read-only, for review flags; a missing file gives needs_review null")
    b.add_argument("--no-ledger", action="store_true")
    b.add_argument("--force", action="store_true")
    b.add_argument("--jobs", type=int, default=1)
    c = sub.add_parser("check", help="invariants and schema on built chunks")
    c.add_argument("books", nargs="+", type=Path)
    c.add_argument("--out", type=Path, default=DEFAULT_OUT)
    s = sub.add_parser("stats", help="markdown table of chunk numbers")
    s.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args()

    if a.cmd == "build":
        paths = list(a.books) + (sorted(a.books_dir.glob("*.json")) if a.books_dir else [])
        paths = [p for p in paths if not p.name.endswith((".back.json", ".roundtrip.json"))]
        ledger = None if a.no_ledger else a.ledger
        jobs = [(str(p), str(a.out), ledger, a.force) for p in paths]
        if a.jobs > 1:
            with ProcessPoolExecutor(a.jobs) as ex:
                results = list(ex.map(_build_one, jobs))
        else:
            results = [_build_one(j) for j in jobs]
        for r in results:
            print(f"{r['book_id']}: {r['chunks']} chunks, "
                  + ("unchanged, skipped" if r["skipped"] else f"{r['seconds']} s"))
    elif a.cmd == "check":
        bad = 0
        for p in a.books:
            book = json.loads(p.read_text(encoding="utf-8"))
            out = a.out / f"{book['book']['id']}.jsonl"
            chunks = read_chunks(out)
            errs = check_chunks(book, chunks)
            for ch in chunks:
                errs += [f"{ch['chunk_id']}: {e}" for e in schema_errors(ch)]
            rerun = chunk_book(book, review=None if all(c["needs_review"] is None for c in chunks)
                               else review_state(book["book"]["id"], DEFAULT_LEDGER, load_rules()))
            if "".join(dumps(x) + "\n" for x in rerun) != out.read_text(encoding="utf-8"):
                errs.append("rerun is not byte-identical")
            bad += bool(errs)
            print(f"{book['book']['id']}: {len(chunks)} chunks, "
                  + ("ok" if not errs else f"{len(errs)} errors"))
            for e in errs[:20]:
                print("  ", e)
        sys.exit(1 if bad else 0)
    else:
        books = {f.stem: read_chunks(f) for f in sorted(a.out.glob("*.jsonl"))}
        print(stats(books))


if __name__ == "__main__":
    main()
