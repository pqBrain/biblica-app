"""One chapter of the Bible in several texts side by side, verse against verse (P8.36).

The texts of build/open/verses.sqlite (tools/corpus/import_open.py) keep their own verse numbers,
and these differ: Psalm 51 of the Hebrew is Psalm 50 of the Septuagint and the Vulgate, and its
verse 3 is verse 1 in the KJV. `canon` turns a verse of a text into the numbering of the Hebrew
and Greek originals with data/versification_maps.json (CC BY-SA 4.0, nida-institute/versification),
plus the few cases below where the eBible.org files number differently from those maps.
`chapter` then puts verses with the same original number on one row.

Not mapped (no open map was found): the Vulgate's and the Greek's own verse order in Sirach, the
Greek additions to Esther, and the Greek order of Proverbs 24-31. Those rows follow each text's
own numbers, and `chapter` says so in `note`.

The first text of the request that has the book is the anchor: its chapter division and order are
the page's. Standard library only: the web server imports it.
"""
from __future__ import annotations

import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path

MAPS = Path(__file__).resolve().parents[1] / "data" / "versification_maps.json"
NAMES = MAPS.parent / "names" / "ubkt-books.tsv"
SCHEME = {"kjv": "eng", "lxx": "lxx", "vulgate": "vul"}     # texts.versification -> map; others: original

OT = ("Gen Exod Lev Num Deut Josh Judg Ruth 1Sam 2Sam 1Kgs 2Kgs 1Chr 2Chr Ezra Neh Tob Jdt Esth 1Macc 2Macc "
      "Job Ps Prov Eccl Song Wis Sir Isa Jer Lam Bar Ezek Dan Hos Joel Amos Obad Jonah Mic Nah Hab Zeph Hag "
      "Zech Mal").split()
NT = ("Matt Mark Luke John Acts Rom 1Cor 2Cor Gal Eph Phil Col 1Thess 2Thess 1Tim 2Tim Titus Phlm Heb Jas "
      "1Pet 2Pet 1John 2John 3John Jude Rev").split()
DEUTERO = ("Tob", "Jdt", "1Macc", "2Macc", "Wis", "Sir", "Bar")
EXTRA = "1Esd 2Esd 3Macc 4Macc PrMan AddEsth EpJer PrAzar Sus Bel".split()    # outside the Catholic canon's own list
ORDER = OT + NT + EXTRA
USFM = dict(zip(("GEN EXO LEV NUM DEU JOS JDG RUT 1SA 2SA 1KI 2KI 1CH 2CH EZR NEH TOB JDT ESG 1MA 2MA JOB PSA "
                 "PRO ECC SNG WIS SIR ISA JER LAM BAR EZK DAN HOS JOL AMO OBA JON MIC NAM HAB ZEP HAG ZEC MAL "
                 "MAT MRK LUK JHN ACT ROM 1CO 2CO GAL EPH PHP COL 1TH 2TH 1TI 2TI TIT PHM HEB JAS 1PE 2PE 1JN "
                 "2JN 3JN JUD REV").split(), OT + NT))
USFM.update(DAG="Dan", EST="Esth", SUS="Sus", BEL="Bel", S3Y="PrAzar")
UNMAPPED = ("Sir", "Esth")
RANGE = re.compile(r"(\w+) (\d+):(\d+)(?:-(\d+))?$")
Key = tuple[str, int, int]


@lru_cache(maxsize=1)
def maps() -> dict[str, dict[Key, Key]]:
    """Per scheme, {(book, chapter, verse): original (book, chapter, verse)}; the first entry for
    a verse wins, and the Daniel entries win over those of Greek Daniel (DAG)."""
    raw = json.loads(MAPS.read_text(encoding="utf-8"))
    out = {}
    for scheme in ("eng", "lxx", "vul"):
        d: dict[Key, Key] = {}
        for src, dst in sorted(raw[scheme].items(), key=lambda kv: kv[0].startswith("DAG")):
            a, b = RANGE.match(src), RANGE.match(dst)
            if not a or not b or a[1] not in USFM or b[1] not in USFM or a[1] in ("ESG", "EST"):
                continue
            if scheme == "vul" and a[1] == "DAG":       # the Vulgate's Daniel is under DAN
                continue
            if b[3] == "0" and not b[4]:    # "Ps 113:9 is the title of 115": the next entry says 115:1
                continue
            n = int(a[4] or a[3]) - int(a[3])
            last = int(b[4] or b[3])
            for i in range(n + 1):
                v = int(a[3]) + i
                if v:                       # verse 0 (a title without a number) is in no text here
                    d.setdefault((USFM[a[1]], int(a[2]), v),
                                 (USFM[b[1]], int(b[2]), min(int(b[3]) + i, last)))
        out[scheme] = d
    for d in (out["lxx"], out["vul"]):      # the eBible files restart at 1 in these two psalms
        d.update({("Ps", 115, v): ("Ps", 116, v + 9) for v in range(1, 11)})
        d.update({("Ps", 147, v): ("Ps", 147, v + 11) for v in range(1, 10)})
    out["eng"].update({("Rom", 14, v): ("Rom", 16, v + 1) for v in (24, 25, 26)})   # the Byzantine place of the doxology
    out["eng"].update({("2Cor", 13, 13): ("2Cor", 13, 12), ("2Cor", 13, 14): ("2Cor", 13, 13),
                       ("Acts", 19, 41): ("Acts", 19, 40)})
    return out


