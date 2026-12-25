# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema>=4.21", "pyarrow>=15"]
# ///
"""Build and validate a schema v1 book JSON (docs/schema.md, docs/book.schema.json).

The book JSON is the source of truth (decision 0001). This module turns book metadata (one row
of build/triage/books.csv) and a list of per-page inputs into that JSON, attaches Bible
references (tools/bibleref.py) and checks the result. Markdown is rendered from it by
tools/corpus/render_md.py.

## Per-page input (what a pipeline stage hands over)

One dict per PDF page, in any order (the writer sorts by `pdf_page`):

    {
      "pdf_page": 62,                      # 1-based PDF page index (required)
      "text": "plain page text ...",       # EITHER plain text (text layer, OCR markdown) ...
      "blocks": [                          # ... OR typed blocks (P4.6 layout), in reading order
        {"type": "running_header", "text": "JESUS' MINISTRY IN GALILEE"},
        {"type": "heading", "level": 2, "text": "Author"},
        {"type": "body", "text": "It is clear that Mark understands[^1] ..."},
        {"type": "scripture_quote", "translation": "Jerusalem Bible",
         "verses": [{"ref": "Mark.3.13", "text": "He now went up ..."}]},
        {"type": "footnote", "marker": "1", "text": "See Taylor, p. 4."}
      ],
      "printed_page": "60",                # as printed; None when unknown
      "printed_page_source": "page",       # page | inferred | none (default: page if a
                                           #   printed_page is given, else none)
      "route": "text_layer",               # text_layer | local:<model> | api:<provider>:<model>
      "quality": 0.97,                     # 0..1 or None
      "escalated": false,
      "width": 432.0, "height": 648.0, "rotation": 0   # optional page geometry (P4.15)
    }

Blocks may carry `bbox` (PDF points, unrotated page space) with `bbox_source`, or `bbox: null`
with `bbox_reason` (tools/ocr/align_boxes.py, P4.15); they are passed through.

Rules the writer applies (so that every consumer sees the same text):

- Text is NFC; BOM, soft hyphens and C0 control characters are removed; each line is stripped;
  a block never holds a blank line (blank lines separate blocks).
- Plain `text` (before P4.6) is split at blank lines into blocks. As a stopgap until the
  layout step exists, a top or bottom paragraph equal to the printed page number becomes a
  `page_number` block, a top or bottom paragraph that repeats on 3+ pages (digits ignored)
  becomes a `running_header`, and bottom paragraphs that start with the marker of a footnote
  call on the page (`[^12]` in the text) become `footnote` blocks. Everything else is `body`.
  Typed `blocks` are taken as given (only normalised).
- Footnote calls are written in block text as `[^<printed marker>]` (the convention of
  tools/ocr/extract_text.py and docs/groundtruth.md); `footnote_calls` lists them. Verse numbers in
  running text stay as `[n]` (tools/corpus/verses.py).
- Headings are one line (newlines become spaces).
- A vertical tab, form feed or lone carriage return is a line break, U+001E a hyphen: dropping
  them would glue two words together.
- Every word handed in comes out: `build_book` compares the words of the page inputs with the
  words of the blocks (`lost_words`) and logs a missing one to stderr as `TEXT LOSS`.
- `refs` are always derived from the text with tools/bibleref.py (input refs are ignored), with
  the book's language and first covered book as context, and the chapter of the last reference
  to that book carried from block to block (for `v. 10`). `scripture_quote` blocks get the
  range of their verses. Running headers, page numbers, `toc` and `index` blocks get no refs.
  `book.refs` is the sorted set of all block references.

CLI:

    uv run tools/book_json.py from-extract 641235a3794e build/P4.10/marohl.extract.md \
        -o build/P4.10/641235a3794e.json            # text-layer extract + triage page data
    uv run tools/book_json.py build 641235a3794e pages.jsonl -o book.json   # generic inputs
    uv run tools/book_json.py validate build/P4.10/641235a3794e.json
"""

from __future__ import annotations

