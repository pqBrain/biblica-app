# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Greek and Hebrew lemma layer for search (P7.3, decision 0048).

Searching a dictionary form finds the inflected forms in the commentaries: `ἀφίημι` finds
ἀφέωνται and ἀφίενται, `σκανδαλίζω` finds ἐσκανδαλίζοντο, `ברא` finds וַיִּבְרָא.

Three steps, all CPU and all local:

1. `fetch` downloads open data into build/open/raw/lemmas/ (sha256 in sources.json there):
   - MorphGNT SBLGNT (form, lemma for every NT word; CC BY-SA 3.0),
   - the CLTK Greek lemmata table (949k Ancient Greek forms to lemma, Morpheus/Perseus based;
     MIT repository, Perseus data CC BY-SA),
   - Dodson's Greek lexicon (NT lemma glosses; CC0),
   - OSHB morphhb (WLC words with Strong's lemma numbers; morphology CC BY 4.0, text public
     domain) and Open Scriptures' Strong's Hebrew dictionary (lemma and gloss; CC BY-SA).
2. `build` turns them into build/open/lemmas.sqlite: `forms(form, lemma, src)` with both
   sides folded like the FTS table (`fold`: NFD, marks dropped, lower case, final sigma), and
   `lemmas(lemma, lang, display, gloss, strong, nt)`. MorphGNT wins over CLTK: a form the NT
   lemmatises is not also given CLTK's lemmas.
3. `corpus` (run by `semsearch.py fts-index` after the FTS table) joins that map with the FTS
   vocabulary of the index and writes `<index>.lemmas.sqlite`: `cforms(form, lemma, doc, cnt)`
   for every Greek or Hebrew word of the corpus that has a lemma, `lemmas` for those lemmas, and
   a stamp of the FTS file it was built from. About 10 s.

At query time `Lemmas(path)` expands a Greek or Hebrew word (any form, or the lemma itself) to
its lemmas and every corpus form of them; `semsearch` ORs those forms into the FTS5 query.

    uv run tools/lemmas.py fetch            # download (skips files already there; --force)
    uv run tools/lemmas.py build            # build/open/lemmas.sqlite
    uv run tools/lemmas.py corpus [--db build/index/semsearch.sqlite]
    uv run tools/lemmas.py expand ἀφίημι    # lemmas and corpus forms of a word
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import threading
import time
import unicodedata
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))
from oscompat import ro_uri  # noqa: E402
RAW = ROOT / "build" / "open" / "raw" / "lemmas"
LEMMA_DB = ROOT / "build" / "open" / "lemmas.sqlite"
DEFAULT_INDEX = ROOT / "build" / "index" / "semsearch.sqlite"
VERSION = "lemmas-1"
USER_AGENT = "biblica-research/0.1 (local research index)"

