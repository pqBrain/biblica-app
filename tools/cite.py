# /// script
# requires-python = ">=3.11"
# dependencies = ["citeproc-py>=0.6", "citeproc-py-styles>=0.1", "pybtex>=0.24", "jsonschema>=4"]
# ///
"""SBL citations and Zotero export for the catalog (P6.8).

Reads `build/catalog.sqlite` (P4.16, later enriched by P4.17) and

    render   renders one edition in SBL Handbook of Style (2nd ed.) form: full note, short note
             and bibliography entry, for a printed page
    export   writes `build/cite/`: `catalog.csl.json` and `catalog.bib` (one entry per edition,
             with series and volume), `bibliography.md` (every edition as an SBL entry),
             `missing.csv` (editions lacking publisher, place, year or author) and `summary.md`
    check    loads the export in citeproc-py (CSL-JSON, rendered through a CSL style), checks it
             against the official CSL-JSON schema when it can be fetched, and parses the BibTeX
             with pybtex

Rules (defaults chosen by Claude on 2026-11-23, see report.md "P6.8"):

- Nothing is invented. A field the catalog lacks is **marked**: `[place missing]`,
  `[publisher missing]`, `[author missing]`, and `n.d.` for the year (the SBL form). The marks
  are in the text so a reader sees them, and `missing` lists them for code. The exports simply
  leave the field out and say so in `note` / `annote`. Values are read from the catalog at run
  time, so a P4.17 enrichment shows up on the next run with no change here.
- Order in a note: author, title, editor / translator, edition, volume, series and number,
  (place: publisher, year), page. A volume of a set is cited `vol. 2`; the short note of a
  numbered volume uses `2:61`.
- Series are abbreviated as the SBL Handbook does (WBC, AB, SP, ...); a series without a
  known abbreviation keeps its full name.
- English titles get headline capitalisation; other languages keep the catalog's casing.
- A short title is the main title without subtitle, cut to four words when it has more than five.
- Titles of series volumes that only say `Mark` get the verse range of the volume
  (`Mark 8:27-16:20`) from `covers_range`.
- `year` is the year of the edition the catalog holds (the printing, when that is all it
  knows); `original_year` goes to `original-date` only.
- A page is the **printed** page (decision 0001); a range uses an en dash.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
from oscompat import ro_uri  # noqa: E402
MISSING_PLACE = "[place missing]"
MISSING_PUBLISHER = "[publisher missing]"
MISSING_AUTHOR = "[author missing]"
NO_DATE = "n.d."

# SBL Handbook of Style (2nd ed.) abbreviations of commentary series, keyed by lower-case name
# without a leading article.
SERIES_ABBR = {
    "word biblical commentary": "WBC",
    "anchor bible": "AB",
    "sacra pagina": "SP",
    "new international commentary on the new testament": "NICNT",
    "pillar new testament commentary": "PNTC",
    "new testament library": "NTL",
    "international critical commentary": "ICC",
    "hermeneia": "Herm",
    "new american commentary": "NAC",
    "baker exegetical commentary on the new testament": "BECNT",
    "zondervan exegetical commentary on the new testament": "ZECNT",
    "paideia commentaries on the new testament": "PCNT",
    "ancient christian commentary on scripture": "ACCS",
    "new cambridge bible commentary": "NCamBC",
    "niv application commentary": "NIVAC",
    "brazos theological commentary on the bible": "BTCB",
    "smyth & helwys bible commentary": "SHBC",
    "interpretation. a bible commentary for teaching and preaching": "Int",
    "expositor's bible commentary": "EBC",
    "nicene and post-nicene fathers, series 1": "NPNF¹",
    "baylor handbook on the greek new testament": "BHGNT",
    "new interpreter's bible": "NIB",
}
SMALL_WORDS = {"a", "an", "the", "and", "but", "or", "nor", "for", "so", "yet", "as", "at", "by",
               "in", "of", "on", "to", "up", "via", "with", "from", "into", "over", "per", "vs."}
SUFFIXES = {"jr.", "jr", "sr.", "sr"}


# ----------------------------------------------------------------------------- model

@dataclass
class Person:
    family: str
    given: str = ""
    role: str = "author"

    @property
    def suffix(self) -> str:
        toks = self.given.replace(",", " ").split()
        if toks and toks[-1].lower() in SUFFIXES:
            return toks[-1].rstrip(".") + "."
        return ""

    @property
    def given_fmt(self) -> str:
        # a comma inside a given name is a catalog parsing defect (feedback/issues.csv); keep the
        # export parseable rather than guess the repair
        toks = [t for t in self.given.replace(",", " ").split() if t.lower() not in SUFFIXES]
        out = [t + "." if re.fullmatch(r"[A-ZÀ-Ý]", t) else t for t in toks]
        return " ".join(out)

    def natural(self) -> str:
        """`Paul J. Achtemeier`, `O. W. Allen Jr.`, `Origen`."""
        s = f"{self.given_fmt} {self.family}".strip()
        return f"{s} {self.suffix}" if self.suffix else s

    def inverted(self) -> str:
        """`Achtemeier, Paul J.`, `Allen, O. W., Jr.`, `Origen`."""
        if not self.given_fmt:
            return self.family
        s = f"{self.family}, {self.given_fmt}"
        return f"{s}, {self.suffix}" if self.suffix else s


@dataclass
class Edition:
    edition_id: str
    title: str
    subtitle: str = ""
    year: int | None = None
    original_year: int | None = None
    edition: int | None = None
    volume: str = ""
    covers_range: str = ""
    lang: str = "en"
    publisher: str = ""
    place: str = ""
    series: str = ""
    series_number: str = ""
    host: str = ""
    isbn: str = ""
    kind: str = "book"
    people: list[Person] = field(default_factory=list)

    def of(self, role: str) -> list[Person]:
        return [p for p in self.people if p.role == role]


@dataclass
class Citation:
    full_note: str
    short_note: str
    bibliography: str
    missing: list[str]


# ----------------------------------------------------------------------------- text helpers

def headline(title: str) -> str:
    """SBL headline capitalisation for an English title. Words with an inner capital, a digit or
    a dot (NIV, WBC, vs.) are left alone; the first word, the last word and the word after a
    colon are always capitalised."""
    words = title.split(" ")
    out = []
    after_colon = True
    for i, w in enumerate(words):
        core = w.strip("\"'“‘([")
        edge = i == 0 or i == len(words) - 1 or after_colon
        keep = (not core or core[0].isupper() or any(c.isupper() for c in core[1:])
                or any(c.isdigit() for c in core))
        if keep or (core.lower() in SMALL_WORDS and not edge):
            out.append(w)
        else:
            j = len(w) - len(w.lstrip("\"'“‘(["))
            out.append(w[:j] + w[j:j + 1].upper() + w[j + 1:])
        after_colon = w.endswith(":")
    return " ".join(out)


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def en_dash(s: str) -> str:
    return re.sub(r"(?<=\w)\s*-\s*(?=\w)", "–", s.strip())


def range_text(rng: str, lang: str) -> str:
    """`8,27-16,20` -> `8:27–16:20` in English, `8,27–16,20` elsewhere."""
    s = en_dash(rng)
    if lang == "en":
        s = re.sub(r"(?<=\d),(?=\d)", ":", s)
    return s


def join_names(names: list[str], *, et_al_over: int | None = None) -> str:
    if et_al_over is not None and len(names) > et_al_over:
        return f"{names[0]} et al."
    if len(names) <= 1:
        return "".join(names)
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def bib_names(ps: list[Person]) -> str:
    """`Donahue, John R., and Daniel J. Harrington`: first name inverted, the rest natural."""
    if len(ps) == 1:
        return ps[0].inverted()
    rest = [p.natural() for p in ps[1:]]
    if len(ps) == 2:
        return f"{ps[0].inverted()}, and {rest[0]}"
    return f"{ps[0].inverted()}, " + ", ".join(rest[:-1]) + f", and {rest[-1]}"


def series_abbr(name: str) -> str:
    key = re.sub(r"^(the|a)\s+", "", name.strip().lower())
    return SERIES_ABBR.get(key, name.strip())


def series_number(num: str) -> str:
    return re.sub(r"(?<=\d)([a-z])$", lambda m: m.group(1).upper(), num.strip())


def volume_text(vol: str) -> tuple[str, bool]:
    """('vol. 2' | 'vols. 1–2', numeric?)."""
    v = en_dash(vol)
    if re.fullmatch(r"\d+", v) or re.fullmatch(r"[ivxlc]+", v, re.I):
        return f"vol. {v}", True
    if re.fullmatch(r"\d+–\d+", v):
        return f"vols. {v}", False
    return f"vol. {v}", False


def split_host(host: str, authors: list[Person]) -> tuple[str, str]:
    """Best effort split of the catalog's `host` ("Walvoord - Zuck, The Bible Knowledge
    Commentary", "Allen, C. J., The Broadman Bible Commentary. Vol. 8. General ...") into
    (editor names, container title). The title starts at the first comma segment after the
    first that is not a bare list of initials."""
    segs = [s.strip() for s in host.split(",")]
    if len(segs) == 1:
        return "", host.strip()
    for i in range(1, len(segs)):
        if not re.fullmatch(r"(?:[A-ZÀ-Ý]\.?\s*)+(?:Jr\.?)?", segs[i]):
            names = ", ".join(segs[:i])
            title = ", ".join(segs[i:])
            title = re.split(r"\.\s+Vol\.", title)[0].strip()
            return names, title
    return "", host.strip()


def host_editors(names: str) -> str:
    """`Allen, C. J.` -> `C. J. Allen`; `Beale G. K. - Carson D. A.` -> `G. K. Beale and
    D. A. Carson`."""
    out = []
    for part in re.split(r"\s+-\s+", names):
        part = part.strip()
        m = re.fullmatch(r"(.+?),\s*((?:[A-ZÀ-Ý]\.\s*)+)", part) or \
            re.fullmatch(r"(.+?)\s+((?:[A-ZÀ-Ý]\.\s*)+)", part)
        out.append(f"{m.group(2).strip()} {m.group(1)}" if m else part)
    return join_names(out)


# ----------------------------------------------------------------------------- SBL rendering

def title_parts(ed: Edition) -> tuple[str, str]:
    """(full title, short title), as plain text."""
    t = ed.title.strip()
    if ed.lang == "en":
        t = headline(t)
    if ed.series and ed.covers_range and ed.lang == "en" and not re.search(r"\d", t):
        t = f"{t} {range_text(ed.covers_range, ed.lang)}"
    sub = ed.subtitle.strip()
    if sub:
        sub = headline(sub) if ed.lang == "en" else sub
        t = f"{t}: {sub}" if not t.endswith(("?", "!", ":")) else f"{t} {sub}"
    # short title: no subtitle; a main title of more than five words is cut to four
    main = t.split(": ")[0]
    ws = main.split()
    if len(ws) > 5:
        ws = ws[:4]
        while ws and ws[-1].lower() in SMALL_WORDS:
            ws.pop()
    return t, " ".join(ws)


def pub_info(ed: Edition, missing: list[str]) -> str:
    place, pub = ed.place.strip(), ed.publisher.strip()
    if not place:
        missing.append("place")
    if not pub:
        missing.append("publisher")
    year = str(ed.year) if ed.year else NO_DATE
    if not ed.year:
        missing.append("year")
    return f"{place or MISSING_PLACE}: {pub or MISSING_PUBLISHER}, {year}"


def norm_page(page: str | int | None) -> str:
    return en_dash(str(page)) if page not in (None, "") else ""


def cite(ed: Edition, page: str | int | None = None, markup: str = "md") -> Citation:
    """SBL (2nd ed.) full note, short note and bibliography entry for `ed` at printed `page`."""
    missing: list[str] = []
    authors, editors, translators = ed.of("author"), ed.of("editor"), ed.of("translator")
    pg = norm_page(page)
    full_title, short_title = title_parts(ed)
    contribution = ed.kind == "contribution" and ed.host

    # --- who
    if authors:
        who_note = join_names([p.natural() for p in authors], et_al_over=3)
        who_short = join_names([p.family for p in authors], et_al_over=3)
        who_bib = bib_names(authors)
        lead_ed = False
    elif editors:
        who_note = join_names([p.natural() for p in editors], et_al_over=3)
        who_short = join_names([p.family for p in editors], et_al_over=3)
        who_bib = bib_names(editors)
        lead_ed = True
    else:
        who_note = who_short = who_bib = ""
        lead_ed = False
        if ed.kind != "compilation":
            missing.append("author")
            who_note = who_short = who_bib = MISSING_AUTHOR
    ed_tag = (", ed." if len(editors) == 1 else ", eds.") if lead_ed else ""

    # --- middle parts
    note_mid: list[str] = []
    bib_mid: list[str] = []
    if editors and not lead_ed:
        n = join_names([p.natural() for p in editors])
        note_mid.append(f"ed. {n}")
        bib_mid.append(f"Edited by {n}")
    if translators:
        n = join_names([p.natural() for p in translators])
        note_mid.append(f"trans. {n}")
        bib_mid.append(f"Translated by {n}")
    if ed.edition:
        note_mid.append(f"{ordinal(ed.edition)} ed.")
        bib_mid.append(f"{ordinal(ed.edition)} ed.")
    vol_note = vol_numeric = None
    if ed.volume and not contribution:
        vt, vol_numeric = volume_text(ed.volume)
        note_mid.append(vt)
        bib_mid.append(vt[0].upper() + vt[1:])
        vol_note = en_dash(ed.volume)
    if ed.series and not contribution:
        ser = f"{series_abbr(ed.series)} {series_number(ed.series_number)}".strip()
        note_mid.append(ser)
        bib_mid.append(ser)

    pub = pub_info(ed, missing)

    # --- full note
    if contribution:
        names, host_title = split_host(ed.host, authors)
        container = f"in <i>{host_title}</i>"
        if names:
            container += f", ed. {host_editors(names)}"
        lead = f"{who_note}, " if who_note else ""
        full = lead + f"“{full_title},” {container}"
        full += "".join(", " + m for m in note_mid) + f" ({pub})" + (f", {pg}" if pg else "") + "."
        short = (f"{who_short}, " if who_short else "") + (
            f"“{short_title},” {pg}." if pg else f"“{short_title}.”")
        bib = (f"{who_bib}. " if who_bib else "") + f"“{full_title}.” In <i>{host_title}</i>."
        if names:
            bib += f" Edited by {host_editors(names)}."
        bib += "".join(f" {m}." for m in bib_mid) + f" {pub}."
        return _finish(full, short, bib, missing, markup)

    head = f"{who_note}{ed_tag}, <i>{full_title}</i>" if who_note else f"<i>{full_title}</i>"
    parts = [head] + note_mid
    full = ", ".join(parts) + f" ({pub})" + (f", {pg}" if pg else "") + "."

    pgs = f"{vol_note}:{pg}" if vol_numeric and pg else pg
    short = (f"{who_short}, " if who_short else "") + f"<i>{short_title}</i>" + \
        (f", {pgs}" if pgs else "") + "."

    bib_head = f"{who_bib}{ed_tag}. " if who_bib else ""
    bib = f"{bib_head}<i>{full_title}</i>."
    if bib_mid:
        bib += " " + ". ".join(bib_mid) + "."
    bib += f" {pub}."
    return _finish(full, short, bib, missing, markup)


def _finish(full: str, short: str, bib: str, missing: list[str], markup: str) -> Citation:
    def fmt(s: str) -> str:
        s = re.sub(r"(?<=[A-Za-z])\.\.(?!\.)", ".", s).replace(".”.", ".”")
        s = re.sub(r"([?!])(</i>)?\.", r"\1\2", s)
        if markup == "html":
            return s
        if markup == "plain":
            return re.sub(r"</?i>", "", s)
        return re.sub(r"</?i>", "*", s)
    return Citation(fmt(full), fmt(short), fmt(bib), missing)


# ----------------------------------------------------------------------------- catalog access

def find_db(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit)
    local = ROOT / "build" / "catalog.sqlite"
    if local.exists():
        return local
    import subprocess
    try:
        common = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--git-common-dir"],
                                capture_output=True, text=True, check=True).stdout.strip()
        cand = (ROOT / common).resolve().parent / "build" / "catalog.sqlite"
        if cand.exists():
            return cand
    except Exception:
        pass
    return local


def load_editions(db: Path) -> list[Edition]:
    """Every edition with its people, as the catalog holds them now."""
    con = sqlite3.connect(ro_uri(db), uri=True)
    con.row_factory = sqlite3.Row
    people: dict[str, list[Person]] = {}
    for r in con.execute(
            "SELECT ep.edition_id, p.family, p.given, p.display, ep.role FROM edition_people ep "
            "JOIN people p USING (person_id) ORDER BY ep.edition_id, ep.ord"):
        fam = r["family"] or r["display"] or ""
        people.setdefault(r["edition_id"], []).append(
            Person(fam, r["given"] or "", r["role"] or "author"))
    out = []
    q = ("SELECT e.*, w.kind AS kind, s.name AS series_name FROM editions e "
         "JOIN works w USING (work_id) LEFT JOIN series s USING (series_id) ORDER BY e.edition_id")
    for r in con.execute(q):
        def s(k: str) -> str:
            v = r[k]
            return "" if v is None else str(v).strip()
        out.append(Edition(
            edition_id=r["edition_id"], title=s("title"), subtitle=s("subtitle"),
            year=r["year"] or None, original_year=r["original_year"] or None,
            edition=r["edition"] or None, volume=s("volume"), covers_range=s("covers_range"),
            lang=s("lang") or "en", publisher=s("publisher"), place=s("place"),
            series=s("series_name"), series_number=s("series_number"), host=s("host"),
            isbn=s("isbn"), kind=s("kind") or "book", people=people.get(r["edition_id"], [])))
    con.close()
    return out


# ----------------------------------------------------------------------------- CSL-JSON

def csl_name(p: Person) -> dict:
    if not p.given_fmt:
        return {"literal": p.family}
    fam = p.family
    d: dict = {"given": p.given_fmt}
    m = re.match(r"^((?:van|von|de|der|den|di|da|del|della|du|le|la|ten|ter)(?:\s+(?:de|der|den|la))?)\s+(.+)$", fam)
    if m:
        d["non-dropping-particle"] = m.group(1)
        d["family"] = m.group(2)
    else:
        d["family"] = fam
    if p.suffix:
        d["suffix"] = p.suffix
    return d


def csl_entry(ed: Edition) -> dict:
    full_title, short_title = title_parts(ed)
    contribution = ed.kind == "contribution" and ed.host
    e: dict = {"id": ed.edition_id, "type": "chapter" if contribution else "book",
               "title": full_title, "title-short": short_title, "language": ed.lang}
    for role, key in (("author", "author"), ("editor", "editor"), ("translator", "translator")):
        ps = ed.of(role)
        if ps:
            e[key] = [csl_name(p) for p in ps]
    if contribution:
        names, host_title = split_host(ed.host, [])
        e["container-title"] = host_title
    if ed.year:
        e["issued"] = {"date-parts": [[ed.year]]}
    if ed.original_year:
        e["original-date"] = {"date-parts": [[ed.original_year]]}
    if ed.publisher:
        e["publisher"] = ed.publisher
    if ed.place:
        e["publisher-place"] = ed.place
    if ed.edition:
        e["edition"] = str(ed.edition)
    if ed.volume:
        e["volume"] = ed.volume
    if ed.series:
        e["collection-title"] = ed.series
        if ed.series_number:
            e["collection-number"] = series_number(ed.series_number)
    if ed.isbn:
        e["ISBN"] = ed.isbn
    miss = []
    if not ed.publisher:
        miss.append("publisher")
    if not ed.place:
        miss.append("place")
    if not ed.year:
        miss.append("year")
    if not ed.of("author") and not ed.of("editor") and ed.kind != "compilation":
        miss.append("author")
    if miss:
        e["note"] = "Missing in catalog: " + ", ".join(miss)
    return e


# ----------------------------------------------------------------------------- BibTeX

BIB_ESC = {"&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_"}


def bib_escape(s: str) -> str:
    return "".join(BIB_ESC.get(c, c) for c in s).replace("{", r"\{").replace("}", r"\}")


def bib_name(p: Person) -> str:
    if not p.given_fmt:
        return "{" + bib_escape(p.family) + "}"
    s = f"{bib_escape(p.family)}, {bib_escape(p.given_fmt)}"
    if p.suffix:
        s = f"{bib_escape(p.family)}, {p.suffix}, {bib_escape(p.given_fmt)}"
    return s


def ascii_fold(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def cite_keys(eds: list[Edition]) -> dict[str, str]:
    keys: dict[str, str] = {}
    used: set[str] = set()
    for ed in eds:
        lead = (ed.of("author") or ed.of("editor") or [None])[0]
        fam = re.sub(r"[^a-z]", "", ascii_fold(lead.family if lead else "anon").lower()) or "anon"
        word = next((re.sub(r"[^a-z0-9]", "", ascii_fold(w).lower()) for w in ed.title.split()
                     if w.lower() not in SMALL_WORDS), "")
        base = f"{fam}{ed.year or 'nd'}{word}"
        k, i = base, 0
        while k in used:
            i += 1
            k = f"{base}{chr(96 + i) if i < 27 else i}"
        used.add(k)
        keys[ed.edition_id] = k
    return keys


def bib_entry(ed: Edition, key: str) -> str:
    full_title, _ = title_parts(ed)
    contribution = ed.kind == "contribution" and ed.host
    f: list[tuple[str, str]] = []
    for role, name in (("author", "author"), ("editor", "editor"), ("translator", "translator")):
        ps = ed.of(role)
        if ps:
            f.append((name, "{" + " and ".join(bib_name(p) for p in ps) + "}"))
    f.append(("title", "{" + bib_escape(full_title) + "}"))
    if contribution:
        f.append(("booktitle", "{" + bib_escape(split_host(ed.host, [])[1]) + "}"))
    if ed.publisher:
        f.append(("publisher", "{" + bib_escape(ed.publisher) + "}"))
    if ed.place:
        f.append(("location", "{" + bib_escape(ed.place) + "}"))
    if ed.year:
        f.append(("year", str(ed.year)))
    if ed.original_year:
        f.append(("origdate", str(ed.original_year)))
    if ed.edition:
        f.append(("edition", str(ed.edition)))
    if ed.volume:
        f.append(("volume", "{" + bib_escape(ed.volume) + "}"))
    if ed.series:
        f.append(("series", "{" + bib_escape(ed.series) + "}"))
        if ed.series_number:
            f.append(("number", "{" + bib_escape(series_number(ed.series_number)) + "}"))
    if ed.isbn:
        f.append(("isbn", "{" + bib_escape(ed.isbn) + "}"))
    f.append(("langid", "{" + {"en": "english", "it": "italian", "fr": "french", "es": "spanish",
                               "de": "german", "la": "latin", "vi": "vietnamese"}.get(
                                   ed.lang, ed.lang) + "}"))
    miss = [m for m, v in (("publisher", ed.publisher), ("place", ed.place), ("year", ed.year))
            if not v]
    if miss:
        f.append(("annote", "{Missing in catalog: " + ", ".join(miss) + "}"))
    typ = "incollection" if contribution else "book"
    body = ",\n".join(f"  {k} = {v}" for k, v in f)
    return f"@{typ}{{{key},\n{body}\n}}\n"


# ----------------------------------------------------------------------------- export / check

def export(db: Path, out: Path, sample_page: str | None = None) -> dict:
    eds = load_editions(db)
    out.mkdir(parents=True, exist_ok=True)
    keys = cite_keys(eds)
    csl = [csl_entry(e) for e in eds]
    (out / "catalog.csl.json").write_text(json.dumps(csl, ensure_ascii=False, indent=1) + "\n",
                                          encoding="utf-8")
    (out / "catalog.bib").write_text("\n".join(bib_entry(e, keys[e.edition_id]) for e in eds),
                                     encoding="utf-8")
    rows, bib_lines = [], []
    counts = {"publisher": 0, "place": 0, "year": 0, "author": 0}
    for e in eds:
        c = cite(e, sample_page)
        for m in c.missing:
            counts[m] += 1
        rows.append([e.edition_id, ";".join(c.missing), c.bibliography])
        bib_lines.append((sort_key(e), c.bibliography))
    bib_lines.sort()
    (out / "bibliography.md").write_text(
        "# Catalog bibliography (SBL, generated by tools/cite.py)\n\n"
        + "\n\n".join(b for _, b in bib_lines) + "\n", encoding="utf-8")
    with open(out / "missing.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["edition_id", "missing", "bibliography"])
        w.writerows([r for r in rows if r[1]])
    stats = {"editions": len(eds), **{f"missing_{k}": v for k, v in counts.items()}}
    (out / "summary.md").write_text(
        "# Citation export\n\n" + "\n".join(f"- {k}: {v}" for k, v in stats.items()) + "\n",
        encoding="utf-8")
    return stats


def sort_key(e: Edition) -> str:
    lead = (e.of("author") or e.of("editor") or [None])[0]
    return ascii_fold(f"{lead.inverted() if lead else e.title} {e.title} {e.year or 0}").lower()


def check(out: Path) -> list[str]:
    """Load the export in the validators. Returns a list of problems (empty = clean)."""
    problems: list[str] = []
    data = json.loads((out / "catalog.csl.json").read_text(encoding="utf-8"))

    # 1. CSL-JSON schema (official; fetched, skipped when offline)
    try:
        import jsonschema
        import urllib.request
        url = ("https://raw.githubusercontent.com/citation-style-language/schema/"
               "master/schemas/input/csl-data.json")
        cache = out / "csl-data.schema.json"
        if not cache.exists():
            with urllib.request.urlopen(url, timeout=20) as r:  # bibliographic schema only
                cache.write_bytes(r.read())
        schema = json.loads(cache.read_text(encoding="utf-8"))
        v = jsonschema.Draft7Validator(schema)
        for err in v.iter_errors(data):  # the schema describes the whole array
            where = data[err.path[0]].get("id") if err.path else "-"
            problems.append(f"schema {where}: {err.message[:160]}")
            if len(problems) > 10:
                break
    except Exception as exc:  # offline or schema fetch failed
        print(f"schema check skipped: {exc}", file=sys.stderr)

    # 2. citeproc-py: load and render every entry through a CSL style. Not the SBL style: it asks
    #    for the short form of the series title, which CSL-JSON cannot carry, and citeproc-py
    #    crashes on the missing form (Zotero's citeproc-js falls back to the full title).
    try:
        from citeproc import (Citation as CPCitation, CitationItem, CitationStylesBibliography,
                              CitationStylesStyle, formatter)
        from citeproc.source.json import CiteProcJSON
        from citeproc_styles import get_style_filepath
        style_path = get_style_filepath("harvard-cite-them-right")
        source = CiteProcJSON(data)
        style = CitationStylesStyle(str(style_path), validate=False)
        bib = CitationStylesBibliography(style, source, formatter.plain)
        for item in data:
            bib.register(CPCitation([CitationItem(item["id"])]))
        rendered = [str(x) for x in bib.bibliography()]
        if len(rendered) != len(data):
            problems.append(f"citeproc rendered {len(rendered)} of {len(data)}")
    except Exception as exc:
        problems.append(f"citeproc-py: {type(exc).__name__}: {exc}")

    # 3. BibTeX
    try:
        from pybtex.database import parse_file
        db = parse_file(str(out / "catalog.bib"), bib_format="bibtex")
        if len(db.entries) != len(data):
            problems.append(f"pybtex parsed {len(db.entries)} of {len(data)}")
    except Exception as exc:
        problems.append(f"pybtex: {type(exc).__name__}: {exc}")
    return problems


# ----------------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", help="catalog.sqlite (default build/catalog.sqlite)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render", help="SBL citation of one edition")
    r.add_argument("edition_id")
    r.add_argument("--page", help="printed page or range")
    r.add_argument("--markup", choices=["md", "html", "plain"], default="md")
    e = sub.add_parser("export", help="write build/cite/")
    e.add_argument("--out", default=str(ROOT / "build" / "cite"))
    c = sub.add_parser("check", help="validate the export")
    c.add_argument("--out", default=str(ROOT / "build" / "cite"))
    a = ap.parse_args(argv)
    db = find_db(a.db)
    if a.cmd == "render":
        ed = next((x for x in load_editions(db) if x.edition_id == a.edition_id), None)
        if not ed:
            print(f"no edition {a.edition_id}", file=sys.stderr)
            return 1
        cit = cite(ed, a.page, a.markup)
        print(f"Full note:  {cit.full_note}\nShort note: {cit.short_note}\n"
              f"Bibliography: {cit.bibliography}")
        if cit.missing:
            print(f"Missing: {', '.join(cit.missing)}")
    elif a.cmd == "export":
        print(json.dumps(export(db, Path(a.out)), indent=1))
    else:
        probs = check(Path(a.out))
        print("clean" if not probs else "\n".join(probs))
        return 1 if probs else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