import argparse
import collections
import copy
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bibleref import PassageTracker, book_styles, find_refs, valid  # noqa: E402
import gospel_folders as GF  # noqa: E402  (P5.9: the one folder -> Gospel map)

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "docs" / "book.schema.json"
BOOKS_CSV = ROOT / "build" / "triage" / "books.csv"
PAGES_PARQUET = ROOT / "build" / "triage" / "pages.parquet"
SCHEMA_VERSION = 1

FOLDER_COVERS = {f: [b] for f, b in GF.FOLDERS.items()}   # P5.9: tools/gospel_folders.py
FURNITURE = {"running_header", "page_number"}
NO_REFS = FURNITURE | {"toc", "index", "bibliography", "figure"}   # bibliography: P5.3c
BLOCK_TYPES = ["heading", "pericope_heading", "body", "scripture_quote", "footnote",
               "study_questions", "running_header", "page_number", "table", "figure", "caption",
               "list", "quote", "bibliography", "index", "toc", "front_matter"]
ONE_LINE = {"heading", "pericope_heading"}
PAGE_SOURCES = {"page", "inferred", "none"}
TRIAGE_SOURCE = {"text_layer": "page", "page": "page", "inferred": "inferred"}
BOOK_KEYS = ["id", "source_file", "sha256", "authors", "title", "subtitle", "year", "edition",
             "series", "lang", "covers", "bible_translation_quoted", "tags", "properties", "refs"]

# OSIS canon order, used to sort reference sets (Protestant order, deuterocanon after Mal)
CANON = ("Gen Exod Lev Num Deut Josh Judg Ruth 1Sam 2Sam 1Kgs 2Kgs 1Chr 2Chr Ezra Neh Esth "
         "Job Ps Prov Eccl Song Isa Jer Lam Ezek Dan Hos Joel Amos Obad Jonah Mic Nah Hab Zeph "
         "Hag Zech Mal Tob Jdt AddEsth Wis Sir Bar EpJer 1Macc 2Macc 3Macc 4Macc 1Esd 2Esd "
         "PrMan AddDan Matt Mark Luke John Acts Rom 1Cor 2Cor Gal Eph Phil Col 1Thess 2Thess "
         "1Tim 2Tim Titus Phlm Heb Jas 1Pet 2Pet 1John 2John 3John Jude Rev").split()
CANON_POS = {b: i for i, b in enumerate(CANON)}

CALL_RE = re.compile(r"\[\^([^\]\s]+)\]")
CONTROL_RE = re.compile(r"[\u0000-\u0008\u000b-\u001f\u007f﻿­￾]")
VERSE_REF_RE = re.compile(r"^([1-4]?[A-Z][A-Za-z]+)\.(\d+)\.(\d+)$")


# ---------------------------------------------------------------------------------------------
# Text normalisation

BREAKS = str.maketrans({"\r": "\n", "\x0b": "\n", "\x0c": "\n", "\x1e": "-"})


def _breaks(s: str) -> str:
    """Control characters that stand between two words, as what they mean (Word writes U+001E
    for a non-breaking hyphen); the others are removed by CONTROL_RE."""
    return s.replace("\r\n", "\n").translate(BREAKS)


def norm_text(s: str | None, one_line: bool = False) -> str:
    """NFC, no control marks, lines stripped, no blank lines (see module docstring)."""
    s = unicodedata.normalize("NFC", s or "")
    s = CONTROL_RE.sub("", _breaks(s).replace("\t", " "))
    lines = [re.sub(r" {2,}", " ", ln.strip()) for ln in s.split("\n")]
    lines = [ln for ln in lines if ln]
    return " ".join(lines) if one_line else "\n".join(lines)


def split_paragraphs(text: str) -> list[str]:
    """Paragraphs of a plain page text (split at blank lines), normalised, empty ones dropped."""
    s = CONTROL_RE.sub("", _breaks(unicodedata.normalize("NFC", text or "")))
    out = []
    for para in re.split(r"\n[ \t]*\n", s):
        t = norm_text(para)
        if t:
            out.append(t)
    return out


# ---------------------------------------------------------------------------------------------
# Lost words (the invariant of every step from page blocks to markdown)