SOURCES = [
    {"id": "morphgnt", "file": "morphgnt-sblgnt-master.zip",
     "url": "https://codeload.github.com/morphgnt/sblgnt/zip/refs/heads/master",
     "home": "https://github.com/morphgnt/sblgnt", "licence": "CC-BY-SA-3.0",
     "statement": "the morphological parsing and lemmatization is made available under a "
                  "CC-BY-SA License (README.md); the SBLGNT text is CC BY 4.0 (LogosBible/SBLGNT)",
     "attribution": "Tauber, J. K., ed. (2017) MorphGNT: SBLGNT Edition. Version 6.12. "
                    "DOI 10.5281/zenodo.376200"},
    {"id": "cltk", "file": "greek_lemmata_cltk.py",
     "url": "https://raw.githubusercontent.com/cltk/grc_models_cltk/master/lemmata/"
            "greek_lemmata_cltk.py",
     "home": "https://github.com/cltk/grc_models_cltk", "licence": "MIT (repository); "
            "derived from Perseus/Morpheus data, CC BY-SA",
     "statement": "LICENSE of cltk/grc_models_cltk is MIT; its lemmata README credits the "
                  "Ancient Greek and Latin Dependency Treebank (CC BY-SA 3.0)",
     "attribution": "Classical Language Toolkit, grc_models_cltk, lemmata/greek_lemmata_cltk.py"},
    {"id": "dodson", "file": "dodson.csv",
     "url": "https://raw.githubusercontent.com/biblicalhumanities/Dodson-Greek-Lexicon/master/"
            "dodson.csv",
     "home": "https://github.com/biblicalhumanities/Dodson-Greek-Lexicon", "licence": "CC0-1.0",
     "statement": "repository licence CC0 1.0 (public domain dedication by John Dodson)",
     "attribution": "John Jeffrey Dodson, A Greek-English Lexicon of the New Testament"},
    {"id": "morphhb", "file": "morphhb-master.zip",
     "url": "https://codeload.github.com/openscriptures/morphhb/zip/refs/heads/master",
     "home": "https://github.com/openscriptures/morphhb", "licence": "CC-BY-4.0 (lemma and "
            "morphology); WLC text public domain",
     "statement": "Lemma and morphology data are licensed under a Creative Commons Attribution "
                  "4.0 International license; the WLC text is Public Domain (README.md)",
     "attribution": "Open Scriptures Hebrew Bible (OSHB), morphhb"},
    {"id": "strongs_hebrew", "file": "strongs-hebrew-dictionary.js",
     "url": "https://raw.githubusercontent.com/openscriptures/strongs/master/hebrew/"
            "strongs-hebrew-dictionary.js",
     "home": "https://github.com/openscriptures/strongs", "licence": "CC-BY-SA (JSON); "
            "Strong 1894 public domain",
     "statement": "file header: Copyright 2010, Open Scriptures. CC-BY-SA. Derived from XML",
     "attribution": "James Strong, A Concise Dictionary of the Words in the Hebrew Bible (1894), "
                    "JSON by Open Scriptures"},
]

# ---------------------------------------------------------------- fold (same as semsearch)

_MAP = str.maketrans({"đ": "d", "Đ": "d", "ς": "σ", "ø": "o", "Ø": "o", "ł": "l", "Ł": "l",
                      "ß": "ss", "æ": "ae", "Æ": "ae", "œ": "oe", "Œ": "oe"})


def fold(s: str) -> str:
    """semsearch.fts_fold: NFD, combining marks dropped, lower case, final sigma to σ."""
    s = unicodedata.normalize("NFD", s.translate(_MAP))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower().translate(_MAP)


GREEK = re.compile(r"[Ͱ-Ͽἀ-῿]")
HEBREW = re.compile(r"[א-ת]")
TOKEN = re.compile(r"\w+", re.U)


def script(w: str) -> str | None:
    return "grc" if GREEK.search(w) else "hbo" if HEBREW.search(w) else None


# ---------------------------------------------------------------- fetch

def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fetch(force: bool = False) -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    man_p = RAW / "sources.json"
    man = json.loads(man_p.read_text(encoding="utf-8")) if man_p.exists() else {}
    for s in SOURCES:
        p = RAW / s["file"]
        if force or not p.exists():
            req = urllib.request.Request(s["url"], headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=300) as r, open(p, "wb") as f:
                f.write(r.read())
            man[s["id"]] = {"retrieved": dt.date.today().isoformat()}
        man[s["id"]] = {k: v for k, v in s.items()} | man.get(s["id"], {}) | {
            "sha256": sha256(p), "bytes": p.stat().st_size}
        man[s["id"]].setdefault("retrieved", dt.date.today().isoformat())
        print(f"{s['id']}: {p.stat().st_size:,} bytes", file=sys.stderr)
    man_p.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    return man


# ---------------------------------------------------------------- parse sources

BETA = dict(zip("abgdezhqiklmncoprstufxyw", "αβγδεζηθικλμνξοπρστυφχψω"))


def beta_fold(b: str) -> str:
    """Folded Greek of a Beta Code word (`a)fi/hmi` -> αφιημι); diacritics are dropped."""
    return "".join(BETA.get(ch, "") for ch in b.lower())


