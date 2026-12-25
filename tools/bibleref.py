# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Find Bible references in commentary text and normalise them to OSIS.

    from bibleref import find_refs
    refs = find_refs("cf. Mc 4,26-34; 6,9 e Lc 7,46", lang="it", context_book="Mark")
    [r.osis for r in refs]   # ['Mark.4.26-Mark.4.34', 'Mark.6.9', 'Luke.7.46']

What it reads (English, Italian, French, Spanish, German, Latin-style abbreviations):

- explicit references with a book name: `Mt 2, 13`, `Matt 2:13`, `Mc 4,26-34`, `Mk 4:26ff`,
  `2 Sb 16,7tt` (Vietnamese, UBKT abbreviations), `1 Cor 11:25`, `Mt. ix. 10—13` (roman
  chapters, older English), `Sal 33 (34), 8`;
- lists after one book name: `Mt 5,3-12; 6,9-13`, `John 1:46; 7:41, 52`, `At 7, 38.53`;
- references without a book (`implicit=True`, book = `context_book`): `cf. 1:34`, `(14:69)`,
  `26,2` in comma-style languages, `v. 10`, `vv. 17-18` (chapter from the last reference to the
  context book, or `context_chapter`), `cf. xxiv. 6`.

False positives it tries to avoid: dates and years, page numbers (`p. 45`, `S. 58`), modern
citations (`TDNT 5:70`, `Gray 1989: 175`, `D&A 1.361`), non-biblical ancient works
(`Sanh. 4:5`, `Isoc Or 9,21`), footnote and verse markers. Every chapter is checked against
the book's chapter count, and verses of the Gospels and Acts against the chapter's verse count.

CLI:

    uv run tools/bibleref.py page.md --lang it --book Mark        # print references found
    uv run tools/bibleref.py --eval build/lane-d/bibleref/gold.json \
        --pages build/lane-d/bibleref/heldout.json                # precision and recall
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

# ---------------------------------------------------------------------------------------------
# Books, aliases and chapter/verse counts are data (P4.29):
#   data/bible_abbrev/<lang>.csv   alias,osis,scope,source,example   one file per language
#   data/bible_abbrev/ocr.csv      OCR misreadings, used only before a chapter-and-verse number
#   data/bible_abbrev/nonbiblical.csv  non-biblical works: no bare reference right after them
#   data/bible_versification.csv   book,chapter,max_verse (largest across the P7.4 texts)
# An alias is case-sensitive; ALL-CAPS forms of names of 4+ letters are added automatically.
# osis is a book id ("Matt") or an ordinal family ("{n}Cor"; "@Mose" for German 1.-5. Mose)
# for aliases written after an ordinal ("1 Cor"). scope: "any" (every language), "lang" (this
# language or an unknown one), "only" (this language only).

DATA = Path(__file__).resolve().parent.parent / "data"
ABBREV_DIR = DATA / "bible_abbrev"
SPECIAL_TABLES = {"ocr", "nonbiblical"}

ORD_WORDS = {"I": 1, "II": 2, "III": 3, "First": 1, "Second": 2, "Third": 3, "1st": 1, "2nd": 2,
             "3rd": 3}
MOSE = {1: "Gen", 2: "Exod", 3: "Lev", 4: "Num", 5: "Deut"}
# ordinal families that map to different books: German "1. Mose"; "Reg": the corpus writes
# "1-2 Reg" for 1-2 Kings (1 Reg. 2,19 Solomon, 2 Reg. 4,43 Elisha) and "3-4 Reg" for them in
# the Vulgate/LXX numbering; after "LXX" (and in Kgdms, Regn) 1-2 are Samuel; "2 Esdr" = Neh
KGDM = {1: "1Sam", 2: "2Sam", 3: "1Kgs", 4: "2Kgs"}
FAMILY_BOOKS = {"@Mose": MOSE, "@Reg": {1: "1Kgs", 2: "2Kgs", 3: "1Kgs", 4: "2Kgs"},
                "@Kgdm": KGDM, "@Esdr": {1: "Ezra", 2: "Neh"}}


def _read_csv(path: Path) -> list[dict]:
    import csv
    with path.open(encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(f) if (r.get("alias") or r.get("token") or "").strip()
                and not (r.get("alias") or r.get("token") or "").startswith("#")]