WORD_RE = re.compile(r"[^\W_]+")
SUP_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def word_counts(text: str) -> collections.Counter:
    """The words and numbers of a text, however it is broken into lines."""
    s = CONTROL_RE.sub("", _breaks(text or "").translate(SUP_DIGITS))
    return collections.Counter(WORD_RE.findall(unicodedata.normalize("NFC", s)))


def block_words(b: dict) -> collections.Counter:
    """Words of one block: text, verses (the same words in both forms count once, and the verse
    numbers in the text are the refs of the verses), marker."""
    text = word_counts(b.get("text"))
    if b.get("verses"):
        text = collections.Counter({w: n for w, n in text.items() if not w.isdigit()})
        text |= word_counts(" ".join(v.get("text") or "" for v in b["verses"]))
    return text + word_counts(str(b.get("marker") or ""))


def words_of(blocks: list[dict]) -> collections.Counter:
    out: collections.Counter = collections.Counter()
    for b in blocks:
        out.update(block_words(b))
    return out


def lost_words(before: list[dict], after: list[dict]) -> collections.Counter:
    """Words of the blocks `before` a step that are not in the blocks `after` it."""
    return words_of(before) - words_of(after)


def pass_loss(where: str, before: collections.Counter, blocks: list[dict]) -> dict:
    """The check of an assembly pass that edits blocks in place (scripture, footnotes): words of
    letters that were there `before` (`words_of`) and are gone. Numbers are left out: these
    passes repair and move them."""
    lost = collections.Counter({w: n for w, n in (before - words_of(blocks)).items() if w.isalpha()})
    log_loss(where, lost)
    return dict(lost.most_common(20))


def log_loss(where: str, lost: collections.Counter) -> None:
    if lost:
        print(f"TEXT LOSS {where}: {sum(lost.values())} words, for example "
              + ", ".join(f"{w!r} x{n}" for w, n in lost.most_common(8)), file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------------------------
# Book metadata

def load_books(path: Path = BOOKS_CSV) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def find_book(key: str, rows: list[dict] | None = None) -> dict:
    """A books.csv row by book_id, sha256 (or a prefix of 8+), or file name."""
    rows = rows if rows is not None else load_books()
    for r in rows:
        if key in (r["book_id"], r["file"], f"{r['folder']}/{r['file']}"):
            return r
    hits = [r for r in rows if len(key) >= 8 and r["sha256"].startswith(key)]
    if len(hits) == 1:
        return hits[0]
    raise KeyError(f"book not found in books.csv: {key}")


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f


def book_meta(row: dict) -> dict:
    """The `book` object of schema v1 from one books.csv row (file-name metadata, unchecked)."""
    year = _num(row.get("year"))
    flags = [t for t in re.split(r"[|;]", row.get("flags") or "") if t.strip()]
    lang = row.get("lang") or ""
    props = {}
    for k, cast in (("meta_confidence", str), ("dominant_class", str), ("pages", _num),
                    ("lang_source", str), ("duplicate_of", str)):
        v = row.get(k)
        if v not in (None, ""):
            props[k] = cast(v)
    props["metadata_source"] = "file_name"
    return {
        "id": row["book_id"],
        "source_file": f"{row['folder']}/{row['file']}",
        "sha256": row["sha256"],
        "authors": [row["author"]] if row.get("author") else [],
        "title": row.get("title") or row["file"],
        "subtitle": None,
        "year": int(year) if isinstance(year, (int, float)) else None,
        "edition": row.get("edition") or None,
        "series": None,
        "lang": [lang] if lang and lang != "unknown" else [],
        "covers": GF.osis_list(f"{row.get('folder', '')}/{row.get('file', '')}"),   # P5.12: MULTI folders
        "bible_translation_quoted": None,
        "tags": sorted(set(["commentary"] + [f.strip() for f in flags])),
        "properties": props,
        "refs": [],
    }


# ---------------------------------------------------------------------------------------------
# Plain page text -> blocks (stopgap until P4.6)

def _furniture_key(p: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "", p)).strip().lower()