def read_morphgnt(p: Path):
    """(form, lemma) for every NT word, as printed (accented)."""
    with zipfile.ZipFile(p) as z:
        for name in sorted(z.namelist()):
            if not name.endswith("-morphgnt.txt"):
                continue
            for ln in z.read(name).decode("utf-8").splitlines():
                f = ln.split(" ")
                if len(f) == 7:
                    yield f[4], f[6]
                    yield f[5], f[6]


CLTK_MIN = 4        # CLTK forms under 4 letters are mostly elisions and dialect noise (δι -> Ζεύς)
CLTK_PAIR = re.compile(r"'([^'\\]+)': '([^'\\]+)'")


def read_cltk(p: Path):
    """(form, lemma) from the CLTK table, read by regex (never executed). Lemmas that are
    compound analyses (`πρό,κατάλέγω3`) are skipped; homonym digits (`ἐπιδέω1`) dropped."""
    for f, l in CLTK_PAIR.findall(p.read_text(encoding="utf-8")):
        if "," in l or " " in l:
            continue
        yield f, re.sub(r"\d+$", "", l)


def read_dodson(p: Path) -> dict[str, tuple[str, str]]:
    """folded lemma -> (Strong's G number, brief gloss)."""
    import csv
    out: dict[str, tuple[str, str]] = {}
    with open(p, encoding="utf-8", newline="") as f:
        r = csv.reader(f, delimiter="\t")
        next(r)
        for row in r:
            if len(row) < 4:
                continue
            key = beta_fold(row[2].split(",")[0].strip())
            if key and key not in out:
                out[key] = ("G" + row[0].lstrip("0"), row[3].strip())
    return out


W_TAG = re.compile(r'<w\b([^>]*)>([^<]+)</w>')
LEMMA_ATTR = re.compile(r'\blemma="([^"]+)"')


def read_morphhb(p: Path):
    """(surface word, Strong's H number of its main morpheme) for every WLC word."""
    with zipfile.ZipFile(p) as z:
        for name in sorted(z.namelist()):
            if "/wlc/" not in name or not name.endswith(".xml") or "VerseMap" in name:
                continue
            for attrs, word in W_TAG.findall(z.read(name).decode("utf-8")):
                m = LEMMA_ATTR.search(attrs)
                if not m:
                    continue
                nums = [re.match(r"\d+", x.strip()) for x in m.group(1).split("/")]
                nums = [n.group() for n in nums if n]
                if nums:
                    yield word.replace("/", ""), "H" + nums[-1]


def read_strongs_hebrew(p: Path) -> dict[str, dict]:
    s = p.read_text(encoding="utf-8")
    body = s[s.index("{"): s.rindex("}") + 1]
    return json.loads(body)


# ---------------------------------------------------------------- build the lemma map