def _load_versification() -> dict[str, list[int]]:
    out: dict[str, dict[int, int]] = {}
    import csv
    with (DATA / "bible_versification.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["book"], {})[int(r["chapter"])] = int(r["max_verse"])
    return {b: [d.get(c, 0) for c in range(1, max(d) + 1)] for b, d in out.items()}


# Verse counts per chapter for every book (largest across traditions: Joel 4, Mal 4, Ps 151,
# Dan 14 with the Greek additions, Esth 16, Bar 6 = with the Letter of Jeremiah).
VERSES: dict[str, list[int]] = _load_versification()
CHAPTERS: dict[str, int] = {b: len(v) for b, v in VERSES.items()}
MAX_VERSE = 176
SINGLE_CHAPTER = {"Obad", "Phlm", "Jude", "2John", "3John"}


def _load_aliases():
    """[(alias, osis or family, scope, table lang)] from the language tables, and OCR rows."""
    rows, ocr = [], []
    for f in sorted(ABBREV_DIR.glob("*.csv")):
        if f.stem.startswith("proposed"):
            continue
        if f.stem == "nonbiblical":
            continue
        for r in _read_csv(f):
            item = (r["alias"].strip(), r["osis"].strip(), (r.get("scope") or "any").strip(),
                    (r.get("lang") or f.stem).strip())
            (ocr if f.stem == "ocr" else rows).append(item)
    return rows, ocr


ALIASES, OCR_ALIASES = _load_aliases()
NONBIBLICAL = {r["token"].strip().rstrip(".") for r in _read_csv(ABBREV_DIR / "nonbiblical.csv")} \
    if (ABBREV_DIR / "nonbiblical.csv").exists() else set()
# ordinal families: pattern -> {ordinal: chapters}
# books outside the 73-book canon that the P7.4 texts also number (KJV apocrypha, LXX): not
# reference targets ("4 Mac 15,24" is 4 Maccabees, not a Bible reference here)
NOT_CANON = {"3Macc", "4Macc", "1Esd", "2Esd", "PrMan", "PrAzar", "Bel", "Sus", "EpJer", "AddEsth"}
ORD_FAMILIES: dict[str, dict[int, int]] = {}
for _a, _o, _s, _l in ALIASES + OCR_ALIASES:
    if _o.startswith("{n}"):
        ORD_FAMILIES[_o] = {n: CHAPTERS[_o.format(n=n)] for n in (1, 2, 3, 4)
                            if _o.format(n=n) in CHAPTERS and _o.format(n=n) not in NOT_CANON}
for _f, _m in FAMILY_BOOKS.items():
    ORD_FAMILIES[_f] = {n: CHAPTERS[b] for n, b in _m.items()}

# two-letter aliases trusted for a bare chapter ("Ps 23", "Mt 5-7")
CHAPTER_OK = {"Ps", "Mt", "Mk", "Mc", "Lk", "Lc", "Jn", "Gv", "Rm", "Dt", "Gn"}
COMMA_LANGS = {"it", "fr", "es", "de", "la", "vi", "unknown", "", None}


def _alias_ok(scope: str, table_lang: str, lang: str | None) -> bool:
    if scope == "any":
        return True
    if scope == "only":
        return lang == table_lang
    return lang in (table_lang, None, "", "unknown")


def _caps(a: str) -> list[str]:
    return [a, a.upper()] if len(a) >= 4 and a[0].isalpha() and not a.isupper() else [a]


_TABLE_CACHE: dict = {}


def _tables(lang: str | None):
    """(plain alias -> osis, ordinal alias -> family, OCR aliases, compiled head regex)."""
    key = lang or ""
    if key in _TABLE_CACHE:
        return _TABLE_CACHE[key]
    plain: dict[str, str] = {}
    ordinal: dict[str, str] = {}
    # languages own their aliases first: a page in Italian reads "Es" as Exodus
    order = sorted(ALIASES, key=lambda r: (r[3] != lang, r[2] == "any"))
    for a, osis, scope, tl in order:
        if not _alias_ok(scope, tl, lang):
            continue
        for v in _caps(a):
            if osis.startswith(("{n}", "@")):
                ordinal.setdefault(v, osis)
            else:
                plain.setdefault(v, osis)
    ocr: dict[str, str] = {}
    for a, osis, scope, tl in sorted(OCR_ALIASES, key=lambda r: (r[3] != lang, r[2] == "any")):
        if _alias_ok(scope, tl, lang) and a not in plain and a not in ordinal:
            ocr.setdefault(a, osis)
    names = sorted(set(plain) | set(ordinal) | set(ocr), key=len, reverse=True)
    alt = "|".join(re.escape(n) for n in names)
    head = re.compile(
        r"(?<![\w&/.])"
        # P5.19: no ordinal right after "digit," ("11,1\nC′ … 11,2"), and across a line break
        # only before a word of two letters or more (a one-letter alias "C" is no book there)
        r"(?:(?<!\d,)(?P<ord>[1-5]|III|II|I|First|Second|Third|1st|2nd|3rd)"
        r"(?:\.[ \t]?|\.?\n(?=[^\W\d_]{2})|[ \t])?(?=[A-ZÄÖÜÉÀ-ÝΑ-Ω]))?"
        rf"(?P<alias>{alt})(?![^\W\d_])(?![-‐][^\W\d_])"   # P5.19: not "Re-read"
        r"(?P<dot>\.)?,?"
        r"(?:[ \t]+(?P<chap>chapters?|chaps?\.|ch\.|cap\.|capp\.|capitolo|chapitre|Kap\.))?")
    _TABLE_CACHE[key] = (plain, ordinal, ocr, head)
    return _TABLE_CACHE[key]


# ---------------------------------------------------------------------------------------------
# References

@dataclass
class Ref:
    start: int
    end: int
    text: str
    book: str | None
    chapter: int | None
    verse: int | None = None
    end_chapter: int | None = None
    end_verse: int | None = None
    implicit: bool = False
    ff: bool = False                  # "ff", "f.", "ss.", "sq.": following verses
    parts: str = ""                   # verse part letters as printed ("a", "b")
    kind: str = "explicit"            # explicit, list, bare, verse_cue
    style: str = ""                   # separator style of the item (see _Parser.item)

    @property
    def osis(self) -> str | None:
        """OSIS reference, or None when the book or chapter is unknown."""
        k = self.key()
        return None if "?" in k else k

    def key(self) -> str:
        """Like osis, with '?' for an unknown book or chapter (used for scoring)."""
        b = self.book or "?"
        c = "?" if self.chapter is None else str(self.chapter)
        if self.verse is None:                      # whole chapter(s)
            s = f"{b}.{c}"
            if self.end_chapter and self.end_chapter != self.chapter:
                s += f"-{b}.{self.end_chapter}"
            return s
        s = f"{b}.{c}.{self.verse}"
        if self.end_verse is not None:
            ec = self.end_chapter if self.end_chapter is not None else c
            s += f"-{b}.{ec}.{self.end_verse}"
        return s

    def as_dict(self) -> dict:
        return {"text": self.text, "osis": self.osis, "start": self.start, "end": self.end,
                "implicit": self.implicit, "ff": self.ff, "kind": self.kind}


ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


def roman_to_int(s: str) -> int | None:
    s = s.lower()
    if not s or any(c not in ROMAN for c in s):
        return None
    total, prev = 0, 0
    for c in reversed(s):
        v = ROMAN[c]
        total += -v if v < prev else v
        prev = max(prev, v)
    # reject non-canonical forms such as "iiii" or "vx"
    return total if int_to_roman(total) == s else None


def int_to_roman(n: int) -> str:
    out = ""
    for v, r in ((100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"),
                 (4, "iv"), (1, "i")):
        while n >= v:
            out += r
            n -= v
    return out


def valid(book: str | None, ch: int | None, v: int | None = None) -> bool:
    if ch is None or ch < 1:
        return False
    if book is None:
        return ch <= 150 and (v is None or 1 <= v <= MAX_VERSE)
    if ch > CHAPTERS.get(book, 150):
        return False
    if v is None:
        return True
    if v < 1:
        return False
    counts = VERSES.get(book)
    if counts:
        return v <= counts[ch - 1]
    return v <= MAX_VERSE


# Pieces of the number grammar
DASH = r"[ \t]?[-–—][ \t]?"
FF_ANY = r"(?:[ \t]?(?:ff\.?|f\.|f(?![\w])|sqq?\.|sgg?\.|seq\.|ss\.?(?![\w])|s\.))"
FF_DE = r"(?:[ \t]?(?:ff\.?|f\.|f(?![\w])))"
# Vietnamese "tt" (tiếp theo, P8.6): "2 Sb 16,7tt", "St 1,2 tt."
FF_VI = r"(?:[ \t]?(?:ff\.?|f\.|f(?![\w])|sqq?\.|sgg?\.|seq\.|ss\.?(?![\w])|s\.|tt\.?(?![\w])))"
SEPS = {":": r"[ \t]?:[ \t]?", ",": r",[ \t]?", ",n": r",(?=\d)", ".": r"\.(?=\d)",
        "d": r"\.[ \t](?=\d)", "r": r"(?:\.,?[ \t]?|,[ \t]?)"}
RANGE_WORD = r"[ \t](?:à|al|bis|to|a)[ \t]"
CONJ = r"(?:and|e|et|y|und|và|&)"
ALT = r"\.?[ \t]?\((?:\d{1,3}|[ivxlcIVXLC]+\.?)\)[ \t]?,?[ \t]?"


class _Parser:
    def __init__(self, s: str, lang: str | None):
        self.s = s
        self.lang = lang
        self.ff_re = re.compile(FF_DE if lang == "de" else FF_VI if lang == "vi" else FF_ANY)
        # English writes "Acts 10, 15" for two chapters: a comma takes no space in en
        self.comma = ",n" if lang == "en" else ","

    def m(self, pat: str, i: int):
        return re.compile(pat).match(self.s, i)

    def chapter(self, i: int, roman: bool, arabic: bool = True):
        """Chapter number at i: (n, end, 'a' or 'r')."""
        if arabic:
            mm = self.m(r"(\d{1,3})(?!\d)", i)
            if mm:
                return int(mm.group(1)), mm.end(), "a"
        if roman:
            mm = self.m(r"([ivxlc]{1,8}|[IVXLC]{1,8})(?![\w])", i)
            if mm:
                n = roman_to_int(mm.group(1))
                if n:
                    return n, mm.end(), "r"
        return None

    def verse(self, i: int):
        """Verse at i, with part letter and ff marker: (verse, end, part, ff)."""
        mm = self.m(r"(\d{1,3})([a-d]{1,2})?(?![\d\w])", i)
        if not mm:
            mm = self.m(r"(\d{1,3})([a-d])?(?=[\s.,;:)\]\-–—]|$|f|s|tt(?![\w]))", i)
            if not mm:
                return None
        v, j, part = int(mm.group(1)), mm.end(), mm.group(2) or ""
        ff = False
        f = self.ff_re.match(self.s, j)
        if f:
            ff, j = True, f.end()
        return v, j, part, ff

    def item(self, i: int, style: str | None, roman: bool = True):
        """One chapter-and-verse item at i: (fields, end, style) or None.

        style is ':', ',' (',n' in English: no space), '.' (no space), 'd' (dot and space,
        "Luc 13. 18") or 'r' (roman chapter, "Mt. ix. 10"). The first item of a list fixes it;
        later items must use the same one. None tries them all.
        """
        if style == "r":
            c = self.chapter(i, roman=True, arabic=False)
        elif style:
            c = self.chapter(i, roman=False)
        else:
            c = self.chapter(i, roman=roman)
        if c is None:
            return None
        ch, j, chkind = c
        alt = self.m(ALT, j)
        if alt:
            j = alt.end()
        if chkind == "r":
            seps = ["r"]
        else:
            seps = [style] if style else [":", self.comma, ".", "d"]
        for sp in seps:
            ms = self.m(SEPS[sp], j)
            if not ms and alt:
                ms = self.m(r"", j)               # "Ps 89(88)13": no separator after the alternative
            if not ms:
                continue
            vv = self.verse(ms.end())
            if not vv:
                continue
            v, k, part, ff = vv
            f = {"chapter": ch, "verse": v, "parts": part, "ff": ff}
            md = self.m(DASH, k)                  # range: to a verse, or to chapter:verse
            if md and not ff:
                c2 = self.chapter(md.end(), roman=chkind == "r", arabic=chkind != "r")
                cross = None
                if c2:
                    ms2 = self.m(SEPS[sp], c2[1])
                    if ms2:
                        vv2 = self.verse(ms2.end())
                        if vv2:
                            cross = (c2[0], vv2)
                if cross:
                    f.update(end_chapter=cross[0], end_verse=cross[1][0])
                    f["parts"] += cross[1][2]
                    k = cross[1][1]
                else:
                    vv2 = _short_end(v, self.verse(md.end()))
                    if vv2 and vv2[0] > v:
                        f.update(end_verse=vv2[0])
                        f["parts"] += vv2[2]
                        f["ff"] = f["ff"] or vv2[3]
                        k = vv2[1]
            return f, k, sp
        return None

    def verse_item(self, i: int, words: bool = False):
        """Verse (or verse range) only, in the current chapter. words: allow 'v. 36 à 39'."""
        vv = self.verse(i)
        if not vv:
            return None
        v, k, part, ff = vv
        f = {"verse": v, "parts": part, "ff": ff}
        md = self.m(DASH, k) or (self.m(RANGE_WORD, k) if words else None)
        if md and not ff:
            vv2 = _short_end(v, self.verse(md.end()))
            if vv2 and vv2[0] > v:
                f.update(end_verse=vv2[0])
                f["parts"] += vv2[2]
                f["ff"] = vv2[3]
                k = vv2[1]
        return f, k


def _short_end(v: int, vv2):
    """Abbreviated range end: '31-2' is 31-32, '22-3' is 22-23."""
    if vv2 and vv2[0] <= v:
        sv, se = str(v), str(vv2[0])
        if len(se) < len(sv):
            full = int(sv[:len(sv) - len(se)] + se)
            if full > v:
                return (full,) + tuple(vv2[1:])
    return vv2


def _mk(s: str, start: int, end: int, book, f: dict, implicit: bool, kind: str,
        style: str = "") -> Ref:
    return Ref(start=start, end=end, text=s[start:end], book=book, chapter=f.get("chapter"),
               verse=f.get("verse"), end_chapter=f.get("end_chapter"),
               end_verse=f.get("end_verse"), implicit=implicit, ff=f.get("ff", False),
               parts=f.get("parts", ""), kind=kind, style=style)


def _ref_ok(book, f) -> bool:
    """True when chapter and verses exist in book. A verse that does not exist but ends in
    5 or 55 is read as OCR of "s" / "ss" (following verses: "Is 11,6s" printed, "11,65"
    read): f is then corrected in place (verse, ff)."""
    if _ref_ok_strict(book, f):
        return True
    if book is None or f.get("verse") is None:
        return False
    for key in ("end_verse", "verse"):
        v = f.get(key)
        if v is None or v < 10 or str(v)[-1] != "5":
            continue
        for cut in ((100, 10) if str(v).endswith("55") and v >= 100 else (10,)):
            g = dict(f)
            g[key] = v // cut
            if key == "verse" and g.get("end_verse") is not None:
                continue                        # "11,65-7": not a following-verses marker
            if _ref_ok_strict(book, g):
                f.update(g, ff=True)
                return True
    return False


def _ref_ok_strict(book, f) -> bool:
    if not valid(book, f.get("chapter"), f.get("verse")):
        return False
    if f.get("end_verse") is not None:
        ec = f.get("end_chapter") or f["chapter"]
        if not valid(book, ec, f["end_verse"]):
            return False
        if ec < f["chapter"] or (ec == f["chapter"] and f["end_verse"] <= f["verse"]):
            return False
    elif f.get("end_chapter") is not None and f.get("verse") is not None:
        return False
    return True


# after a verse in a list: text that shows the number was a chapter instead ("7:41" in
# "1:46; 7:41, 52", "38" in "XI, 38. 45" is a verse)
CHAPTER_NEXT = {":": r"[ \t]?:[ \t]?\d", ",": r",\d", ",n": r",\d", ".": r"\.\d",
                "d": r"\.[ \t]\d"}
LIST_NEW = r"[ \t]?;[ \t]*(?:" + CONJ + r"[ \t]+)?"
LIST_COMMA = r",[ \t]*(?:" + CONJ + r"[ \t]+)?|[ \t]+" + CONJ + r"[ \t]+"
# comma style: a conjunction before a full chapter,verse item ("Ct 1,12 e 4,13-14")
LIST_CONJ_CV = r"[ \t]+" + CONJ + r"[ \t]+(?=\d{1,3},[ \t]?\d)"
# a short gloss between two items of a named book's list: "Song 1:12 (the nard) and 4:13-14"
# (feedback case bibleref-list-broken-by-gloss). No digits, no book name, at most 8 words.
GLOSS = re.compile(r"[ \t]*\(([^()\n\d]{1,80})\)")
GLOSS_MAX_WORDS = 8


def _continue_list(p: _Parser, j: int, book, style: str, ch: int, implicit: bool,
                   out: list[Ref], head) -> int:
    """Read the items that follow a first reference: '; 6,9', ', 52', '.53', ' and 22'.

    A list after a named book may skip one short parenthetical gloss before a separator and a
    full chapter-and-verse item: 'Song 1:12 (the nard) and 4:13-14' keeps Song."""
    s = p.s
    glossed = implicit                  # bare lists never skip a gloss
    # separators that start a new chapter-and-verse item, and those that add a verse
    item_seps = [LIST_NEW]
    verse_seps = []
    if style in (":", ",n", ".", "d", "r"):
        item_seps.append(LIST_COMMA)
        verse_seps.append(LIST_COMMA)
    if style == ",":
        verse_seps.append(r"\.(?=\d)")                   # Italian, German "7, 38.53"
        item_seps.append(r"[ \t]?:[ \t]+(?=\d{1,3},)")   # OCR ':' for ';': "(Dt 6, 13: 10, 20)"
        item_seps.append(LIST_CONJ_CV)
    if style in ("d", "r"):
        verse_seps.append(r"\.[ \t]+(?=\d)")             # French "Dan. XI, 40. 45"
    while True:
        progressed = False
        for sp in item_seps:
            ms = p.m(sp, j)
            if not ms:
                continue
            k0 = ms.end()
            if head.match(s, k0):                       # next item names its own book
                return j
            it = p.item(k0, style)
            if it and _ref_ok(book, it[0]):
                f, k, _ = it
                out.append(_mk(s, k0, k, book, f, implicit, "list", style))
                ch, j, progressed = f.get("end_chapter") or f["chapter"], k, True
                break
        if progressed:
            continue
        for sp in verse_seps:
            ms = p.m(sp, j)
            if not ms:
                continue
            vi = p.verse_item(ms.end())
            if not vi:
                continue
            f, k = vi
            if p.m(CHAPTER_NEXT.get(style, r"(?!)"), k):
                continue                                # the number was a chapter
            if _ref_ok(book, {"chapter": ch, **f}):
                f["chapter"] = ch
                out.append(_mk(s, ms.end(), k, book, f, implicit, "list", style))
                j, progressed = k, True
                break
        if not progressed and not glossed:
            glossed = True
            mg = GLOSS.match(s, j)
            if (mg and len(mg.group(1).split()) <= GLOSS_MAX_WORDS
                    and not head.search(mg.group(1))):
                ms = p.m(LIST_COMMA, mg.end())
                k0 = ms.end() if ms else None
                if k0 is not None and not head.match(s, k0):
                    it = p.item(k0, style)
                    if it and it[0].get("verse") is not None and _ref_ok(book, it[0]):
                        f, k, _ = it
                        out.append(_mk(s, k0, k, book, f, implicit, "list", style))
                        ch, j, progressed = f.get("end_chapter") or f["chapter"], k, True
        if not progressed:
            return j


# Words that may stand right before a bare reference ("cf. 1:34", "In 8:1-17", "vedi 27,55")
CUES = {"cf", "cf.", "cfr", "cfr.", "vgl", "vgl.", "see", "voir", "vedi", "siehe", "s.", "e.g.",
        "i.e.", "z.b.", "par.", "par", "ad", "in", "and", "e", "et", "y", "und", "also", "or",
        "contrast", "compare", "comp.", "with", "to", "from", "of", "on", "at", "a", "da", "di",
        "dans", "en", "zu", "bei", "nach", "con", "come", "como", "with", "against"}
TITLE_CUES = {"in", "see", "cf", "cf.", "cfr", "cfr.", "vgl", "vgl.", "voir", "vedi", "siehe", "also",
              "compare", "contrast", "and"}
BLOCK_LOWER = {"p", "pp", "s", "ss", "n", "nn", "no", "nr", "vol", "voll", "col", "coll", "fol",
               "fig", "l", "ll", "line", "lines", "page", "pages", "seite", "seiten", "note",
               "nota", "art", "bd", "t", "tom", "tome", "ed", "hg", "nos", "n°", "anm", "§",
               "lin", "pag", "cap", "chap", "ch", "chapter", "kap", "capitolo", "chapitre"}
# A comma decimal next to a quantity word is a number, not chapter,verse (review 2026-11-24)
QUANTITY_AFTER = re.compile(
    r"[ \t]?(?:%|‰|milion[ei]|miliard[oi]|million(?:s|en)?|milliard(?:s|en)?|Millionen|Milliarden"
    r"|mila|mille|Tausend|thousand|(?:km|kg|cm|mm|ha)\b|metri|mètres|Meter|litri|litres"
    r"|per[ \t]?cent|percent|pour[ \t]cent|per[ \t]cento|Prozent|por[ \t]ciento"
    r"|volte|fois|times|mal\b|anni|ans|years|Jahre|figli|enfants|euro|€|\$|dollari|lire|franchi|francs)",
    re.I)
QUANTITY_BEFORE = re.compile(
    r"(?:\b(?:circa|ca\.|environ|ungefähr|etwa|about|approx\.?|media\s+di|moyenne\s+de|"
    r"pari\s+a|oltre|più\s+di|meno\s+di|plus\s+de|moins\s+de|mehr\s+als)|[€$£])[ \t]*$", re.I)
NONBIBLICAL_LOWER = {t.lower() for t in NONBIBLICAL}
TIME_AFTER = re.compile(r"[ \t]?(?:a\.?m\.?|p\.?m\.?|Uhr|h\b|heures|ore)", re.I)


def _nonbiblical(tok: str) -> bool:
    t = tok.strip("([“\"'*,;:").rstrip(".")
    return bool(t) and (t in NONBIBLICAL or (len(t) >= 4 and t.lower() in NONBIBLICAL_LOWER))


def _book_word(w: str) -> bool:
    """A word that names a Bible book in some table ("Gospel" does not)."""
    w = w.strip("«“\"»”").rstrip(".")
    return any(w == a for a, *_ in ALIASES)


def _blocked(s: str, i: int, prev_ref_end: int) -> bool:
    """True when the text right before a bare number at i says it is not a reference."""
    k = i
    while k > 0 and s[k - 1] in " \t ":
        k -= 1
    if k == 0:
        return False
    if k == prev_ref_end:                     # sequence "3,29 4,38 7,6"
        return False
    c = s[k - 1]
    if c == "\n":
        # a line break: look at the end of the previous line ("Cf. also Jub\n1:21");
        # a number after a finished sentence starts a line of its own (a lemma)
        k2 = k - 1
        while k2 > 0 and s[k2 - 1] in " \t ":
            k2 -= 1
        m = re.search(r"(\S+)$", s[max(0, k2 - 40):k2])
        tok = m.group(1) if m else ""
        # only a non-biblical work blocks across a line break: a heading line ("Foolish
        # Builders\n7:24-27") or a wrapped sentence may end in any word
        return _nonbiblical(tok)
    if c == "," and re.search(r"(?:\d|\b[IVXLCivxlc]+),$", s[max(0, k - 12):k]):
        return True                           # "Princ I, 5, 5", "c. pl. II, 9, 9"
    if c == ",":
        # "Delorme, Annonce, 1:43", "Standaert, Évangile, 1:75": author, short title, then
        # volume:page (two capitalised items before the number, each followed by a comma)
        m = re.search(r"(?<![\w.])([A-ZÀ-Ý][\w'’.-]*),[ \t]+([A-ZÀ-Ý«“\"][\w'’.»”\"-]*"
                      r"(?:[ \t]+[\w'’.»”\"-]+){0,3}),$", s[max(0, k - 80):k])
        if m and m.group(1).rstrip(".").lower() not in CUES and not _book_word(m.group(2)):
            return True
        return False
    if c == "(":
        # "Didaché (8,3)", "Jub. (1:21)": the work named right before the bracket
        m = re.search(r"(\S+)\s*$", s[max(0, k - 41):k - 1])
        if m and _nonbiblical(m.group(1)):
            return True
        return False
    if c in "[;:—–|«»\"“”'‘’/=":
        return False
    m = re.search(r"(\S+)$", s[max(0, k - 40):k])
    tok = m.group(1) if m else ""
    low = tok.lower().strip("([“\"'*")
    if any(ch.isdigit() for ch in tok):
        return True
    tok = tok.lstrip("([“\"'*«")              # "(Qid 2,1)", "(Yoma 5,13)": the word, not the bracket
    if low.rstrip(".") in SECTION_WORDS:
        return False                          # "SECONDA SEZIONE 3,7 — 6,6a", "Part 2:1-3:6"
    if low in CUES and (tok[:1].islower() or low in TITLE_CUES):
        return False
    if low.rstrip(".") in BLOCK_LOWER:
        return True
    if tok.endswith("."):                    # an abbreviation: "Ḥul.", "Ta'an.", "Antiq."
        return True
    if tok[:1].isupper():                    # "TDNT 5:70", "Isoc Or 9,21", "CHAPTER TEN 10:11"
        return True
    return False


def _heading_spans(s: str) -> list[tuple[int, int]]:
    """Spans of heading-like lines: markdown headings, running headers, short lines."""
    spans = []
    for m in re.finditer(r"<!--\s*header\s*-->(.*?)<!--\s*/header\s*-->", s, re.S):
        spans.append((m.start(1), m.end(1)))
    pos = 0
    for line in s.split("\n"):
        t = line.strip()
        if t.startswith("#") or (0 < len(t) <= 60 and not t.startswith(("[", "|", "<!--"))):
            spans.append((pos, pos + len(line)))
        pos += len(line) + 1
    return spans


# OCR digit confusions right after a book name: "Mt l,5", "Mc 1l,3", "Lc I0,2" (same length)
_OCR_DIGIT = re.compile(r"(?<=[\s.])([\dlI]{1,3})([,:.][ \t]?)([\dlI]{1,3})(?![\w])")


def _ocr_digits(s: str, head) -> str:
    out = list(s)
    for mh in head.finditer(s):
        m = _OCR_DIGIT.match(s, mh.end() + (1 if s[mh.end():mh.end() + 1] in " \t" else 0))
        if not m:
            continue
        a, c = m.group(1), m.group(3)
        if not (re.search(r"\d", a) or re.search(r"\d", c)):
            continue                         # "Is I, l": no real digit at all
        for g in (1, 3):
            if re.fullmatch(r"I{2,3}", m.group(g)):
                continue                     # P5.19: "Dan., II, 23" is roman 2, not 11
            for j in range(m.start(g), m.end(g)):
                if out[j] in "lI":
                    out[j] = "1"
    return "".join(out)


# heading words after which a bare range is the section's passage, not a citation
SECTION_WORDS = {"sezione", "parte", "section", "part", "partie", "teil", "abschnitt", "sección",
                 "seccion", "secção", "pericope", "péricope", "perikope", "pericopa", "brano",
                 "passage", "passaggio", "pasaje", "unit", "unità", "unité"}

# a word right before a book alias that makes it the title of another work: Origen's
# commentaries and homilies (`Cm Mt`, `Om Nm`), Seneca's letters (`Sen Ep`), Plutarch's Lives
# (`Plut Rom`), Ignatius' letters (`Ign Eph`), the Testaments of the Twelve Patriarchs
# (`TestXII Dan`, `test. Iud.`), Tertullian (`Adv. Iud.`)
WORK_PREFIX = {"Cm", "Om", "Hom", "Comm", "Sen", "Plut", "Ign", "TestXII", "Test", "test", "T",
               "Adv", "adv", "Iren", "Orig", "Clem", "Polyc", "Barn", "Herm", "Tert", "Cypr",
               "Aug", "Hier", "Ambr", "Chrys", "Eus", "Just", "Philo", "Ios", "Josephus"}

# book names that are mostly people in a Gospel commentary: no bare reference is given to
# them because they are named nearby ("John (3:4)" is the Baptist, not the Gospel)
PERSON_NAMES = {"John", "Jean", "Juan", "Giovanni", "Johannes", "Jo", "Io", "Joh", "Peter",
                "Pierre", "Pietro", "Pedro", "Petrus", "James", "Jacques", "Giacomo", "Santiago",
                "Jakobus", "Jude", "Judas", "Giuda", "Daniel", "Daniele", "Samuel", "Samuele",
                "Ruth", "Rut", "Job", "Esther", "Ester", "Judith", "Judit", "Giuditta", "Tobia",
                "Tobias", "Mose", "Moïse", "Mosè", "Moses", "Moisés"}

# a sentence end between two positions: ". Next", "? Next", a paragraph break
_SENT_END = re.compile(r"[.!?][)\]”\"»]?\s+(?=[A-ZÀ-ÝΑ-Ω«“\"(])|\n\s*\n")
# what may stand between a list's last item and a bare number that continues the list
_LIST_GAP = re.compile(r"(?:[\s;,:.\d()\[\]–—-]|\b(?:e|et|y|and|und|cf|cfr|vgl|ss|s|ff|f|sq|sqq|sgg)\b\.?)*")


@dataclass
class Passage:
    """The passage being commented: book, chapter (and verses) from a heading or header."""
    book: str
    chapter: int
    verse: int | None = None
    end_chapter: int | None = None
    end_verse: int | None = None
    source: str = ""

    def chapter_for(self, v: int | None) -> int:
        """The chapter of verse v inside a passage that may span two chapters."""
        if self.end_chapter and self.end_chapter != self.chapter and v is not None:
            if self.verse is not None and v < self.verse and v <= (self.end_verse or 0):
                return self.end_chapter
        return self.chapter

    @classmethod
    def of(cls, r: "Ref", source: str = "") -> "Passage | None":
        if r.book is None or r.chapter is None:
            return None
        return cls(r.book, r.chapter, r.verse, r.end_chapter, r.end_verse, source)


def passage_of(text: str, lang: str | None, context_book: str | None,
               source: str = "") -> Passage | None:
    """The first reference to the context book (else any book) in a heading or header line."""
    refs = [r for r in find_refs(text, lang, context_book) if r.chapter is not None
            and r.kind != "verse_cue"]
    for r in refs:
        if r.book == context_book:
            return Passage.of(r, source)
    return Passage.of(refs[0], source) if refs else None


class PassageTracker:
    """The passage being commented, followed through a book in reading order.

    A pericope heading or heading with a reference to the book, or a running header with
    one, sets the passage. It holds on later pages whose headers carry no reference, but not
    for ever: a header's passage for HEADER_PAGES pages, a heading's for HEADING_PAGES (a
    long section). `current()` is, in order: a heading on this page, the page's running
    header, the passage carried from earlier pages. Body references never move it, so a
    passing cross-reference ("cf. Mark 9:7") cannot make "v. 3" stale.
    """

    HEADER_PAGES = 2
    HEADING_PAGES = 12

    def __init__(self, lang: str | None, book: str | None, styles=frozenset()):
        self.lang, self.book, self.styles = lang, book, styles
        self.carry: Passage | None = None
        self.age = 0
        self.page: Passage | None = None
        self.page_heading: Passage | None = None

    def _of(self, text: str, source: str) -> Passage | None:
        refs = [r for r in find_refs(text, self.lang, self.book, styles=self.styles)
                if r.chapter is not None and r.kind != "verse_cue" and r.book]
        if self.book:
            refs = [r for r in refs if r.book == self.book]
        return Passage.of(refs[0], source) if refs else None

    def new_page(self, headers: list[str]) -> None:
        self.page_heading = self.page = None
        self.age += 1
        if self.carry is not None:
            limit = self.HEADING_PAGES if self.carry.source == "heading" else self.HEADER_PAGES
            if self.age > limit:
                self.carry = None
        for h in headers:
            ps = self._of(h, "running_header")
            if ps:
                self.page = self.carry = ps
                self.age = 0
                break

    def heading(self, text: str) -> Passage | None:
        ps = self._of(text, "heading")
        if ps:
            self.carry = self.page_heading = ps
            self.age = 0
        return ps

    def lemma(self, text: str) -> Passage | None:
        """A paragraph that opens with a verse range of the book ("25, 1-13. Les dix
        vierges", "Mk 4.26-29 The seed growing secretly"): a pericope heading typed as body."""
        line = text.lstrip().split("\n", 1)[0][:100]
        refs = [r for r in find_refs(line, self.lang, self.book, styles=self.styles)
                if r.kind != "verse_cue" and r.book == self.book and r.chapter is not None]
        if refs and refs[0].start <= 3 and refs[0].end_verse is not None:
            ps = Passage.of(refs[0], "heading")
            self.carry = self.page_heading = ps
            self.age = 0
            return ps
        return None

    def current(self) -> Passage | None:
        return self.page_heading or self.page or self.carry


def book_styles(texts, lang: str | None, book: str | None, min_refs: int = 10) -> frozenset:
    """Separator styles a book uses in most of its explicit chapter-and-verse references
    ("." for `Mk 4.3`, "d" for `Luc 13. 18`), so that its bare `4.3` can be read too."""
    import collections
    c: collections.Counter = collections.Counter()
    for t in texts:
        for r in find_refs(t, lang, book):
            if r.kind == "explicit" and r.verse is not None and r.style:
                c[r.style] += 1
    n = sum(c.values())
    return frozenset(st for st in (".", "d") if n >= min_refs and c[st] >= 0.5 * n)


def find_refs(text: str, lang: str | None = None, context_book: str | None = None,
              context_chapter: int | None = None, passage: Passage | None = None,
              styles: set | frozenset = frozenset()) -> list[Ref]:
    """All Bible references in text, in order. See the module docstring.

    passage: the pericope or chapter being commented (from the page's heading or running
    header), used for verse cues ("v. 10") that the text itself does not place.
    styles: separator styles the book uses for its references ("." for `Mk 4.3`, "d" for
    `Luc 13. 18`); bare references in those styles are then read even when the text does not
    show the style itself.
    """
    if lang == "unknown":
        lang = None
    s = text.replace("*", " ")              # markdown emphasis; same length keeps offsets
    plain, ordinal, ocr, head = _tables(lang)
    s = _ocr_digits(s, head)
    p = _Parser(s, lang)
    refs: list[Ref] = []
    covered: list[tuple[int, int]] = []
    mentions: list[tuple[int, int, str]] = []   # every book name seen: (start, end, book)

    # P5.19: the number list after a non-biblical work ("Lev. Rab. 6:6; 15:2"); an item never
    # ends before a capital, so the ordinal of the next book stays ("1 Esd 6:14; 2 Macc 7:34")
    _NUMLIST = re.compile(r"[ \t.,]*\(?[ \t]*\d{1,3}(?:[ \t]?[,:.][ \t]?\d{1,3}[a-d]?)?(?:[ \t]?[-–][ \t]?\d{1,3})?"
                          r"(?:[ \t]?[;,.][ \t]?(?:and |e |et )?\d{1,3}(?:[ \t]?[,:.][ \t]?\d{1,3}[a-d]?)?(?:[ \t]?[-–][ \t]?\d{1,3})?"
                          r"(?![ \t]*\.?[ \t]*[A-ZÀ-ÝΑ-Ω]))*")

    def _swallow(j):
        mm = _NUMLIST.match(s, j)
        if mm and re.search(r"\d", mm.group(0)):
            covered.append((j, mm.end()))
            return mm.end()
        return j

    # 1. explicit references: book name + numbers, and the lists that follow
    for mh in head.finditer(s):
        alias, ordn = mh.group("alias"), mh.group("ord")
        book, st0 = None, mh.start()
        is_ocr = alias in ocr and alias not in plain and alias not in ordinal
        if ordn and ordn in ("I", "II", "III") and len(alias) == 1 and mh.end("ord") == mh.start("alias"):
            whole = ordn + alias                # "IS 30, 27" (Is), "IR": not "I S" (1 Sam)
            if whole in ocr or whole in plain:
                alias, ordn, is_ocr = whole, None, whole not in plain
            else:
                continue
        if ordn:
            n = ORD_WORDS.get(ordn) or int(ordn)
            pat = ordinal.get(alias) or (ocr.get(alias) if is_ocr and ocr.get(alias, "").startswith("{") else None)
            if pat in FAMILY_BOOKS:
                fam = FAMILY_BOOKS[pat]
                if pat == "@Reg" and re.search(r"\b(?:LXX|Vg|Vulg)\.?\s*$", s[max(0, mh.start() - 8):mh.start()]):
                    fam = KGDM
                book = fam.get(n)
            elif pat and n in ORD_FAMILIES.get(pat, {}):
                book = pat.format(n=n)
            elif (alias in plain or is_ocr) and re.search(r"\d[ \t]?[-–]$", s[:mh.start()]):
                # "vv. 1-5 Mark 5:2", "vv. 3-4 Mc 1,1": the digit ends a verse range before
                # a plain book name (review 2026-11-24)
                book, st0 = plain.get(alias) or ocr.get(alias, "").split("|")[0], mh.start("alias")
            elif alias in plain:
                # P5.19: "4 Esdra 7,28; 13,32": the list is no reference; not after a number on
                # the line before ("DAY 3\nMatthew 10:16") or before a Gospel ("1 Matt")
                if (alias not in PERSON_NAMES and not re.match(r"[ \t.,]*\(", s[mh.end():])
                        and "\n" not in s[mh.end("ord"):mh.start("alias")]
                        and plain[alias] not in ("Matt", "Mark", "Luke", "John", "Acts")):
                    _swallow(mh.end())
                continue                     # "4 Ezra", "1 Matt": not a biblical book
        else:
            if alias in plain:
                book = plain[alias]
            elif is_ocr and not ocr[alias].startswith("{"):
                # "Mark|Matt": OCR of Mt and Mc both give "Me"; the commented Gospel wins
                opts = ocr[alias].split("|")
                book = context_book if context_book in opts else opts[0]
            elif alias in ordinal:
                # P5.19: "[4] Maccabees 15:16, 30; 16:14"; not a short alias ("M, 5, 38" is OCR
                # of Mt, "Ch. 5:5" a chapter)
                if (len(alias) >= 4 and alias not in PERSON_NAMES
                        and not re.match(r"[ \t.,]*\(", s[mh.end():])):
                    _swallow(mh.end())
                continue                     # "Cor 3:4" without ordinal: not trusted
        if book is None or book.startswith("{"):
            continue
        pre = re.search(r"(\S+)\s?$", s[max(0, st0 - 12):st0])
        pw = pre.group(1).strip("([“\"'«").rstrip(".") if pre else ""
        if pw in WORK_PREFIX or (pw == "Ps" and alias.startswith("Sal")):
            continue                         # "Sen Ep 62,3", "Ign Eph 3,2", "Om Nm VII, 6", "Ps Sal 17"
        glued = s[mh.end("alias"):mh.end("alias") + 1].isdigit()
        if glued and (len(alias) < 2 or mh.group("dot") or mh.group("chap")):
            continue
        if any(a <= st0 < b for a, b in covered):
            continue
        # "Guelich, Mark, 4", "Pesch, Markus, 2:45", "Johannes, 10": author, short title, page
        name_comma = (mh.group("dot") is None and s[mh.end("alias"):mh.end("alias") + 1] == ","
                      and len(alias) >= 4)
        if name_comma and re.search(r"[^\W\d_][\w'’.-]*,[ \t]*$", s[max(0, st0 - 40):st0]):
            continue
        ms = p.m(r"[ \t ]*\n?[ \t ]*", mh.end())
        j0 = ms.end()
        out: list[Ref] = []
        paren = None
        if not is_ocr and len(alias) >= 3 and alias not in PERSON_NAMES:
            mp = p.m(r"\([ \t]?", j0)       # "Isaiah (7.14)", "Colossesi (2,18", "Marc (4,33-34)"
            paren = mp.end() if mp else None
        if mh.group("chap"):
            it = None                        # "Matthew chapter 18": a chapter reference
        elif book in SINGLE_CHAPTER:
            it = p.item(j0, None)
            if not (it and it[0]["chapter"] == 1):
                vi = p.verse_item(j0)
                it = None
                if vi:
                    vi[0]["chapter"] = 1
                    it = (vi[0], vi[1], ":")
        else:
            it = p.item(j0, None)
            if not it and paren is not None:
                it = p.item(paren, None, roman=False)
                if it and it[0].get("verse") is None:
                    it = None
        if glued and not (it and it[0].get("verse") is not None):
            continue                         # "Ef4,18" yes; "Mt5" or "ABD1" no
        if is_ocr:
            # an OCR alias needs chapter and verse after it; with several readings ("Mark|Matt",
            # "Mal|Matt") the commented Gospel first, then the first one the numbers fit
            if not (it and it[0].get("verse") is not None):
                continue
            opts = (ocr.get(alias) or "").split("|")
            if not (alias == "Mr" and lang == "en"):    # P5.19: English "Mr" is Mark first
                opts = sorted(opts, key=lambda o: o != context_book)
            fit = [o for o in opts if not o.startswith("{") and _ref_ok(o, dict(it[0]))]
            if not fit:
                continue
            book = fit[0]
        if it and _ref_ok(book, it[0]):
            f, k, style = it
            out.append(_mk(s, st0, k, book, f, False, "explicit", style))
            _continue_list(p, k, book, style, f.get("end_chapter") or f["chapter"], False,
                           out, head)
        elif (book not in SINGLE_CHAPTER and not name_comma
              and (len(alias) >= 3 or alias in CHAPTER_OK or ordn or mh.group("chap"))):
            # whole chapters: "Ps 23", "Matt 5-7", "Mark 13", "Acts 10, 15"
            chap = r"(\d{1,3})(?:" + DASH + r"(\d{1,3}))?(?![\d:,.]\d|[\d\w%])"
            k = j0
            while True:
                mc = p.m(chap, k)
                if not mc:
                    break
                c1 = int(mc.group(1))
                c2 = int(mc.group(2)) if mc.group(2) else None
                if not valid(book, c1) or (c2 is not None and (not valid(book, c2) or c2 <= c1)):
                    break
                start = st0 if not out else k
                out.append(_mk(s, start, mc.end(), book, {"chapter": c1, "end_chapter": c2},
                               False, "explicit" if start == st0 else "list"))
                nx = p.m(r"(?:,[ \t]*(?:and[ \t]+)?|[ \t]+(?:and|e|et|y|und)[ \t]+)(?=\d)", mc.end())
                if not nx or p.item(nx.end(), None, roman=False):
                    break
                k = nx.end()
        mentions.append((st0, mh.end("alias"), book, alias))
        if out:
            refs.extend(out)
            covered.append((st0, out[-1].end))

    def free(i: int) -> bool:
        return not any(a <= i < b for a, b in covered)

    def book_for_bare(i: int, f: dict) -> str | None:
        """The book of a bare reference: the book of a list it continues ("Prov 14,20; 19,4"
        after an interruption), else the context book, else the book named just before when
        the numbers do not fit the context book ("Matthew (26:70)" in a commentary on Mark)."""
        prev = [r for r in refs if r.end <= i and r.book]
        if prev:
            last = max(prev, key=lambda r: r.end)
            gap = s[last.end:i]
            # a lemma: a number at a line start right after a reference line with nothing
            # between ("Testo parallelo: Mt 15,21-28\n7,24 Di là"); a wrapped list has its ";"
            lemma = "\n" in gap and not gap.strip()
            # P5.19: the gap closes a bracket in which last's book was named: "(cf. 3:10; Luke
            # 3:9); 13:30" goes back to the context book; "Acts 11:27-28a (11:28b-30); 21:10"
            # and "1 Kgs 20:23 [21:19]; 22:38" (book named before the bracket) stay
            closes = gap.count(")") + gap.count("]") > gap.count("(") + gap.count("[")
            opened_before = False
            if closes:
                ob = max(s.rfind("(", 0, last.start), s.rfind("[", 0, last.start))
                if ob > max(s.rfind(")", 0, last.start), s.rfind("]", 0, last.start),
                            s.rfind("\n\n", 0, last.start)):
                    named = [a for a, _b, bk, _al in mentions if bk == last.book and a <= last.start]
                    opened_before = not named or max(named) > ob
            if (last.book != context_book and not lemma and len(gap) <= 30 and _LIST_GAP.fullmatch(gap)
                    and not (closes and opened_before)    # P5.19: "(cf. 3:10; Luke 3:9); 13:30"
                    and _ref_ok(last.book, f)):
                return last.book
            # a list with a short gloss after an item: "Sap. 5,2: «vedere»; 5,4"
            if (last.book != context_book and len(gap) <= 60 and gap.rstrip().endswith(";")
                    and not (closes and opened_before)    # P5.19: same bracket guard
                    and not _SENT_END.search(s, last.end, i) and _ref_ok(last.book, f)):
                return last.book
        nb = named_book(i, f)
        if nb:
            return nb
        if _ref_ok(context_book, f):
            return context_book
        para = s.rfind("\n\n", 0, i)
        for a, b, bk, _al in reversed(mentions):
            if b <= i and a > para and i - b <= 200:
                return bk if _ref_ok(bk, f) else False
        return False

    def named_book(i: int, f: dict) -> str | None:
        """A book named (without numbers) shortly before in the same sentence: "St John
        ... (18.28)", "a los Gálatas («...», 4,4)". Not personal names (John, Peter)."""
        for a, b, bk, al in reversed(mentions):
            if b > i:
                continue
            if i - b > 80 or _SENT_END.search(s, b, i) or "|" in s[b:i]:
                return None                  # (a table column is not a sentence)
            if any(r.start == a for r in refs):
                return None                  # the name heads a reference of its own
            if al in PERSON_NAMES:
                continue                     # "Apocalypse de Jean (1, 7)": look further back
            if bk == context_book:
                return None
            return bk if _ref_ok(bk, dict(f)) else None
        return None

    # 2. bare chapter-and-verse (implicit book): colon style always, comma style in languages
    #    that write it, roman style after a cue, dot styles on pages or in books whose
    #    explicit references use them ("Matt 21.28" makes "21.11" a reference on the same page)
    styles_seen = {r.style for r in refs} | set(styles)
    bare = [(r"(?<![\w.:,/&\-–])(\d{1,3})[ \t]?:[ \t]?\d{1,3}", ":")]
    if lang in COMMA_LANGS:
        bare.append((r"(?<![\w.:,/&\-–])(\d{1,3}),[ \t]?\d{1,3}(?![\d,]|\.\d{3})", ","))
    else:
        bare.append((r"(?<![\w.:,/&\-–])(\d{1,3}),\d{1,3}(?![\d,]|\.\d{3})", ",n"))
    # "v. 40" is a verse cue, not chapter 5
    bare.append((r"(?<![\w.])(?!v\.)([ivxlc]{1,8})\.[ \t]?\d{1,3}", "r"))
    bare.append((r"(?<![\w.])([IVXLC]{1,8}),[ \t]?\d{1,3}", "R"))        # French "cf. V, 41"
    if "." in styles_seen:
        bare.append((r"(?<![\w.:,/&\-–$£€])(\d{1,3})\.\d{1,3}(?![\d.,]\d)", "."))
    if "d" in styles_seen:
        bare.append((r"(?<![\w.:,/&\-–])(\d{1,3})\.[ \t]\d{1,3}(?![\d.,]\d)", "d"))
    cands = sorted((mb.start(), st) for pat, st in bare for mb in re.finditer(pat, s))
    prev_end = -1
    for i, want in cands:
        if not free(i):
            continue
        if want in ("r", "R"):               # roman: only after a cue word or an opening bracket
            before = s[max(0, i - 8):i].rstrip()
            if not (before.endswith(("(", "cf.", "Cf.", ";", ",")) or
                    re.search(r"\b(cf|see|in|and)\.?$", before)):
                continue
        if _blocked(s, i, prev_end):
            mt = re.search(r"(\S+)\s*\(?\s*$", s[max(0, i - 41):i])
            if mt and mt.group(1).strip("([“\"'*,;:").rstrip(".") in NONBIBLICAL:
                _swallow(i)                   # P5.19: "Lev. Rab. 6:6; 15:2": the whole list
            continue
        it = p.item(i, "r" if want == "R" else want)
        if not it:
            continue
        f, k, style = it
        if want == "R" and p.m(r",[ \t]?\d", k):
            continue                          # "Princ I, 5, 5; III, 5, 5": book, chapter, section
        if p.m(r"[ \t]?[:,]\d", k) or TIME_AFTER.match(s, k) or p.m(r"[ \t]?%", k):
            continue
        if style in (",", ".", "d") and (QUANTITY_AFTER.match(s, k)
                                         or QUANTITY_BEFORE.search(s[max(0, i - 30):i])):
            continue                          # "circa 2,5 milioni", "3.5 per cent"
        if style in (".", "d") and p.m(r"\.\d", k):
            continue
        if style == "." and f.get("end_verse") is None and not f.get("ff"):
            # "3.1 Introduction": a section number at a line start, not a reference
            ls = s.rfind("\n", 0, i) + 1
            if not s[ls:i].strip() and p.m(r"[ \t]+[A-ZÀ-Ý]", k):
                continue
        bk = book_for_bare(i, f)
        if bk is False:
            continue
        out = [_mk(s, i, k, bk, f, True, "bare", style)]
        _continue_list(p, k, bk, style, f.get("end_chapter") or f["chapter"], True, out, head)
        refs.extend(out)
        covered.append((i, out[-1].end))
        prev_end = out[-1].end

    # 3. verse cues: "v. 10", "vv. 17-18", "vv 3, 4", "vv. 3 e 13", "verse 5", "v. 36 à 39"
    #    (Greek nu for v in OCR: "νν. 52-54")
    cue = re.compile(r"(?<![\w])(vv?|νν?|vs|vss|verses?|versetti|versetto|versets?|Verses?|Vers|"
                     r"VERSETTO|versículos?|vers)\.?[ \t]?(?=\d)")
    for mc in cue.finditer(s):
        if not free(mc.start()):
            continue
        vi = p.verse_item(mc.end(), words=True)
        if not vi:
            continue
        f, k = vi
        if p.m(r"[ \t]?[:,.]\d", k):
            continue                          # "v. 3:4" is a chapter reference, read above
        out = [_mk(s, mc.start(), k, context_book, f, True, "verse_cue")]
        while True:
            ms = p.m(r"(?:,[ \t]*(?:" + CONJ + r"[ \t]+)?|[ \t]+" + CONJ + r"[ \t]+|\.(?=\d))", k)
            if not ms:
                break
            vi = p.verse_item(ms.end(), words=True)
            if not vi or p.m(r"[ \t]?:\d", vi[1]):
                break
            f, k = vi
            out.append(_mk(s, ms.end(), k, context_book, f, True, "verse_cue"))
        refs.extend(out)
        covered.append((mc.start(), out[-1].end))

    refs.sort(key=lambda r: r.start)

    # 4. chapters (and books) for verse-only references, first that fits the verse:
    #    a. a reference earlier in the same sentence ("Lev 16:4 ... v. 24", "(Mark 1:5-8) ... v. 9")
    #    b. a reference in a heading line before it (the passage heading inside the text)
    #    c. the passage given by the caller (page pericope heading or running header)
    #    d. an earlier reference to the context book in the text
    #    e. the first heading reference after it
    #    f. context_chapter
    #    Nothing that fits: the chapter stays unknown (no OSIS), never a guess.
    heads = _heading_spans(s)

    def in_heading(r: Ref) -> bool:
        return any(a <= r.start < b for a, b in heads)

    explicit = [r for r in refs if r.kind != "verse_cue" and r.chapter is not None and r.book]
    ctx = [r for r in explicit if r.book == context_book]
    hctx = [r for r in ctx if in_heading(r)]
    last_cue: Ref | None = None
    for r in refs:
        if r.kind != "verse_cue":
            continue
        v_hi = r.end_verse or r.verse
        cands: list[tuple[str | None, int | None]] = []
        # a continuation of a cue list ("vv. 3, 4") takes the chapter of the first item
        if last_cue is not None and last_cue.chapter is not None and r.start - last_cue.end <= 6:
            cands.append((last_cue.book, last_cue.chapter))
        same = [x for x in explicit if not x.implicit and x.end <= r.start
                and r.start - x.end <= (150 if x.book == context_book else 30)
                and not _SENT_END.search(s, x.end, r.start)]
        if same:
            x = same[-1]
            cands.append((x.book, x.end_chapter if (x.end_chapter and x.verse is not None)
                          else x.chapter))
        prev_h = [x for x in hctx if x.start < r.start]
        if prev_h:
            x = prev_h[-1]
            cands.append((x.book, x.end_chapter if (x.end_chapter and x.verse is not None)
                          else x.chapter))
        if passage is not None:
            cands.append((passage.book, passage.chapter_for(r.verse)))
            if passage.end_chapter and passage.end_chapter != passage.chapter:
                cands.append((passage.book, passage.end_chapter))
        prev = [x for x in ctx if x.start < r.start]
        if prev:
            x = prev[-1]
            cands.append((x.book, x.end_chapter if (x.end_chapter and x.verse is not None)
                          else x.chapter))
        nxt_h = [x for x in hctx if x.start > r.start]
        if nxt_h:
            cands.append((nxt_h[0].book, nxt_h[0].chapter))
        if context_chapter is not None:
            cands.append((context_book, context_chapter))
        r.chapter = None
        for bk, ch in cands:
            if ch is not None and valid(bk, ch, v_hi) and valid(bk, ch, r.verse):
                r.book, r.chapter = bk, ch
                break
        last_cue = r
    return refs




# ---------------------------------------------------------------------------------------------
# Typed queries (P8.3a): a user types `mc 4,13` or `mt 5,3-12` in a search box. Aliases are
# case-sensitive for running text (above), so a query gets its lower-case book tokens
# capitalised first, only where they are followed by chapter and verse (or are the whole query
# with a chapter), and never for common words that are also aliases once capitalised (`le` is
# Luke in French tables, `da` Daniel, `es` Exodus ...).

QUERY_STOP = frozenset("""a ab am at bar col come da di e en es est et il in is la le ma mi na ne
    os per se so""".split())
_QUERY_BOOK = re.compile(r"(?<![\w.])((?:[1-4]\s?)?)([a-zà-ÿ]{1,6})(?=\.?\s*\d{1,3}\s*[,:.]\s*\d)")
_QUERY_WHOLE = re.compile(r"^\s*((?:[1-4]\s?)?)([a-zà-ÿ]{1,6})(?=\.?\s*\d{1,3}\s*$)")


def query_refs(text: str, lang: str | None = None) -> list[Ref]:
    """`find_refs` for a typed query: lower-case book abbreviations (`mc 4,13`, `gv 3,16`,
    `1 cor 13,4`) read like their capitalised form. Offsets and `text` refer to the query as
    typed. Only references with a book and a chapter are returned."""
    def cap(m: re.Match) -> str:
        w = m.group(2)
        if w in QUERY_STOP:
            return m.group(0)
        return m.group(1) + w[0].upper() + w[1:]
    fixed, at = _query_text(text) if lang is None else (text, None)
    fixed = _QUERY_BOOK.sub(cap, fixed)
    fixed = _QUERY_WHOLE.sub(cap, fixed)
    if lang is None:
        found = _ubkt_chapter(fixed, _query_pick(find_refs(fixed, lang=QUERY_LANG), find_refs(fixed, lang=None)))
    else:
        found = find_refs(fixed, lang=lang)
    out = []
    for r in found:
        if r.book and r.chapter:
            if at:
                r.start, r.end = at[r.start], at[r.end]
            r.text = text[r.start:r.end]
            out.append(r)
    return out


# A typed query with no language reads the abbreviations of the Vietnamese Bible (Uy ban Kinh Thanh,
# CGKPV) first, the standard of this site in every language (decision 0140, superseding 0139):
# `Ga 15,12` is John, `Gl 5,1` Galatians, `Dt 4,12` Hebrews, `Mk 5,1` Micah, `Gv 3,16` Ecclesiastes.
# A chapter or verse that does not exist in that reading falls back to the other tables
# (`Mk 10,45` is Mark, Micah has 7 chapters; `Gn 50,1` is Genesis).
QUERY_LANG = "vi"
# what a word processor writes for a space or a hyphen
QUERY_CHARS = str.maketrans({c: " " for c in "\u00a0\u2007\u2009\u202f"} | {c: "-" for c in "\u2010\u2011\u2212"})


@lru_cache(maxsize=1)
def _query_names() -> tuple[dict, re.Pattern]:
    """{(ordinal, name in lower case): (what `find_refs` reads as that book, the name as written)}
    for the abbreviations and the full and old names of ubkt-books.tsv, and the pattern that finds
    them before a number. The running-text tables (data/bible_abbrev) know only the names the
    books use, and adding to those would change how every book is read."""
    import csv
    full: dict[str, str] = {}
    for alias, osis, _, _ in sorted((r for r in ALIASES if r[2] == "any" and r[0].isascii()),
                                    key=lambda r: (r[3] == "en", len(r[0]))):
        full[osis] = alias                      # the longest one, English where there is one
    names: dict[tuple[str, str], tuple[str, str]] = {}
    with (DATA / "names" / "ubkt-books.tsv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            osis, n = r["osis"], r["osis"][0] if r["osis"][0].isdigit() else ""
            english = f"{n} {full['{n}' + osis[1:]]}" if n else full[osis]
            for name in [r["abbr"], r["name"], *(r["old_names"] or "").split("|")]:
                word = name.removeprefix(n).strip()
                if word:
                    names.setdefault((n, word.lower()), (r["abbr"] if name == r["abbr"] else english, word))
    alt = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in sorted({w for _, w in names}, key=len, reverse=True))
    return names, re.compile(rf"(?<![\w.-])(?:(?<!\d[,:])([1-3]\s*|(?-i:I{{1,3}})\s+))?({alt})(?=\.?\s*\d)", re.I)


_QUERY_CV = re.compile(r"\.?\s*\d{1,3}\s*[,:.]\s*\d")
_QUERY_CH = re.compile(rf"\.?\s*\d{{1,3}}(?:{DASH}\d{{1,3}})?\s*$")


def _query_text(text: str) -> tuple[str, list[int]]:
    """A typed query as `find_refs` reads it best: composed letters, plain spaces and hyphens, the
    Vietnamese book names replaced by names its tables know. Also the offset in `text` of each
    character (and of the end), to give the references back as typed."""
    chars, at, i = [], [], 0
    while i < len(text):
        j = i + 1
        while j < len(text) and unicodedata.combining(text[j]):
            j += 1
        for c in unicodedata.normalize("NFC", text[i:j]).translate(QUERY_CHARS):
            chars.append(c)
            at.append(i)
        i = j
    s = "".join(chars)
    names, pat = _query_names()
    out, back, pos = [], [], 0
    for m in pat.finditer(s):
        n, word, a = (m.group(1) or "").strip(), re.sub(r"\s+", " ", m.group(2)), m.start()
        new, written = names.get((str(ORD_WORDS.get(n, n)), word.lower()), ("", ""))
        if not new or word in QUERY_STOP:
            continue
        whole = not s[:a].strip() and _QUERY_CH.match(s, m.end())
        if not (_QUERY_CV.match(s, m.end()) or whole or (word == written and len(word) > 3)):
            continue
        out += [s[pos:a], new]
        back += at[pos:a] + [at[a]] * len(new)
        pos = m.end()
    out.append(s[pos:])
    return "".join(out), back + at[pos:] + [len(text)]


@lru_cache(maxsize=1)
def _ubkt() -> tuple[dict[str, str], re.Pattern]:
    """The abbreviations the site prints (data/names/ubkt-books.tsv) and the pattern of a query
    that is one of them with a bare chapter or chapter range."""
    rows = [ln.split("\t") for ln in (DATA / "names" / "ubkt-books.tsv").read_text(encoding="utf-8").splitlines()[1:]]
    books = {r[0].replace(" ", "").lower(): r[1] for r in rows if len(r) > 1 and r[0]}
    alt = "|".join(re.sub(r"^(\d)", r"\1[ \t]?", a) for a in sorted(books, key=len, reverse=True))
    return books, re.compile(rf"\s*({alt})\.?[ \t]*(\d{{1,3}})(?:{DASH}(\d{{1,3}}))?", re.I)


def _ubkt_chapter(s: str, found: list[Ref]) -> list[Ref]:
    """A query that is `Ga 3` (John) or `Tv 23`: `find_refs` trusts only a few two-letter aliases
    before a bare chapter, so these fell to another language's book (`Ga` Galatians) or to nothing."""
    books, pat = _ubkt()
    m = pat.fullmatch(s.rstrip())
    if not m or m.group(1).lower() == m.group(1) and m.group(1) in QUERY_STOP:
        return found
    book = books[re.sub(r"\s", "", m.group(1)).lower()]
    c1, c2 = int(m.group(2)), int(m.group(3)) if m.group(3) else None
    if book in SINGLE_CHAPTER or not valid(book, c1) or (c2 is not None and (c2 <= c1 or not valid(book, c2))):
        return found
    return [Ref(m.start(1), m.end(), s[m.start(1):m.end()], book, c1, end_chapter=c2)]


def _ref_exists(r: Ref) -> bool:
    if not r.book or r.book not in VERSES:
        return r.book is not None
    vs = VERSES[r.book]
    for c, v in ((r.chapter, r.verse), (r.end_chapter or r.chapter, r.end_verse)):
        if c is None:
            continue
        if not 1 <= c <= len(vs) or (v is not None and not 1 <= v <= vs[c - 1]):
            return False
    return True


def _query_pick(first: list[Ref], other: list[Ref]) -> list[Ref]:
    """Merge two readings of one query, span by span: the Vietnamese one, and the other one where
    the Vietnamese one names a verse that does not exist."""
    by_start = {r.start: r for r in other}
    out, used = [], set()
    for r in first:
        o = by_start.get(r.start)
        if o is None:
            out.append(r)
            continue
        used.add(o.start)
        out.append(r if _ref_exists(r) or not _ref_exists(o) else o)
    out += [o for o in other if o.start not in used]
    return sorted(out, key=lambda r: r.start)

# ---------------------------------------------------------------------------------------------
# Evaluation against hand labels

def strip_front_matter(text: str) -> str:
    """Blank out a YAML front matter block, keeping offsets."""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end > 0:
            end = text.find("\n", end + 4)
            end = len(text) if end < 0 else end
            return re.sub(r"[^\n]", " ", text[:end]) + text[end:]
    return text


def locate(text: str, labels: list[dict]) -> list[tuple[int, int, dict]]:
    """Give each gold label a span, searching in order from the previous label."""
    out, pos = [], 0
    for lab in labels:
        t = lab["text"]
        i = text.find(t, pos)
        if i < 0:
            i = text.find(t)
        if i < 0:
            out.append((-1, -1, lab))
            continue
        out.append((i, i + len(t), lab))
        pos = i + len(t)
    return out


def evaluate(gold: dict, pages: list[dict], gt_dir: Path, verbose: bool = False,
             skip_doubt: bool = False, suffix: str = ".gt.md") -> dict:
    """Span-overlap matching of predictions to gold labels, page by page.

    skip_doubt: labels marked "doubt" are left out, and a prediction overlapping one counts
    neither as right nor as a false positive.
    """
    tot = {"gold": 0, "pred": 0, "match": 0, "osis_ok": 0, "unlocated": 0}
    by_kind: dict = {}
    errors = []
    for pg in pages:
        pid = pg["id"]
        text = strip_front_matter((gt_dir / f"{pid}{suffix}").read_text(encoding="utf-8"))
        preds = find_refs(text, lang=pg.get("lang"), context_book=pg.get("context_book"),
                          passage=pg.get("passage"))
        golds = locate(text, gold.get(pid, []))
        tot["unlocated"] += sum(1 for g in golds if g[0] < 0)
        used = set()
        if skip_doubt:
            doubt = [g for g in golds if g[2].get("doubt")]
            golds = [g for g in golds if not g[2].get("doubt")]
            for n, r in enumerate(preds):
                if any(gs >= 0 and r.start < ge and gs < r.end for gs, ge, _ in doubt):
                    if not any(gs >= 0 and r.start < ge and gs < r.end for gs, ge, _ in golds):
                        used.add(n)
        tot["gold"] += len(golds)
        tot["pred"] += len(preds) - len(used)
        for gs, ge, lab in golds:
            hit = None
            for n, r in enumerate(preds):
                if n not in used and gs >= 0 and r.start < ge and gs < r.end:
                    hit = n
                    break
            if hit is None:
                errors.append((pid, "MISS", lab["text"], lab["osis"], ""))
                continue
            used.add(hit)
            r = preds[hit]
            tot["match"] += 1
            k = by_kind.setdefault(r.kind, [0, 0])
            k[0] += 1
            if r.key() == lab["osis"]:
                tot["osis_ok"] += 1
                k[1] += 1
            else:
                errors.append((pid, "WRONG", lab["text"], lab["osis"], r.key()))
        for n, r in enumerate(preds):
            if n not in used:
                errors.append((pid, "FALSE", r.text, "", r.key()))
    res = {
        "pages": len(pages), **tot,
        "precision": round(tot["match"] / tot["pred"], 3) if tot["pred"] else None,
        "recall": round(tot["match"] / tot["gold"], 3) if tot["gold"] else None,
        "osis_precision": round(tot["osis_ok"] / tot["pred"], 3) if tot["pred"] else None,
        "osis_recall": round(tot["osis_ok"] / tot["gold"], 3) if tot["gold"] else None,
        "by_kind": by_kind,
    }
    if verbose:
        for e in errors:
            print("\t".join(e))
    res["errors"] = len(errors)
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--lang", default=None)
    ap.add_argument("--book", default=None, help="context book (OSIS), e.g. Mark")
    ap.add_argument("--chapter", type=int, default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--eval", default="", help="gold labels JSON {page id: [labels]}")
    ap.add_argument("--pages", default="", help="pages JSON [{id, lang, context_book}]")
    ap.add_argument("--gt", default=str(Path(__file__).resolve().parent.parent / "build/groundtruth"))
    ap.add_argument("--skip-doubt", action="store_true", help="leave out labels marked doubt")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    if a.eval:
        gold = json.loads(Path(a.eval).read_text(encoding="utf-8"))
        pages = json.loads(Path(a.pages).read_text(encoding="utf-8"))
        print(json.dumps(evaluate(gold, pages, Path(a.gt), a.verbose, a.skip_doubt), indent=1))
        return
    for fn in a.files:
        text = strip_front_matter(Path(fn).read_text(encoding="utf-8"))
        for r in find_refs(text, a.lang, a.book, a.chapter):
            if a.json:
                print(json.dumps(r.as_dict(), ensure_ascii=False))
            else:
                print(f"{fn}\t{r.start}\t{r.text!r}\t{r.key()}\t{'implicit' if r.implicit else ''}")


if __name__ == "__main__":
    sys.exit(main())