def repeated_furniture(pages: list[dict], min_pages: int = 3) -> set[str]:
    """Keys of short top/bottom paragraphs that repeat on min_pages or more pages."""
    count: dict[str, int] = {}
    for pg in pages:
        if pg.get("text") is None:
            continue
        paras = split_paragraphs(pg["text"])
        seen = set()
        for p in paras[:2] + paras[-1:]:
            k = _furniture_key(p)
            if k and len(p) <= 120 and "\n" not in p:
                seen.add(k)
        for k in seen:
            count[k] = count.get(k, 0) + 1
    return {k for k, n in count.items() if n >= min_pages}


def plain_blocks(text: str, printed_page: str | None = None,
                 furniture: set[str] | None = None) -> list[dict]:
    """Typed blocks from plain page text. See the module docstring for the rules."""
    paras = split_paragraphs(text)
    furniture = furniture or set()
    kinds = ["body"] * len(paras)

    def furn(i):
        p = paras[i]
        if printed_page and printed_page in (p, "-".join(p.split("\n"))):   # "12\n13" spread
            return "page_number"
        if "\n" not in p and len(p) <= 120 and _furniture_key(p) in furniture:
            return "running_header"
        return None

    for i in range(min(2, len(paras))):          # top: header and/or page number
        k = furn(i)
        if not k:
            break
        kinds[i] = k
    calls = []
    for p, k in zip(paras, kinds):
        if k == "body":
            calls += CALL_RE.findall(p)
    if paras and kinds[-1] == "body":            # bottom: page number or footer (not a note)
        k = furn(len(paras) - 1)
        if k and not split_footnotes(paras[-1], set(calls)):
            kinds[-1] = k
    # footnotes: from the bottom up, paragraphs whose first line starts with a called marker
    # (`12 Text`, `12. Text`, or `[12] Text` when the extractor wrote the superscript as a verse
    # marker); a paragraph holding several notes is split at each line that starts one
    notes: dict[int, list[tuple[str, str]]] = {}
    j = len(paras) - 1
    while j >= 0 and kinds[j] in FURNITURE:
        j -= 1
    while j > 0:
        fns = split_footnotes(paras[j], set(calls))
        if not fns:
            break
        notes[j] = fns
        j -= 1
    blocks = []
    for i, (p, k) in enumerate(zip(paras, kinds)):
        if i in notes:
            blocks += [{"type": "footnote", "marker": m, "text": t} for m, t in notes[i]]
        else:
            blocks.append({"type": k, "text": p})
    return blocks


FN_START = re.compile(r"^(?:\[(\d{1,4}[a-z]?)\]|(\d{1,4}[a-z]?)[.)]?)\s+(\S.*)$")


def split_footnotes(para: str, calls: set[str]) -> list[tuple[str, str]]:
    """[(marker, text)] when the paragraph is footnotes for markers called on the page."""
    out: list[list] = []
    for ln in para.split("\n"):
        m = FN_START.match(ln)
        mk = m and (m.group(1) or m.group(2))
        if m and mk in calls and mk not in [o[0] for o in out]:
            out.append([mk, m.group(3)])
        elif out:
            out[-1][1] += "\n" + ln
        else:
            return []
    return [(m, t) for m, t in out]


# ---------------------------------------------------------------------------------------------
# References

def _ref_key(osis: str):
    first = osis.split("-")[0].split(".")
    nums = [int(x) for x in first[1:] if x.isdigit()]
    return (CANON_POS.get(first[0], len(CANON)), first[0], nums, osis)


def sort_refs(refs) -> list[str]:
    return sorted(set(refs), key=_ref_key)


HEADING_TYPES = {"pericope_heading", "heading"}