def build(out: Path | None = None, raw: Path | None = None, log=print) -> dict:
    out = LEMMA_DB if out is None else Path(out)
    raw = RAW if raw is None else Path(raw)
    t0 = time.perf_counter()
    forms: dict[str, set[str]] = {}            # folded form -> folded lemmas
    src: dict[str, str] = {}
    display: dict[str, dict[str, int]] = {}    # folded lemma -> accented spellings (votes)
    nt: dict[str, int] = {}

    def vote(lf: str, lemma: str, w: int = 1):
        d = display.setdefault(lf, {})
        d[lemma] = d.get(lemma, 0) + w

    for form, lemma in read_morphgnt(raw / "morphgnt-sblgnt-master.zip"):
        ff, lf = fold(form), fold(lemma)
        forms.setdefault(ff, set()).add(lf)
        src[ff] = "morphgnt"
        vote(lf, lemma, 100)
        nt[lf] = nt.get(lf, 0) + 1
    for lf in list(display):                   # the lemma is a form of itself
        forms.setdefault(lf, set()).add(lf)
        src.setdefault(lf, "morphgnt")
    n_nt = len(forms)
    for form, lemma in read_cltk(raw / "greek_lemmata_cltk.py"):
        ff, lf = fold(form), fold(lemma)
        if len(ff) < CLTK_MIN or not lf or src.get(ff) == "morphgnt":
            continue
        forms.setdefault(ff, set()).add(lf)
        src.setdefault(ff, "cltk")
        vote(lf, lemma)
    for lf in [l for l in display if l not in forms]:
        forms[lf] = {lf}
        src[lf] = "cltk"
    n_grc = len(forms)
    dodson = read_dodson(raw / "dodson.csv")
    heb = read_strongs_hebrew(raw / "strongs-hebrew-dictionary.js")
    hforms: dict[str, set[str]] = {}
    for word, num in read_morphhb(raw / "morphhb-master.zip"):
        hforms.setdefault(fold(word), set()).add(num)
        nt[num] = nt.get(num, 0) + 1
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    d = sqlite3.connect(tmp)
    d.executescript("""
        create table forms(form text, lemma text, src text);
        create table lemmas(lemma text primary key, lang text, display text, gloss text,
                            strong text, nt integer);
        create table meta(k text primary key, v text);""")
    d.executemany("insert into forms values (?, ?, ?)",
                  ((f, l, src[f]) for f, ls in forms.items() for l in ls))
    rows = []
    for lf, votes in display.items():
        strong, gloss = dodson.get(lf, (None, None))
        rows.append((lf, "grc", max(votes, key=votes.get), gloss, strong, nt.get(lf, 0)))
    d.executemany("insert into lemmas values (?, ?, ?, ?, ?, ?)", rows)
    # Hebrew: the lemma key is the Strong's number; a form also maps to it by the folded lemma
    hrows, hpairs = [], []
    for f, nums in hforms.items():
        for n in nums:
            hpairs.append((f, n, "morphhb"))
    for num, e in heb.items():
        if not num.startswith("H"):
            continue
        hpairs.append((fold(e.get("lemma", "")), num, "strongs"))
        gloss = (e.get("strongs_def") or e.get("kjv_def") or "").strip()
        hrows.append((num, "hbo", e.get("lemma"), gloss[:300], num, nt.get(num, 0)))
    d.executemany("insert into forms values (?, ?, ?)", [p for p in hpairs if p[0]])
    d.executemany("insert or ignore into lemmas values (?, ?, ?, ?, ?, ?)", hrows)
    d.execute("create index forms_form on forms(form)")
    d.execute("create index forms_lemma on forms(lemma)")
    man = json.loads((raw / "sources.json").read_text(encoding="utf-8")) if (raw / "sources.json").exists() else {}
    meta = {"version": VERSION, "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "sources": {k: {"sha256": v.get("sha256"), "licence": v.get("licence")}
                        for k, v in man.items()},
            "greek_forms_nt": n_nt, "greek_forms": n_grc, "greek_lemmas": len(display),
            "hebrew_forms": len(hforms), "hebrew_lemmas": len(hrows)}
    d.executemany("insert into meta values (?, ?)", [(k, json.dumps(v, ensure_ascii=False))
                                                     for k, v in meta.items()])
    d.commit()
    d.close()
    os.replace(tmp, out)
    meta["seconds"] = round(time.perf_counter() - t0, 1)
    meta["mb"] = round(out.stat().st_size / 1e6, 1)
    return meta


# ---------------------------------------------------------------- corpus join (after fts-index)

def corpus_path(index: Path | str) -> Path:
    index = Path(index)
    return index.with_name(index.stem + ".lemmas.sqlite")


def fts_stamp(fts_file: Path) -> dict:
    c = sqlite3.connect(ro_uri(fts_file), uri=True)
    try:
        meta = {k: json.loads(v) for k, v in c.execute("select k, v from meta")}
    finally:
        c.close()
    out = {k: meta.get(k) for k in ("chunks", "max_id", "built_at", "version")}
    out["mtime_ns"] = fts_file.stat().st_mtime_ns          # a rebuild in the same second
    return out