@lru_cache(maxsize=1)
def names() -> dict[str, str]:
    """OSIS book -> its name in the UBKT 2025 standard (decisions 0070 and 0140)."""
    rows = [ln.split("\t") for ln in NAMES.read_text(encoding="utf-8").splitlines()[1:] if ln.strip()]
    return {r[1]: r[2] for r in rows}


def canon(versification: str | None, b: str, c: int, v: int, greek_daniel: bool = False) -> Key:
    """The original numbering of a verse. `greek_daniel`: the text has the Greek additions inside
    Daniel 3 (3,24-90), so the Aramaic goes on at 3,91."""
    if b == "Dan" and c == 3 and greek_daniel and v >= 24:
        return ("PrAzar", 1, v - 23) if v <= 90 else ("Dan", 3, v - 67)
    if b == "Dan" and c in (13, 14):
        return ("Sus" if c == 13 else "Bel", 1, v)
    if b == "EpJer":
        return ("Bar", 6, v)
    return maps().get(SCHEME.get(versification or "", ""), {}).get((b, c, v), (b, c, v))


@lru_cache(maxsize=16)
def _load(db: str, mtime: int, text_id: str) -> tuple[list[tuple], dict[Key, list[int]], dict[str, list[int]]]:
    """(rows in reading order: (book, chapter, verse, part, key)), {key: row numbers}, {book: chapters}."""
    con = sqlite3.connect(Path(db).as_uri() + "?mode=ro", uri=True)
    try:
        vs = (con.execute("select versification from texts where text_id = ?", (text_id,)).fetchone() or [None])[0]
        raw = con.execute("select book, chapter, verse, coalesce(part, '') from verses where text_id = ? "
                          "order by ord", (text_id,)).fetchall()
    finally:
        con.close()
    greek = ("Dan", 3, 91, "") in raw
    rows, by, chapters = [], {}, {}
    for i, (b, c, v, part) in enumerate(raw):
        k = canon(vs, b, c, v, greek)
        rows.append((b, c, v, part, k))
        by.setdefault(k, []).append(i)
        if c not in chapters.setdefault(b, []):
            chapters[b].append(c)
    return rows, by, chapters


def _text(con: sqlite3.Connection, tid: str, r: tuple) -> str:
    osis = f"{r[0]}.{r[1]}.{r[2]}" + (f"!{r[3]}" if r[3] else "")
    return (con.execute("select text from verses where text_id = ? and osis = ?", (tid, osis)).fetchone() or [""])[0]


def passage(db: Path, text_id: str, book: str, a: tuple, z: tuple) -> list[tuple[str, str, str | None]] | None:
    """The verses of a text that say what `book` (chapter, verse) a..z says in the numbering of
    the originals: (that osis, text, the text's own "chapter,verse" when it differs). None: the
    text is numbered as the originals, so its own numbers serve."""
    con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    try:
        if (con.execute("select versification from texts where text_id = ?", (text_id,)).fetchone()
                or [None])[0] not in SCHEME:
            return None
        hits = []
        rows, by, _ = _load(str(db), db.stat().st_mtime_ns, text_id)
        for r in rows:
            moved = r[4][0] != r[0]                      # to another book (Daniel's additions): as printed,
            key = r[:3] if moved else r[4]
            if moved and r[:3] in by:                    # unless another verse already stands at that number
                continue
            if key[0] == book and a <= key[1:] <= z:
                hits.append((key[1:], r[3], r))
        hits.sort(key=lambda h: h[:2])                  # stable: the text's order within a verse
        return [(f"{book}.{k[0]}.{k[1]}" + (f"!{part}" if part else ""), _text(con, text_id, r),
                 f"{r[1]},{r[2]}{part}" if (r[1], r[2]) != k else None) for k, part, r in hits]
    finally:
        con.close()