def block_refs(b: dict, lang: str | None, book: str | None, chapter: int | None,
               passage=None, styles=frozenset(), page_passage=None):
    """(refs, chapter for the next block) for one block.

    passage: the passage being commented (bibleref.PassageTracker), for verse cues; chapter:
    the chapter of the last reference to the book on this page, the last fallback;
    page_passage: the passage a heading or running header of this page gives (only that one
    dates the `[n]` markers of a scripture block: a passage carried from earlier pages can be
    stale by chapters).
    """
    if b["type"] in NO_REFS:
        return [], chapter
    if b["type"] == "scripture_quote" and b.get("verses"):
        vs = [VERSE_REF_RE.match(v["ref"]) for v in b["verses"]]
        vs = [m for m in vs if m]
        if not vs:
            return [], chapter
        a, z = vs[0], vs[-1]
        osis = a.group(0) if a.group(0) == z.group(0) else f"{a.group(0)}-{z.group(0)}"
        nxt = int(z.group(2)) if z.group(1) == book else chapter
        return [{"osis": osis, "span": None, "implicit": False}], nxt
    text = b.get("text") or ""
    out = []
    if b["type"] == "scripture_quote":
        mref = marker_ref(text, page_passage)
        if mref:
            out.append({"osis": mref, "span": None, "implicit": True})
    for r in find_refs(text, lang=lang, context_book=book, context_chapter=chapter,
                       passage=passage, styles=styles):
        if r.osis is None:
            continue
        out.append({"osis": r.osis, "span": [r.start, r.end], "implicit": bool(r.implicit)})
        if r.book == book and r.chapter is not None:
            chapter = r.end_chapter or r.chapter
    if not out and b["type"] == "scripture_quote" and match_valid(b.get("match_ref")):
        # P5.23: no number and no printed reference: the verses the Bible match found
        out.append({"osis": b["match_ref"], "span": None, "implicit": True})
    return out, chapter


def match_valid(ref: str | None) -> bool:
    return bool(ref) and all((m := VERSE_REF_RE.fullmatch(x)) and valid(m.group(1), int(m.group(2)), int(m.group(3)))
                             for x in ref.split("-"))


MARKER_RE = re.compile(r"\[(\d{1,3})\]")


def marker_ref(text: str, passage) -> str | None:
    """The verses a `scripture_quote` holds as `[n]` markers (not split into `verses` yet),
    in the passage being commented (P5.3b): `Mark.4.26-Mark.4.29`. None without a passage, or
    when the first marker lies outside the passage's verse range (a stale passage)."""
    if passage is None or not getattr(passage, "book", None):
        return None
    nums = [int(x) for x in MARKER_RE.findall(text or "")]
    if not nums:
        return None
    first, last = nums[0], max(nums)
    if (passage.verse is not None and passage.end_verse is not None
            and (passage.end_chapter in (None, passage.chapter))
            and not passage.verse - 1 <= first <= passage.end_verse + 1):
        return None
    c1, c2 = passage.chapter_for(first), passage.chapter_for(last)
    if (c1, first) > (c2, last):
        last, c2 = first, c1
    if not (valid(passage.book, c1, first) and valid(passage.book, c2, last)):
        return None
    a, z = f"{passage.book}.{c1}.{first}", f"{passage.book}.{c2}.{last}"
    return a if a == z else f"{a}-{z}"


def attach_refs(book: dict) -> dict:
    """Recompute every block's refs and footnote_calls, and book.refs, in place."""
    lang = (book["book"].get("lang") or [None])[0]
    covers = book["book"].get("covers") or [None]
    ctx, chapter, allrefs = covers[0], None, []
    styles = book_styles([b.get("text") or "" for pg in book["pages"] for b in pg["blocks"]
                          if b["type"] not in NO_REFS], lang, ctx)
    track = PassageTracker(lang, ctx, styles)
    for pg in book["pages"]:
        track.new_page([b.get("text") or "" for b in pg["blocks"] if b["type"] == "running_header"])
        chapter = None                       # never carry a body reference across pages
        for b in pg["blocks"]:
            if b["type"] in HEADING_TYPES and b.get("text"):
                track.heading(b["text"])
            elif b["type"] == "body" and b.get("text"):
                track.lemma(b["text"])
            refs, chapter = block_refs(b, lang, ctx, chapter, track.current(), styles,
                                       track.page_heading or track.page)
            if b["type"] not in NO_REFS:
                b["refs"] = refs
                allrefs += [r["osis"] for r in refs]
            else:
                b.pop("refs", None)
            if b["type"] not in FURNITURE and b["type"] != "footnote" and b.get("text"):
                b["footnote_calls"] = CALL_RE.findall(b["text"])
            else:
                b.pop("footnote_calls", None)
    book["book"]["refs"] = sort_refs(allrefs)
    return book


# ---------------------------------------------------------------------------------------------
# Building