def build_corpus(index: Path | str = DEFAULT_INDEX, lemma_db: Path | None = None,
                 out: Path | None = None, log=print) -> dict:
    """`<index>.lemmas.sqlite`: corpus Greek/Hebrew words (from the FTS5 vocabulary of
    `<index>.fts5.sqlite`) joined to the lemma map. Reads both files read-only."""
    index = Path(index)
    lemma_db = LEMMA_DB if lemma_db is None else Path(lemma_db)
    fts_file = index.with_name(index.stem + ".fts5.sqlite")
    out = corpus_path(index) if out is None else Path(out)
    if not lemma_db.exists():
        raise FileNotFoundError(f"no lemma map {lemma_db}; run `uv run tools/lemmas.py fetch` "
                                f"and `uv run tools/lemmas.py build`")
    t0 = time.perf_counter()
    tmp = out.with_name(out.name + ".tmp")
    tmp.unlink(missing_ok=True)
    d = sqlite3.connect(ro_uri(tmp, "rwc"), uri=True)
    d.execute("pragma journal_mode=off")
    d.execute("attach database ? as f", (ro_uri(fts_file),))
    d.execute("attach database ? as l", (ro_uri(lemma_db),))
    d.execute("create virtual table temp.v using fts5vocab(f, fts, row)")
    d.executescript("""
        create table vocab(form text primary key, doc integer, cnt integer, lang text);
        create table cforms(form text, lemma text, doc integer, cnt integer, src text);
        create table lemmas(lemma text primary key, lang text, display text, gloss text,
                            strong text, nt integer, doc integer, cnt integer, nforms integer,
                            dfold text);
        create table meta(k text primary key, v text);""")
    rows = []
    for term, doc, cnt in d.execute("select term, doc, cnt from temp.v"):
        lang = script(term)
        if lang:
            rows.append((term, doc, cnt, lang))
    d.executemany("insert into vocab values (?, ?, ?, ?)", rows)
    d.execute("""insert into cforms select v.form, fo.lemma, v.doc, v.cnt, min(fo.src)
                 from vocab v join l.forms fo on fo.form = v.form group by v.form, fo.lemma""")
    d.execute("create index cforms_form on cforms(form)")
    d.execute("create index cforms_lemma on cforms(lemma)")
    d.execute("""insert into lemmas select le.lemma, le.lang, le.display, le.gloss, le.strong,
                     le.nt, sum(c.doc), sum(c.cnt), count(*), null
                 from l.lemmas le join cforms c on c.lemma = le.lemma group by le.lemma""")
    d.executemany("update lemmas set dfold = ? where lemma = ?",
                  [(fold(disp or ""), l) for l, disp in d.execute("select lemma, display from lemmas").fetchall()])
    d.execute("create index lemmas_dfold on lemmas(dfold)")
    lemma_meta = {k: json.loads(v) for k, v in d.execute("select k, v from l.meta")}
    t1 = time.perf_counter()
    nl = lemma_fts(d, index)
    t_lfts = time.perf_counter() - t1
    stats = {}
    for lang in ("grc", "hbo"):
        n, tok = d.execute("select count(*), coalesce(sum(cnt), 0) from vocab where lang = ?",
                           (lang,)).fetchone()
        ln, ltok = d.execute("""select count(*), coalesce(sum(cnt), 0) from vocab v where lang = ?
                                and exists (select 1 from cforms c where c.form = v.form)""",
                             (lang,)).fetchone()
        stats[lang] = {"forms": n, "tokens": tok, "forms_lemmatised": ln,
                       "tokens_lemmatised": ltok,
                       "token_coverage": round(ltok / tok, 3) if tok else None}
    d.commit()
    d.execute("drop table temp.v")
    d.execute("detach database l")
    d.execute("detach database f")
    meta = {"version": VERSION, "fts": fts_stamp(fts_file), "lemma_db": str(lemma_db.resolve()),
            "lemma_built_at": lemma_meta.get("built_at"),
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "coverage": stats,
            "lfts_chunks": nl, "lfts_s": round(t_lfts, 1)}
    d.executemany("insert into meta values (?, ?)", [(k, json.dumps(v, ensure_ascii=False))
                                                     for k, v in meta.items()])
    d.commit()
    d.close()
    os.replace(tmp, out)
    return meta | {"out": str(out), "seconds": round(time.perf_counter() - t0, 1),
                   "mb": round(out.stat().st_size / 1e6, 1)}