def default_versions(book: str) -> list[str]:
    """Original and translation: Hebrew, Greek for the deuterocanonical books and the NT; then the
    Vietnamese KPA, the owner's reading language, where it is installed (decision 0150)."""
    if book in NT:
        return ["sblgnt", "kpa", "web_c", "kjv"]
    return (["lxx_brenton"] if book in DEUTERO or book in EXTRA else ["wlc"]) + ["kpa", "web_c", "kjv"]


def chapter(db: Path, book: str, ch: int, versions: list[str] | None = None, numbering: str | None = None) -> dict:
    """The rows of a chapter in `versions` (at most 4; default: original, then the first
    translation here). `numbering`: the text whose chapter number `ch` is (when the reader
    changes the first column), so Psalm 50 of the Vulgate stays the same psalm in the Hebrew."""
    mtime = db.stat().st_mtime_ns
    con = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    try:
        meta = {r[0]: dict(zip(("version", "name", "title", "lang", "licence", "attribution"), r)) for r in con.execute(
            "select text_id, short, title, lang, licence, attribution from texts")}
        want = list(dict.fromkeys(v for v in versions or [] if v in meta))[:4]
        if versions and not want:
            return {"error": f"unknown versions {versions}; available: {sorted(meta)}"}
        want = want or [v for v in default_versions(book) if v in meta][:2]
        data = {t: _load(str(db), mtime, t) for t in want}
        having = {t: sorted(x[0] for x in con.execute("select distinct book from verses where text_id = ?", (t,)))
                  for t in meta}
        num = numbering if numbering in meta else None
        if num and num not in data:
            data[num] = _load(str(db), mtime, num)

        def keys_of(t: str) -> list[Key]:
            return [r[4] for r in data[t][0] if r[0] == book and r[1] == ch]

        start = keys_of(num) if num else []
        anchor, at = None, None
        for t in want:
            rows, by, chapters = data[t]
            hit = next((by[k][0] for k in start if k in by), None) if start else None
            if hit is not None:
                anchor, at = t, (rows[hit][0], rows[hit][1])
            elif ch in chapters.get(book, []):
                anchor, at = t, (book, ch)
            if anchor:
                break
        info = {"versions": [meta[t] for t in want], "available": [
            {**meta[t], "books": having[t]} for t in meta], "missing": [t for t in want if book not in having[t]]}
        if not anchor:
            return {"status": "not_found", "book": book, "chapter": ch, **info}
        arows, aby, achap = data[anchor]
        mine = [r for r in arows if (r[0], r[1]) == at]
        out: list[dict] = []
        place: dict[Key, int] = {}
        for r in mine:
            out.append({"key": r[4], "cells": {anchor: [r]}})
            place.setdefault(r[4], len(out) - 1)
        extra: dict[int, list[dict]] = {}
        for t in want:
            if t == anchor:
                continue
            rows, by, _ = data[t]
            idx = sorted(i for k in place for i in by.get(k, []))
            for i in idx:
                out[place[rows[i][4]]]["cells"].setdefault(t, []).append(rows[i])
            # verses this text has and the anchor has nowhere (Mt 17,21 beside the SBLGNT) go
            # after the verse they follow, up to the end of the same chapter
            taken = set(idx)
            for i in idx:
                j = i + 1
                while (j < len(rows) and j not in taken and rows[j][4] not in aby
                       and rows[j][:2] == rows[i][:2]):
                    taken.add(j)
                    here = extra.setdefault(place[rows[i][4]], [])
                    same = next((e for e in here if e["key"] == rows[j][4]), None)
                    if same:
                        same["cells"].setdefault(t, []).append(rows[j])
                    else:
                        here.append({"key": rows[j][4], "cells": {t: [rows[j]]}})
                    j += 1
        rows_out = []
        for i, row in enumerate(out):
            rows_out.append(row)
            rows_out += sorted(extra.get(i, []), key=lambda e: e["key"])
        done = [{"cells": {t: [{"osis": f"{r[0]}.{r[1]}.{r[2]}", "book": r[0], "chapter": r[1], "verse": f"{r[2]}{r[3]}",
                                "text": _text(con, t, r)} for r in rs] for t, rs in row["cells"].items()}}
                for row in rows_out]
        seq = [(b, c) for b in ORDER for c in achap.get(b, [])]
        p = seq.index(at)
        note = at[0] in UNMAPPED or (at[0] == "Prov" and at[1] >= 24 and "lxx_brenton" in want)
        return {"book": at[0], "chapter": at[1], "anchor": anchor, "rows": done, **info,
                "books": [{"book": b, "name": names().get(b, b), "chapters": achap[b], "part": "nt" if b in NT else "extra" if b in EXTRA else "ot"}
                          for b in ORDER if b in achap],
                "prev": seq[p - 1] if p else None, "next": seq[p + 1] if p + 1 < len(seq) else None,
                "note": "unmapped" if note and len(want) > 1 else None}
    finally:
        con.close()