def norm_block(b: dict) -> dict:
    t = b.get("type", "body")
    if t not in BLOCK_TYPES:
        raise ValueError(f"unknown block type {t!r}")
    out: dict = {"type": t}
    if t == "heading":
        out["level"] = int(b.get("level") or 1)
    elif b.get("level") is not None and t == "pericope_heading":
        out["level"] = int(b["level"])
    if t == "footnote":
        out["marker"] = None if b.get("marker") in (None, "") else str(b["marker"]).strip()
    if t == "scripture_quote":
        out["translation"] = b.get("translation")
        if b.get("match_ref"):
            out["match_ref"] = b["match_ref"]
        if b.get("verses"):
            verses = [{"ref": v["ref"], "text": norm_text(v.get("text"), one_line=True)}
                      for v in b["verses"]]
            # the schema holds one form: text that says more than the verses do is kept instead
            more = word_counts(b.get("text")) - word_counts(" ".join(v["text"] for v in verses))
            if not any(not w.isdigit() for w in more):
                out["verses"] = verses
                return out
    out["text"] = norm_text(b.get("text"), one_line=t in ONE_LINE)
    return out


BOX_KEYS = ("bbox", "bbox_source", "bbox_reason")
PAGE_GEOMETRY = ("width", "height", "rotation", "spread_half")


def norm_box(b: dict) -> dict:
    """Block coordinates (P4.15, docs/schema.md "Coordinates"), passed through when given: a
    box with its source, or null with a reason."""
    if "bbox" not in b:
        return {}
    if b["bbox"] is None:
        return {"bbox": None, "bbox_reason": b.get("bbox_reason") or "no_words"}
    return {"bbox": [round(float(v), 1) for v in b["bbox"]], "bbox_source": b["bbox_source"]}


def build_book(meta: dict, pages: list[dict], strip_furniture: bool = True) -> dict:
    """A schema v1 book from book metadata and per-page inputs (see the module docstring)."""
    pages = sorted(pages, key=lambda p: int(p["pdf_page"]))
    furniture = repeated_furniture(pages) if strip_furniture else set()
    out_pages = []
    words_in: list[dict] = []
    for pg in pages:
        n = int(pg["pdf_page"])
        words_in += pg["blocks"] if pg.get("blocks") is not None else [{"text": pg.get("text")}]
        printed = pg.get("printed_page")
        printed = None if printed in (None, "") else str(printed).strip()
        src = pg.get("printed_page_source") or ("page" if printed else "none")
        src = TRIAGE_SOURCE.get(src, src)
        if printed is None:
            src = "none"
        if pg.get("blocks") is not None:
            raw = pg["blocks"]
        elif strip_furniture:
            raw = plain_blocks(pg.get("text") or "", printed, furniture)
        else:
            raw = [{"type": "body", "text": p} for p in split_paragraphs(pg.get("text") or "")]
        blocks = []
        for b in raw:
            nb = norm_block(b)
            if nb.get("text") == "" and not nb.get("verses"):
                continue
            nb.update(norm_box(b))
            blocks.append(nb)
        for i, b in enumerate(blocks, 1):
            b_id = {"id": f"p{n}b{i}"}
            b_id.update(b)
            blocks[i - 1] = b_id
        q = pg.get("quality")
        out_pages.append({
            "pdf_page": n,
            "printed_page": printed,
            "printed_page_source": src,
            "route": pg.get("route") or "text_layer",
            "quality": None if q is None else round(float(q), 4),
            "escalated": bool(pg.get("escalated", False)),
            **{k: pg[k] for k in PAGE_GEOMETRY if k in pg},
            "blocks": blocks,
        })
    log_loss(f"book_json.build_book {meta.get('id')}",
             lost_words(words_in, [b for p in out_pages for b in p["blocks"]]))
    book = {"schema_version": SCHEMA_VERSION,
            "book": {k: copy.deepcopy(meta.get(k)) for k in BOOK_KEYS},
            "pages": out_pages}
    for k in ("authors", "lang", "covers", "tags", "refs"):
        book["book"][k] = book["book"][k] or []
    book["book"]["properties"] = book["book"]["properties"] or {}
    return attach_refs(book)