ANY_SCRIPT = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff\u05d0-\u05ea]")
SPELL_DROP = re.compile(r"[\u0591-\u05af\u05bd\u05be\u05c0\u05c3]")   # cantillation, meteg, maqaf, paseq, sof pasuq
RAW_WORD = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff\u0591-\u05c7\u05d0-\u05ea\u0300-\u036f\u1dc0-\u1dff]+")


def lemma_key_token(lemma: str) -> str:
    """How a lemma key is written in the lemma FTS column (Strong's H numbers lower-cased)."""
    return lemma.lower()


def lemma_fts(d, index: Path) -> int:
    """FTS5 table `lfts(lem)`, rowid = chunk id: for every chunk with Greek or Hebrew, the
    lemma keys of its words, one per word occurrence (a form of two lemmas gives both), so
    bm25 counts a lemma's forms as one term. Reads the chunk text from the index (read-only)."""
    d.execute("attach database ? as m", (ro_uri(index),))
    fmap: dict[str, list[str]] = {}
    for f, l in d.execute("select form, lemma from cforms"):
        fmap.setdefault(f, []).append(lemma_key_token(l))
    d.execute("create virtual table lfts using fts5(lem, content='', columnsize=0, detail=full, "
              "tokenize='unicode61')")
    batch, n = [], 0
    spell: dict[str, dict[str, int]] = {}
    for cid, text in d.execute("select id, text from m.chunks order by id").fetchall():
        if not ANY_SCRIPT.search(text):
            continue
        keys = []
        for m in RAW_WORD.finditer(text):
            w = m.group()
            toks = TOKEN.findall(fold(w))
            for t in toks:
                ks = fmap.get(t)
                if ks:
                    keys += ks
                    if len(toks) == 1:
                        v = spell.setdefault(t, {})
                        lw = SPELL_DROP.sub("", w).lower()
                        v[lw] = v.get(lw, 0) + 1
        if keys:
            batch.append((cid, " ".join(keys)))
            n += 1
        if len(batch) == 5000:
            d.executemany("insert into lfts(rowid, lem) values (?, ?)", batch)
            batch = []
    if batch:
        d.executemany("insert into lfts(rowid, lem) values (?, ?)", batch)
    d.execute("create table spell(form text primary key, spelling text)")
    d.executemany("insert into spell values (?, ?)",
                  ((f, max(v, key=v.get)) for f, v in spell.items()))
    d.commit()
    d.execute("insert into lfts(lfts) values ('optimize')")
    d.commit()
    d.execute("detach database m")
    return n


# ---------------------------------------------------------------- query side

def full_map_path(recorded: str | None, corpus: Path) -> Path | None:
    """The full lemma map (`lemmas.sqlite`, forms outside the corpus) for a corpus table. The
    path recorded at build time is absolute on the machine that built it (a Mac path on the
    Windows PC, P8.5a-fix), so it is looked for, in order: BIBLICA_LEMMA_DB; the recorded
    path; `build/open/lemmas.sqlite` under the data root of the index (the corpus table sits
    in `<root>/build/index/`), BIBLICA_DATA, and the checkout. None when none exists."""
    name = Path(str(recorded or "").replace("\\", "/")).name or LEMMA_DB.name
    cands = []
    if os.environ.get("BIBLICA_LEMMA_DB"):
        cands.append(Path(os.environ["BIBLICA_LEMMA_DB"]).expanduser())
    if recorded:
        cands.append(Path(recorded))
    corpus = Path(corpus).resolve()
    if len(corpus.parents) >= 3 and corpus.parent.name == "index" and corpus.parent.parent.name == "build":
        cands.append(corpus.parents[2] / "build" / "open" / name)
    cands.append(corpus.parent.parent / "open" / name)
    if os.environ.get("BIBLICA_DATA"):
        cands.append(Path(os.environ["BIBLICA_DATA"]).expanduser() / "build" / "open" / name)
    cands.append(ROOT / "build" / "open" / name)
    return next((c for c in cands if c.is_file()), None)