# ---------------------------------------------------------------------------------------------
# Validation

def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is_type(v, t: str) -> bool:
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, _TYPES[t])


def mini_validate(v, s: dict, root: dict, path: str = "") -> list[str]:
    """The JSON Schema keywords docs/book.schema.json uses, for when `jsonschema` is missing."""
    where = path or "<root>"
    if "$ref" in s:
        node = root
        for part in s["$ref"].lstrip("#/").split("/"):
            node = node[part]
        return mini_validate(v, node, root, path)
    errs: list[str] = []
    if "type" in s:
        ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if not any(_is_type(v, t) for t in ts):
            return [f"{where}: {v!r:.60} is not of type {ts}"]
    if "const" in s and v != s["const"]:
        errs.append(f"{where}: {v!r:.60} is not {s['const']!r}")
    if "enum" in s and v not in s["enum"]:
        errs.append(f"{where}: {v!r:.60} is not one of {s['enum']}")
    if isinstance(v, str):
        if len(v) < s.get("minLength", 0):
            errs.append(f"{where}: shorter than {s['minLength']}")
        if "pattern" in s and not re.search(s["pattern"], v):
            errs.append(f"{where}: {v!r:.60} does not match {s['pattern']!r}")
    if _is_type(v, "number"):
        if "minimum" in s and v < s["minimum"]:
            errs.append(f"{where}: {v} is less than {s['minimum']}")
        if "maximum" in s and v > s["maximum"]:
            errs.append(f"{where}: {v} is greater than {s['maximum']}")
    if isinstance(v, list):
        if len(v) < s.get("minItems", 0) or len(v) > s.get("maxItems", len(v)):
            errs.append(f"{where}: wrong number of items ({len(v)})")
        if s.get("uniqueItems") and len({json.dumps(x, sort_keys=True) for x in v}) != len(v):
            errs.append(f"{where}: items are not unique")
        if "items" in s:
            for i, x in enumerate(v):
                errs += mini_validate(x, s["items"], root, f"{path}/{i}".lstrip("/"))
    if isinstance(v, dict):
        for k in s.get("required", []):
            if k not in v:
                errs.append(f"{where}: {k!r} is a required property")
        props = s.get("properties", {})
        for k, x in v.items():
            if k in props:
                errs += mini_validate(x, props[k], root, f"{path}/{k}".lstrip("/"))
            elif s.get("additionalProperties") is False:
                errs.append(f"{where}: additional property {k!r} not allowed")
    for sub in s.get("allOf", []):
        errs += mini_validate(v, sub, root, path)
    if "oneOf" in s:
        n = sum(not mini_validate(v, sub, root, path) for sub in s["oneOf"])
        if n != 1:
            errs.append(f"{where}: matches {n} of the oneOf schemas, not exactly 1")
    if "not" in s and not mini_validate(v, s["not"], root, path):
        errs.append(f"{where}: matches a schema it must not match")
    if "if" in s:
        branch = s.get("then") if not mini_validate(v, s["if"], root, path) else s.get("else")
        if branch:
            errs += mini_validate(v, branch, root, path)
    return errs


def schema_errors(book: dict) -> list[str]:
    """JSON Schema errors, with the `jsonschema` package when installed, else mini_validate."""
    schema = load_schema()
    try:
        import jsonschema
    except ImportError:
        return mini_validate(book, schema, schema)
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
            for e in jsonschema.Draft202012Validator(schema).iter_errors(book)]


def validate(book: dict) -> list[str]:
    """Errors (empty list = valid): JSON Schema, then rules a schema cannot express."""
    errs = schema_errors(book)
    if errs:
        return errs
    prev = 0
    ids = set()
    for pg in book["pages"]:
        n = pg["pdf_page"]
        if n <= prev:
            errs.append(f"page {n}: pdf_page not strictly ascending")
        prev = n
        if (pg["printed_page"] is None) != (pg["printed_page_source"] == "none"):
            errs.append(f"page {n}: printed_page_source must be 'none' exactly when printed_page is null")
        for b in pg["blocks"]:
            if b["id"] in ids:
                errs.append(f"page {n}: duplicate block id {b['id']}")
            ids.add(b["id"])
            texts = [b.get("text") or ""] + [v["text"] for v in b.get("verses", [])]
            if any(re.search(r"\n\s*\n", t) for t in texts):
                errs.append(f"{b['id']}: blank line inside a block")
            if b["type"] in ONE_LINE and "\n" in (b.get("text") or ""):
                errs.append(f"{b['id']}: {b['type']} must be one line")
            if b.get("verses"):
                books = {v["ref"].split(".")[0] for v in b["verses"]}
                if len(books) > 1:
                    errs.append(f"{b['id']}: verses from more than one book")
            if "footnote_calls" in b and b["footnote_calls"] != CALL_RE.findall(b.get("text") or ""):
                errs.append(f"{b['id']}: footnote_calls do not match the calls in the text")
    return errs


# ---------------------------------------------------------------------------------------------
# Inputs from the text-layer extractor and triage

def triage_pages(book_id: str, path: Path = PAGES_PARQUET) -> dict[int, dict]:
    import pyarrow.parquet as pq
    cols = ["pdf_page", "printed_page", "printed_page_source", "route", "class", "quality"]
    rows = pq.read_table(path, columns=["book_id"] + cols,
                         filters=[("book_id", "=", book_id)]).to_pylist()
    return {int(r["pdf_page"]): r for r in rows}


def read_extract(path: Path) -> dict[int, str]:
    """Pages of a tools/ocr/extract_text.py `pdf` output (`<!-- pdf-page N -->` separators)."""
    s = path.read_text(encoding="utf-8")
    parts = re.split(r"^<!-- pdf-page (\d+) -->\n", s, flags=re.M)
    return {int(parts[i]): parts[i + 1] for i in range(1, len(parts), 2)}


def pages_from_extract(book_id: str, extract_md: Path, route: str = "text_layer") -> list[dict]:
    tri = triage_pages(book_id)
    pages = []
    for n, text in read_extract(extract_md).items():
        t = tri.get(n, {})
        pages.append({"pdf_page": n, "text": text, "printed_page": t.get("printed_page"),
                      "printed_page_source": t.get("printed_page_source"), "route": route,
                      "quality": t.get("quality"), "escalated": False})
    return pages


def dump(book: dict) -> str:
    return json.dumps(book, ensure_ascii=False, indent=1) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("from-extract", help="book JSON from a tools/ocr/extract_text.py output")
    e.add_argument("book", help="book_id, sha256 or file name in books.csv")
    e.add_argument("extract_md")
    e.add_argument("--route", default="text_layer")
    e.add_argument("--no-furniture", action="store_true", help="do not detect headers/footnotes")
    e.add_argument("-o", "--out", required=True)
    b = sub.add_parser("build", help="book JSON from a JSONL file of per-page inputs")
    b.add_argument("book")
    b.add_argument("pages_jsonl")
    b.add_argument("--no-furniture", action="store_true")
    b.add_argument("-o", "--out", required=True)
    v = sub.add_parser("validate", help="check a book JSON against schema v1")
    v.add_argument("json")
    a = ap.parse_args()

    if a.cmd == "validate":
        errs = validate(json.loads(Path(a.json).read_text(encoding="utf-8")))
        for x in errs:
            print(x)
        print("valid" if not errs else f"{len(errs)} errors")
        sys.exit(1 if errs else 0)
    meta = book_meta(find_book(a.book))
    if a.cmd == "from-extract":
        pages = pages_from_extract(meta["id"], Path(a.extract_md), a.route)
    else:
        pages = [json.loads(ln) for ln in open(a.pages_jsonl, encoding="utf-8") if ln.strip()]
    book = build_book(meta, pages, strip_furniture=not a.no_furniture)
    errs = validate(book)
    if errs:
        sys.exit("invalid book JSON:\n" + "\n".join(errs[:20]))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(dump(book), encoding="utf-8")
    n_blocks = sum(len(p["blocks"]) for p in book["pages"])
    print(f"{a.out}: {len(book['pages'])} pages, {n_blocks} blocks, "
          f"{len(book['book']['refs'])} distinct refs")


if __name__ == "__main__":
    main()