class Lemmas:
    """Read-only view of `<index>.lemmas.sqlite`. `expand(word)` -> Expansion."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.c = sqlite3.connect(ro_uri(self.path), uri=True, check_same_thread=False)
        self.meta = {k: json.loads(v) for k, v in self.c.execute("select k, v from meta")}
        self._cache: dict[str, dict] = {}
        self.lock = threading.RLock()          # one connection, shared by search threads
        full = full_map_path(self.meta.get("lemma_db"), self.path)
        self.full = (sqlite3.connect(ro_uri(full), uri=True, check_same_thread=False)
                     if full is not None else None)

    def close(self):
        self.c.close()
        if self.full is not None:
            self.full.close()

    def lemmas_of(self, word: str) -> list[str]:
        """Folded lemma keys of a word: the lemmas its folded form maps to (any form, the
        lemma itself included). A Hebrew word may also be given as a Strong's number."""
        if re.fullmatch(r"[HG]\d+", word.strip()):
            return [word.strip()]
        f = fold(word)
        cands = [r[0] for r in self.c.execute(
            "select distinct lemma from cforms where form = ? order by cnt desc", (f,))]
        cands += [r[0] for r in self.c.execute(
            "select lemma from lemmas where (lemma = ? or dfold = ?) order by cnt desc", (f, f))
            if r[0] not in cands]
        if not cands and self.full is not None:
            # a form the corpus does not hold (ἁλιέων): the full map, kept to corpus lemmas
            cands = [r[0] for r in self.full.execute("select lemma from forms where form = ?", (f,))
                     if self.c.execute("select 1 from lemmas where lemma = ?", (r[0],)).fetchone()]
        # the word is itself a dictionary form: keep only the lemmas spelled that way
        exact = [l for l in cands if l == f or fold(self.display(l) or "") == f]
        return exact or cands

    def display(self, lemma: str) -> str | None:
        r = self.c.execute("select display from lemmas where lemma = ?", (lemma,)).fetchone()
        return r[0] if r else None

    def top_forms(self, lemma: str, n: int) -> list[str]:
        with self.lock:
            return [f for (f,) in self.c.execute(
                "select form from cforms where lemma = ? order by cnt desc limit ?", (lemma, n))]

    def expand(self, word: str, max_lemmas: int = 3) -> dict:
        with self.lock:
            return self._expand(word, max_lemmas)

    def _expand(self, word: str, max_lemmas: int = 3) -> dict:
        """{word, folded, lemmas: [{lemma, display, gloss, strong, lang}], forms: {form: lemma}}.
        `forms` holds every corpus form of the word's lemmas (the word's own form included).
        An ambiguous form (several lemmas) keeps at most `max_lemmas`, most frequent first."""
        key = f"{word}\x00{max_lemmas}"
        if key in self._cache:
            return self._cache[key]
        f = fold(word)
        lem = self.lemmas_of(word)
        if len(lem) > max_lemmas:
            # rank the candidate lemmas by corpus frequency of all their forms
            cnt = {l: (self.c.execute("select cnt from lemmas where lemma = ?", (l,)).fetchone()
                       or [0])[0] for l in lem}
            lem = sorted(lem, key=lambda l: -cnt[l])[:max_lemmas]
        info, forms = [], {}
        for l in lem:
            r = self.c.execute("select display, gloss, strong, lang, doc, cnt, nforms from lemmas "
                               "where lemma = ?", (l,)).fetchone()
            if r:
                info.append({"lemma": l, "display": r[0], "gloss": r[1], "strong": r[2],
                             "lang": r[3], "doc": r[4], "cnt": r[5], "nforms": r[6]})
            for (fm,) in self.c.execute("select form from cforms where lemma = ?", (l,)):
                forms.setdefault(fm, r[0] if r else l)
        out = {"word": word, "folded": f, "lemmas": info, "forms": forms}
        self._cache[key] = out
        return out

    def forms_table(self, lemma_keys: list[str]) -> list[dict]:
        """Corpus forms of the lemmas with chunk and token counts, most frequent first."""
        if not lemma_keys:
            return []
        with self.lock:
            return self._forms_table(lemma_keys)

    def _forms_table(self, lemma_keys: list[str]) -> list[dict]:
        q = ",".join("?" * len(lemma_keys))
        return [{"form": sp or f, "folded": f, "lemma": l, "chunks": doc, "count": cnt, "src": s}
                for f, sp, l, doc, cnt, s in self.c.execute(
                    f"select c.form, sp.spelling, c.lemma, c.doc, c.cnt, c.src from cforms c "
                    f"left join spell sp on sp.form = c.form where c.lemma in ({q}) "
                    f"order by c.cnt desc", lemma_keys)]


_OPEN: dict[str, tuple[Lemmas | None, float]] = {}
_WARNED: set[str] = set()
RECHECK_S = 60.0                               # a missing or stale file is looked at again


def forget(index_file: str | Path) -> None:
    """Close and drop the cached lemma view of an index (after a reload moved away from it)."""
    lm, _ = _OPEN.pop(str(index_file), (None, 0.0))
    if lm is not None:
        try:
            lm.close()
        except sqlite3.Error:
            pass


def open_for(index_file: str | Path) -> Lemmas | None:
    """The lemma view of an index, cached per process; None (with one stderr warning) when the
    file is missing or was built from another FTS table than the one next to the index."""
    key = str(index_file)
    if key in _OPEN:
        lm, t = _OPEN[key]
        if lm is None and time.monotonic() - t < RECHECK_S:
            return None
        if lm is not None:
            try:
                same = lm.path.stat().st_mtime == lm._mtime
            except OSError:
                same = False
            if same:
                return lm
            lm.close()
    p = corpus_path(index_file)
    lm = None
    msg = None
    if not p.exists():
        msg = f"no lemma table {p}; build it with `semsearch.py fts-index` (lemma search off)"
    else:
        fts_file = Path(index_file).with_name(Path(index_file).stem + ".fts5.sqlite")
        try:
            lm = Lemmas(p)
            lm._mtime = p.stat().st_mtime
            if fts_file.exists() and lm.meta.get("fts") != fts_stamp(fts_file):
                msg = f"lemma table {p} is stale (FTS rebuilt); rerun `semsearch.py fts-index`"
                lm.close()
                lm = None
        except sqlite3.Error as e:
            msg, lm = f"lemma table {p} unreadable: {e}", None
    if msg and msg not in _WARNED:
        _WARNED.add(msg)
        print(f"lemmas: {msg}", file=sys.stderr, flush=True)
    _OPEN[key] = (lm, time.monotonic())
    return lm


def matched_forms(text: str, forms: dict[str, str], skip: set[str] = frozenset()) -> list[dict]:
    """Words of `text` whose folded form is in `forms` (form -> lemma display), first
    spelling of each, in text order; `skip` holds folded forms not to report (the query's)."""
    seen, out = set(), []
    for m in TOKEN.finditer(text):
        w = m.group()
        if not script(w):
            continue
        f = fold(w)
        if f in forms and f not in skip and f not in seen:
            seen.add(f)
            out.append({"form": w, "lemma": forms[f]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--force", action="store_true")
    sub.add_parser("build")
    c = sub.add_parser("corpus")
    c.add_argument("--db", default=str(DEFAULT_INDEX))
    e = sub.add_parser("expand")
    e.add_argument("word")
    e.add_argument("--db", default=str(DEFAULT_INDEX))
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        fetch(a.force)
    elif a.cmd == "build":
        print(json.dumps(build(), ensure_ascii=False))
    elif a.cmd == "corpus":
        print(json.dumps(build_corpus(a.db), ensure_ascii=False))
    else:
        lm = open_for(a.db)
        if lm is None:
            return 1
        x = lm.expand(a.word)
        print(json.dumps({"lemmas": x["lemmas"],
                          "forms": lm.forms_table([l["lemma"] for l in x["lemmas"]])[:40]},
                         ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
