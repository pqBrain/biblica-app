# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""P7.1: citation graph. The scholars and works cited in footnotes and bibliographies of the
book JSON, linked to the catalog, as a stand-off layer and a SQLite graph.

    uv run tools/citations.py extract [--books build/books] [--jobs 4]   # layer JSONL per book
    uv run tools/citations.py build                                      # graph SQLite (copy, swap)
    uv run tools/citations.py all                                        # both
    uv run tools/citations.py who-cites "Quillard"                       # quick queries
    uv run tools/citations.py cites <book_id>
    uv run tools/citations.py pericope "Mk 4,35-41"
    uv run tools/citations.py sample --n 120 --seed 7 --out <dir>        # hand-check sample

Local parsing only (no model). What is extracted, per block:

- `bibliography` blocks: one entry per block (the back-matter pass types them one entry per
  block in most books). Author forms `Family, Given.`, `Family, G. H.`, `FAMILY G.`, `G. H.
  Family,`, `Given Family,`; a dash line (`———.`, `—,`) repeats the previous entry's author.
  Year is the first plausible year; title is the quoted article title or the text up to the
  first `. `, ` (` or `;` after the author (and after the year in author-date entries).
- `footnote` blocks: (1) full citations, an author with initials or given name followed by a
  title (`C. Velmont, "The Lamp and the Road"`, `R. Zanforti (tr. it. ..., II, 346)`);
  (2) short citations `Family, Short Title, 14` and author-date `Family 1995, 14` /
  `Family (1995)`, only for a family name this book already cites in full (bibliography or full
  footnote citations), so ordinary capitalised words are not taken for scholars; (3) `Ibid.`,
  `Id.`, `ivi`, `ibidem` repeat the previous note's last citation.

Identity (defaults, uncalibrated): an author is `fold(family)` plus the first initial when
known; a family name seen without initials joins the book's own bibliography author of that
family, else the corpus-wide initial holding at least 80% of that family's citations. A work is
an author plus the first content words of its title: a short title joins a longer title of the
same author whose first words it repeats; an author-date citation joins the one titled work of
that author and year. Catalog link: an author to a catalog person with the same folded family
name and a compatible first initial; a work to a catalog work of that person whose title shares
its first content words (or one title's words start the other's).

Outputs: `build/layers/citations/<book_id>.jsonl` (annotation-layer format, docs/schema.md) and
`build/index/citations.sqlite` (tables `books`, `authors`, `works`, `cites`, `meta`), built into
`citations.sqlite.tmp` and swapped with os.replace. Each cite row has the citing book, pdf and
printed page, block id, the index chunk id holding the block (semsearch.sqlite) and the
pericope of that chunk (verse-index keys k1, k2 from semsearch.refs.sqlite).
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import random
import re
import sqlite3
import sys
import time
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

LAYER = "citations"
LAYER_VERSION = "1"
GRAPH_VERSION = "citations-1"
BOOKS = ROOT / "build" / "books"
LAYER_DIR = ROOT / "build" / "layers" / LAYER
GRAPH = ROOT / "build" / "index" / "citations.sqlite"
INDEX = ROOT / "build" / "index" / "semsearch.sqlite"
REFS = ROOT / "build" / "index" / "semsearch.refs.sqlite"
CATALOG = ROOT / "build" / "catalog.sqlite"

MERGE_SHARE = 0.8          # a bare family name joins an initial holding this share of its cites
YEAR_RE = re.compile(r"(?<![\d/])(1[5-9]\d\d|20[0-2]\d)(?:[a-z])?(?![\d])")

# ------------------------------------------------------------------ text helpers

UP = "A-ZÀ-ÖØ-ÞĀ-ſ"        # Latin capitals incl. accented and Latin Extended-A
LO = "a-zß-öø-ÿĀ-ſ"
PARTICLE = r"(?:van|von|de|der|den|di|del|della|dell'|du|le|la|ten|ter|vander|zu|St\.?)"
FAMILY = rf"(?:(?:{PARTICLE})\s+){{0,2}}[{UP}][{LO}'’]+(?:[-‑][{UP}][{LO}'’]+)?"
FAMILY_UP = rf"[{UP}][{UP}'’]+(?:[-‑ ][{UP}][{UP}'’]+)?"  # PESCH, DE LA POTTERIE
INITIALS = rf"(?:[{UP}][{LO}]?\.[\s‑-]?){{1,3}}"           # J. / J.-M. / Ch. / G.H.
GIVEN = rf"[{UP}][{LO}]{{2,}}(?:\s+[{UP}]\.)?"            # Rudolf / Craig A.

# capitalised words that open notes but are not scholars (all languages of the corpus)
NOT_NAMES = {
    w.lower() for w in """
    See Cf Cfr Compare Contra So Thus Also But And The This That These Those In On For With From
    As At By An A It Its He She They We There Here When Where While Which Who What Why How
    Note Notes Vedi Voir Siehe Vgl Vid Ibid Id Idem Ibidem Ivi Ivi Op Loc Art Vol Vols Ed Eds
    Hrsg Trad Tr Transl Repr Rev Dio Gesù Gesu Cristo Dieu Jésus Jesus Christ Christus God Lord
    Signore Seigneur Herr Gott Iesus Deus Spirito Esprit Geist Spirit Holy Santo Saint Sankt San
    Mark Marco Marc Markus Marcos Matthew Matteo Matthieu Matthäus Mateo Luke Luca Luc Lukas
    Lucas John Giovanni Jean Johannes Juan Paul Paolo Paulus Pablo Peter Pietro Pierre Petrus
    Pedro Moses Mosè Moïse Mose David Davide Elijah Elia Élie Elias Isaiah Isaia Isaïe Jesaja
    Abraham Israel Israele Israël Jerusalem Gerusalemme Jérusalem Galilee Galilea Galilée Rome
    Roma Judaism Judea Giudea Pharisees Farisei Pharisiens Gospel Gospels Vangelo Vangeli
    Évangile Evangelium Evangelio Testament Testamento Bible Bibbia Bibel Biblia Scripture Torah
    Law Legge Loi Gesetz Church Chiesa Église Kirche Iglesia Greek Hebrew Latin Aramaic Syriac
    Coptic Greco Ebraico Latino Grec Hébreu Griechisch Hebräisch Septuagint Vulgate Vulgata LXX
    Old New Nuovo Nouveau Neues Antico Ancien Altes Antiguo Nuevo Introduction Introduzione
    Commentary Commentario Commento Kommentar Comentario Studies Studi Études Studien Theology
    Teologia Théologie Theologie Journal Review Revue Rivista Zeitschrift Press University Verlag
    Editrice Éditions Edizioni Editorial Chapter Capitolo Chapitre Kapitel Section Part Parte
    January February March April May June July August September October November December
    Monday Sunday Sabbath Sabato Passover Pasqua Pâque Easter Pentecost Pentecoste
    Mt Mk Lk Jn Mc Lc Gv Gen Ex Lev Num Deut Dt Is Isa Jer Ez Ezek Dan Ps Sal Prov Rom Cor Gal
    Eph Phil Col Thess Tim Tit Heb Jas Pet Rev Ap Apoc Acts Atti Actes Hos Joel Amos Mic Zech Mal
    Sir Wis Sap Tob Jdt Macc Mac Esd Neh Sam Kgs Re Chr Cron Josh Gs Judg Gdc Ruth Est Job Gb Qo
    Eccl Cant Song Lam Bar Ob Jon Nah Hab Zeph Sof Hag Ag Zc Ml Os Gl Am Abd Gn Lv Nm Mi Na
    Josephus Philo Origen Jerome Augustine Chrysostom Tertullian Irenaeus Eusebius Justin
    Ignatius Clement Cyril Ambrose Hilary Bede Aquinas Thomas Luther Calvin Erasmus Mishnah
    Talmud Targum Midrash Qumran Didache Barnabas Hermas Polycarp Tacitus Pliny Suetonius
    Antiquities Ant War Bell Ag Ap Vita Life Hist Nat Ann Ep Epist Hom Comm Adv Haer Dial Apol
    Strom Paed Contra Cels Princ De Civ Conf Trin Serm Tract Quaest Summa Opera Werke Works
    Part Book Libro Livre Buch Table Tavola Index Indice Fig Figure Plate Map Note Nota
    Roman Romans Romani Jewish Jews Giudei Ebrei Juifs Juden Christian Christians Cristiani
    Gentiles Pagani Samaritan Samaritani Herod Erode Hérode Pilate Pilato Pilate Caesar Cesare
    Satan Satana Beelzebul Son Figlio Fils Sohn Hijo Father Padre Père Vater Kingdom Regno Royaume
    Reich Reino Heaven Cielo Ciel Himmel Messiah Messia Messie Elohim Yahweh Jahwe Kyrios
    English Italian French German Spanish Inglese Italiano Francese Tedesco Spagnolo
    Codex Codice Sinaiticus Vaticanus Alexandrinus Bezae Washingtonianus Koridethi Papyrus
    Nestle Aland NA UBS SBLGNT RSV NRSV NIV ESV KJV NASB NEB REB NAB NJB CEI TOB BJ Luther
    Jub Test Apoc Bar Ps Sol Odes Sib Or Asc Isa Mart Pol Gos Thom Pet Clem Diogn Herm Vis Mand
    Der Die Das Dem Den Des Ein Eine Il Lo La Le Les Gli El Los Las Un Une Una Uno Jesu Christi
    Gottes Dei Domini Iesu Jesús Christo Kyriou Theou
    Did Barn Ign Eph Magn Trall Smyrn Pol Phld
    Genesis Exodus Leviticus Numbers Deuteronomy Joshua Judges Kings Chronicles Ezra Nehemiah
    Esther Psalms Psalm Proverbs Ecclesiastes Isaiah Jeremiah Lamentations Ezekiel Daniel Hosea
    Obadiah Jonah Micah Nahum Habakkuk Zephaniah Haggai Zechariah Malachi Tobit Judith Wisdom
    Sirach Maccabees Baruch Corinthians Galatians Ephesians Philippians Colossians Thessalonians
    Timothy Titus Philemon Hebrews Jude Revelation Apocalypse Genesi Esodo Levitico Numeri
    Deuteronomio Giosuè Giudici Salmi Salmo Proverbi Qoelet Isaia Geremia Ezechiele Daniele Osea
    Michea Zaccaria Malachia Sapienza Siracide Corinzi Galati Efesini Filippesi Colossesi Ebrei
    Giacomo Apocalisse Genèse Exode Lévitique Nombres Deutéronome Psaumes Proverbes Isaïe Jérémie
    Ézéchiel Corinthiens Galates Éphésiens Hébreux Jacques Psalmen Jesaja Jeremia Ezechiel
    Korinther Galater Epheser Hebräer Offenbarung Génesis Éxodo Salmos Isaías Hechos
    Corintios Gálatas Hebreos Apocalipsis
    """.split()
}


# words that open a note before an author ("See E. Ostrander", "Già R. Zanforti") and publishers
LEAD_WORDS = {
    w.lower() for w in """
    See Cf Cfr Also So Thus Contra Pace Like Unlike Similarly Likewise Further Furthermore Again
    Recently Already Earlier Later Most Many Some Others Both Even Only Especially Notably Thus
    According Following Against Besides Already Già Anche Secondo Così Cosi Pure Ancora Come
    Contro Diversamente Similmente Analogamente Invece Inoltre Mentre Oltre Ora Qui Vedi Cosí
    Selon Comme Chez Voir Ainsi Aussi Contre Déjà Deja Mais Bei Nach Nur Auch Gegen Schon Vgl
    Siehe Ebenso Según Segun Véase Vease Ver También Tambien Contra Ya Pero Per Para Pour Für
    Laut Gemäß Mit Durch Avec Sans Senza Con Da Dans Nella Nel Nei Dal Dei Degli Supra Infra
    Vide Vedasi Vedere Leggi Lees Lies Read Esp Especially Spec Bes Insbesondere Soprattutto
    """.split()
}
PUBLISHERS = {
    w.lower() for w in """
    Blackwell Eerdmans Fortress Brill Siebeck Mohr Paideia Herder Cerf Gabalda Doubleday Abingdon
    Westminster Zondervan Hendrickson Continuum Routledge Macmillan Harper Scribner Scribners
    Kregel InterVarsity Liturgical Paulist Orbis Vandenhoeck Ruprecht Kohlhammer Gütersloher
    Benziger Neukirchener Patmos Pustet Echter Borla Queriniana Dehoniane Paoline Marietti
    Morcelliana Cittadella Claudiana Gregoriana Beauchesne Desclée Desclee Lethielleux Seuil
    Aubier Peeters Gruyter Teubner Clarendon Penguin SCM SPCK Epworth Lutterworth Pickering
    Broadman Holman Tyndale Pelican Hermeneia Polebridge Mellen Rowman Littlefield Wipf Cascade
    Pickwick Sigueme Sígueme Cristiandad Ediciones Editorial Editrice Verlag Press Publishers
    International Intemational University Universita Università Université Universität College
    Seminary Institute Institut Istituto Society Societies Academy Akademie Library Trinity
    """.split()
}


def fold(s: str) -> str:
    """Lower case, accents off, apostrophes and spaces normalised."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("’", "'").replace("‑", "-").lower()
    return re.sub(r"\s+", " ", s).strip()


NOT_NAMES = {fold(w) for w in NOT_NAMES}
LEAD_WORDS = {fold(w) for w in LEAD_WORDS}
PUBLISHERS = {fold(w) for w in PUBLISHERS}


def flat(text: str) -> str:
    """Block text on one line: hyphenated line breaks joined, newlines to spaces."""
    t = re.sub(r"(\w)[-‐]\n(\w)", r"\1\2", text or "")
    t = t.replace("\n", " ")
    t = re.sub(r"\[\^[^\]]*\]", "", t)                 # footnote calls
    return re.sub(r"[ \t]+", " ", t).strip()


STOP_TITLE = {
    "the", "a", "an", "of", "on", "in", "and", "to", "for", "il", "lo", "la", "i", "gli", "le",
    "di", "del", "della", "dei", "e", "un", "una", "le", "les", "des", "du", "de", "et", "l",
    "der", "die", "das", "des", "und", "zum", "zur", "im", "el", "los", "las", "y", "en", "al",
    "per", "su", "nel", "nella", "dans", "sur", "pour", "von", "zu", "über", "uber", "d",
}


PAGE_WORDS = {"p", "pp", "pag", "pagg", "vol", "vols", "s", "ss", "f", "ff", "cit", "op", "oc",
              "art", "n", "nn", "col", "coll", "bd", "t", "tome", "tomo", "i", "ii", "iii", "iv",
              "v", "vi", "esp", "spec", "bes"}
# series and format words that may follow a one-word commentary title ("Matthew 21-28, Hermeneia")
SERIES_WORDS = {"hermeneia", "ncb", "nicnt", "nigtc", "wbc", "ab", "icc", "bnt", "bntc", "ekk",
                "ekkn", "ekknt", "sp", "nac", "niv", "nivac", "tntc", "pntc", "bect", "becnt",
                "zecnt", "ntl", "htk", "htknt", "rnt", "nt", "commentary", "commentario",
                "commento", "kommentar", "comentario", "commentaire", "rev", "ed", "edition",
                "revised", "vol", "volume", "part", "parte", "teil"}


def title_words(title: str) -> list[str]:
    ws = re.findall(r"[a-z0-9]+", fold(title))
    return [w for w in ws if w not in STOP_TITLE]


def key_words(title: str) -> list[str]:
    """Title words for identity: page and volume numbers dropped ("Matthew 2:538" = "Matthew")."""
    return [w for w in title_words(title) if not w.isdigit() and w not in PAGE_WORDS]


def clean_title(t: str | None) -> str | None:
    """Quotes and trailing page numbers off: `“Matthew,” 153.` -> `Matthew`."""
    if not t:
        return t
    t = re.sub(r"(?:[,.;:]?\s*(?:pp?|pagg?|S|vol)\.?)?[,.;:]?\s*[\d\s,.:;–\-]*$", "", t.strip())
    t = t.strip(" “”\"«»‘’',.;:")
    return t or None


def title_key(title: str | None, n: int = 4) -> str:
    return " ".join(key_words(title or "")[:n])


def norm_family(fam: str) -> str:
    """`DE LA POTTERIE` -> `de la Potterie` for display; key is fold()."""
    fam = fam.strip(" ,.;:")
    if fam.isupper() and len(fam) > 2:
        parts = re.split(r"([ -])", fam)
        fam = "".join(p if p in " -" else (p.lower() if p.lower() in {"de", "la", "van", "von",
                                                                     "der", "den", "di", "del",
                                                                     "della", "du", "le"}
                                           else p.capitalize()) for p in parts)
    return fam


def first_initial(given: str | None) -> str:
    if not given:
        return ""
    m = re.search(rf"[{UP}]", given)
    return fold(m.group(0)) if m else ""


def author_key(family: str, given: str | None) -> str:
    fam = fold(family).replace(" ", "_").replace("'", "")
    ini = first_initial(given)
    return f"{fam}|{ini}"


# ------------------------------------------------------------------ bibliography entries

DASH = re.compile(r"^\s*(?:[—–_-]{2,}|—|Id\.|Idem|Ead\.|Eadem|Ders\.|Dies\.)\s*[.,:]?\s*")
AFTER_GIVEN = r"(?:\s*[.,:;(]|(?<=\.)\s+(?=[\w“\"«‘']))"   # "Sim, D. C., The" / "Campbell, J. The"
BIB_PATTERNS = [
    # Family, Given / Family, G. H.   (optionally followed by ", and/&/e ...")
    ("fam_given", re.compile(rf"^(?P<fam>{FAMILY}),\s*(?P<given>(?:{INITIALS}|{GIVEN})(?:\s+(?:{INITIALS}|{GIVEN}(?=[.,])))?)(?:\s+(?:{PARTICLE}))?{AFTER_GIVEN}")),
    # FAMILY G. / FAMILY, G. / Family G., (Italian, French catalogues)
    ("upper", re.compile(rf"^(?P<fam>{FAMILY_UP}|{FAMILY}),?\s+(?P<given>{INITIALS})\s*[.,:;(-]")),
    ("upper", re.compile(rf"^(?P<fam>{FAMILY_UP}),?\s+(?P<given>{GIVEN})\s*[.,:;(-]")),
    ("upper", re.compile(rf"^(?P<fam>{FAMILY_UP}),?\s+(?P<given>[{UP}]{{1,2}}(?:\.?\s?[{UP}]\.?)?),\s")),
    # Family (G.) - French catalogues: "Trapp (E.)-Walther (R.)"
    ("fam_paren", re.compile(rf"^(?P<fam>{FAMILY}|{FAMILY_UP})\s*\((?P<given>{INITIALS})\s*\)")),
    # G. H. Family, / Given Family,
    ("given_fam", re.compile(rf"^(?P<given>{INITIALS}|{GIVEN}\s+(?:[{UP}]\.\s*)?)\s*(?P<fam>{FAMILY})\s*[,.(]")),
    # FAMILY alone then title (rare)
    ("upper_only", re.compile(rf"^(?P<fam>{FAMILY_UP})[,.]\s+(?=[{UP}“\"«])")),
]


ENTRY_HEAD = re.compile(
    rf"(?:^|(?<=[.)”\"»]\s)(?<![{UP}]\.\s))(?=(?:{FAMILY}),\s*(?:{INITIALS}|{GIVEN})(?:\s+(?:{INITIALS}|{GIVEN}))?{AFTER_GIVEN})"
    rf"|(?:^|(?<=[.)”\"»]\s))(?=[—–_]{{2,}}\s*[.,])")


def bib_entries(text: str, prev: dict | None) -> list[dict]:
    """Every entry of a block that holds several ("Pell, Ada R. The Quiet Hill ... 2001. Treve,
    Morna D. “Mark.” ..."); spans are offsets in the flattened text."""
    t = flat(text)
    heads = [m.start() for m in ENTRY_HEAD.finditer(t)]
    if not heads or heads[0] != 0:
        heads = [0] + heads
    out = []
    for a, b in zip(heads, heads[1:] + [len(t)]):
        e = parse_bib(t[a:b], prev)
        if e:
            e["span"] = [a, b]
            e["head"] = a + e.get("head", 0)
            e["surface"] = t[a:b][:120]
            out.append(e)
            prev = e
    return out


def parse_bib(text: str, prev: dict | None) -> dict | None:
    """One bibliography entry -> {family, given, title, year, span} or None."""
    t = flat(text)
    if len(t) < 12:
        return None
    m = DASH.match(t)
    fam = given = None
    end = 0
    form = None
    if m and prev:
        fam, given, end, form = prev["family"], prev.get("given"), m.end(), "ditto"
    else:
        for name, rx in BIB_PATTERNS:
            m = rx.match(t)
            if m:
                fam = norm_family(m.group("fam"))
                given = (m.groupdict().get("given") or "").strip() or None
                end = m.end() - 1 if t[m.end() - 1] in "(" else m.end()
                form = name
                break
    if not fam or fold(fam).split(" ")[-1] in NOT_NAMES | PUBLISHERS or len(fold(fam)) < 2:
        return None
    if form in ("fam_given", "upper") and given and "." not in given and re.match(r"^[\s,]*\d", t[end:]):
        return None                     # "Ostrander, Garden, 45": a short title, not a given name
    rest = t[end:].strip(" .,:;")
    rest = re.sub(r"^\(\d{1,4}[a-z]?\)[.,]?\s*", "", rest)           # "(85)," entry numbers
    for _ in range(4):
        rest = re.sub(rf"^[-–]\s*(?:{FAMILY}|{FAMILY_UP})\s*\({INITIALS}\s*\)\s*", "", rest)
    rest = rest.strip(" .,:;")
    year = None
    ym = re.match(r"^\(?(1[5-9]\d\d|20[0-2]\d)[a-z]?\)?[.,:]?\s*", rest)
    if ym:                                         # author-date entry
        year = int(ym.group(1))
        rest = rest[ym.end():]
    # co-authors: "and Rohrbaugh, Richard L." / "e" / "et" / "&" — skipped, title follows
    for _ in range(3):
        rest = re.sub(rf"^(?:and|&|e|et|und|y|with|–|-)\s+(?:(?:{INITIALS}|{GIVEN})\s*)?(?:{FAMILY}|{FAMILY_UP})"
                      rf"(?:,\s*(?:{INITIALS}|{GIVEN}))?[.,]?\s*", "", rest)
    rest = re.sub(r"^\(?(?:eds?|hrsg|dir|a cura di|éd|éds)\.?\)?[.,]?\s*", "", rest, flags=re.I)
    ym = ym or re.match(r"^\(?(1[5-9]\d\d|20[0-2]\d)[a-z]?\)?[.,:]?\s*", rest)
    if ym and year is None:
        year = int(ym.group(1))
        rest = rest[ym.end():]
    title = _title(rest)
    if year is None:
        ys = YEAR_RE.findall(t[end:])
        year = int(ys[0]) if ys else None
    quoted = bool(re.match(r"^[“\"«‘']", rest))
    if not title or not (good_title(title) or (quoted and title_words(title))):
        return None
    return {"family": fam, "given": given, "title": title, "year": year, "form": form,
            "span": [0, len(t)], "text": t, "head": end}


TITLE_END = re.compile(
    r"\.\s|\s[(\[]|;|,\s(?=\d)|,\s(?:ed|eds|tr|trans|transl|vol|vols|trad|hrsg|rev|repr|coll|pagg?|pp?)\b"
    rf"|,\s(?:[{UP}][{LO}]+(?:[- ][{UP}][{LO}]+){{0,2}}(?:\s?[-–/]\s?[{UP}][{LO}]+)?)\s*(?::|\d{{4}}|,\s*\d{{4}})"
    r"|,\s(?:[A-Z]{2,6}|[A-Z][A-Za-z]{1,5}[A-Z]{1,4})\s*\d"   # ", NICNT 2", ", WUNT 2/24"
)
ABBR_END = re.compile(r"(?:\b(?:St|Sts|S|SS|Ss|Mt|Mk|Mc|Lk|Lc|Jn|Gv|Mr|Dr|Rev|Ste|Hl|hl|Vol|vol|No|nr|cf|Bd|Jh|Jhs)|\b[A-Z])$")


def good_title(t: str) -> bool:
    """A title, not a page, a cross-reference or an abbreviation (`tr. it`, `cfr`, `op. cit`)."""
    if re.match(r"^(?:p|pp|s|ss|S|col|coll|vol|vols|cf|cfr|op|tr|trad|trans|ed|eds|hrsg|ibid|art|n|nn|v|vv|in|ivi|loc|cit|ad|sub)\b\.?", t, re.I):
        return False
    ws = title_words(t)
    if not ws or (len(ws) == 1 and len(t) < 8):
        return False
    return bool(re.match(rf"^[{UP}“\"«‘'0-9]", t))


def _title(rest: str) -> str | None:
    rest = rest.strip()
    q = re.match(r"^[“\"«‘']\s*(.+?)\s*[”\"»’'](?=[\s.,:;]|$)", rest)
    if q:
        return q.group(1).strip(" ,.")
    end = None
    for m in TITLE_END.finditer(rest):
        if m.start() < 3:
            continue
        if m.group(0).startswith(".") and ABBR_END.search(rest[:m.start()]):
            continue                    # "The Gospel according to St. Mark": not the end
        end = m.start()
        break
    if end is None:
        end = len(rest)
    if end > 220:
        end = 220
    title = rest[:end].strip(" ,.:")
    if len(title) < 3:
        return None
    if re.fullmatch(r"[\d\s.,:;()-]*", title):
        return None
    return title


# ------------------------------------------------------------------ footnote citations

IBID = re.compile(r"^\s*(?:Ibid|Ibidem|Ib|Id|Idem|Ivi|Ivi|Eadem|Ead|Ebd|Ebenda)\b\.?", re.I)
# initials or given name, then family, then a comma / bracket / colon (full citation)
FULL_FN = re.compile(
    rf"(?<![\w.])(?P<given>{INITIALS}|{GIVEN}\s+(?:[{UP}]\.\s*)?)\s*(?P<fam>{FAMILY})"
    rf"(?:\s+(?:et\s+al\.|and\s+(?:{INITIALS}|{GIVEN}\s)?\s*{FAMILY}|e\s+(?:{INITIALS})?\s*{FAMILY}))?"
    rf"(?P<tail>\s*[,:(]|\s+(?:in|nel|dans|im)\s)")
# initials then family with no punctuation after ("R. Zanforti ritiene ...")
INIT_FN = re.compile(rf"(?<![\w.])(?P<given>(?:[{UP}]\.\s?-?){{1,3}})\s*(?P<fam>{FAMILY})\b")
UPPER_FN = re.compile(rf"(?<![\w.])(?P<fam>[{UP}]{{4,}}(?:[-‑ ][{UP}]{{2,}})?),?\s+(?P<given>{INITIALS})(?=[\s,])")
# small capitals read as capitals or mixed case: "M. HALLGREN", "R. TreVENNA", "Ada MORVAN"
FAMILY_SC = (rf"(?:[{UP}]{{5,}}(?:[-‑ ][{UP}]{{2,}})?"                       # HALLGREN
             rf"|(?:(?:{PARTICLE}|[vV][aA][nN]|[dD][eE])\s+)?[{UP}](?=[{LO}{UP}'’]*[{UP}][{LO}{UP}]*\b)[{LO}{UP}'’]{{3,}})")  # TreVENNA, vAN DORMAL
CAPS_FN = re.compile(rf"(?<![\w.])(?P<given>{INITIALS}|{GIVEN}\s+)\s*(?P<fam>{FAMILY_SC})(?P<tail>\s*[,:(]|\s+(?:in|nel|dans|im|en)\s)")
ROMAN = re.compile(r"^[IVXLCDM]+$")
PLACES = {
    w.lower() for w in """
    London Londres Londra Paris Parigi Roma Rome Göttingen Gottingen Tübingen Tubingen Leiden
    Freiburg Friburgo Fribourg Stuttgart Edinburgh Oxford Cambridge Philadelphia York Grand
    Rapids Brescia Bologna Torino Milano Assisi Madrid Barcelona Salamanca Neukirchen Würzburg
    Wurzburg Regensburg Düsseldorf Dusseldorf Berlin Leipzig Zürich Zurich München Munchen Munich
    Mainz Gütersloh Gutersloh Sheffield Louvain Leuven Lyon Genève Geneve Geneva Napoli Firenze
    Nashville Minneapolis Louisville Chicago Boston Downers Collegeville
    Maryknoll Waco Dallas Atlanta Leicester Exeter Basel Bâle Bern Wien Vienna Gembloux Tournai
    Bruges Brussels Bruxelles Padova Milan Turin Genova Verona Casale Bari Cinisello Balsamo
    Estella Bilbao Sevilla Valencia Buenos Aires Lisboa Neuchâtel Neuchatel Lund Uppsala Kampen
    Assen Amsterdam Utrecht Gorgias Piscataway Eugene Sheffield Sonoma Mohr Berkeley Washington
    """.split()
}
PLACES = {fold(w) for w in PLACES}


SHORT_ANY = re.compile(
    rf"(?<![\w.\-‑])(?P<fam>{FAMILY}|{FAMILY_SC})\*?"
    rf"(?:,\s*(?:[IVX]{{1,4}},\s*)?(?:pp?|pagg?|S|col|coll)\.\s*(?P<num>\d+)"
    rf"|,\s*(?:op\.\s?cit|o\.\s?c|art\.\s?cit|loc\.\s?cit|a\.\s?a\.\s?O)\.(?P<num3>)"
    rf"|\s\(?(?P<ady>1[5-9]\d\d|20[0-2]\d)[a-z]?(?::\s*\d|,\s*(?:pp?\.\s*)?\d|\))"
    rf"|,\s*(?P<st>[{UP}“\"«‘][^,;()]{{2,70}}?),\s*(?:[IVX]{{1,4}},\s*)?(?:pp?\.|pagg?\.|S\.|spec\.|esp\.|bes\.)?\s*\d+(?!\d)"
    rf"|\s\((?P<st2>[{UP}“\"«‘][^,;()]{{2,70}}?),\s*(?:pp?\.|pagg?\.|S\.)?\s*\d+(?!\d)"
    rf"|,\s*(?P<num2>\d{{1,4}})(?:[-–]\d+)?\s*(?=[.;:,)]|$))")


def strip_particle(fam: str, known) -> str:
    """"di Zanforti", "de Morlacchi" in running prose are prepositions: drop a lower-case particle
    unless the book cites the family with it ("de Morvan")."""
    m = re.match(r"^(?:di|da|de|del|della|des|du|dei)\s+(?=[A-ZÀ-Þ])", fam)
    if m and fold(fam) not in known:
        return fam[m.end():]
    return fam


def title_slot(t: str, i: int, taken) -> bool:
    """True when position i is the title slot of a citation found just before it:
    "Velmont, Bridges, 1-16", "Treve (Wells, 51)", "W. Ostrander, Der Garten, ..."."""
    for _, e in taken:
        if e <= i and i - e < 45 and re.fullmatch(r"\*?\s*[,(:]?\s*[^;.\d]*", t[e:i]):
            return True
    return False


def short_title_ok(t: str) -> bool:
    """Short titles in notes may be one word ("Essays", "History", "Doppelgebot")."""
    if good_title(t):
        return True
    w = t.strip(" “”\"«»")
    return bool(re.fullmatch(rf"[{UP}][{LO}]{{3,}}", w)) and fold(w) not in NOT_NAMES


def after_publisher(t: str, i: int) -> bool:
    """"T&T Clark", "T. and T. Clark"."""
    return bool(re.search(r"T\.?\s?(?:&|and|e)\s?T\.?\s?$", t[max(0, i - 10):i]))


def _cand_title(after: str) -> tuple[str | None, int | None]:
    """Title and year right after a full citation's author."""
    a = after.lstrip(" ,:")
    year = None
    ym = YEAR_RE.search(a[:160])
    if ym:
        year = int(ym.group(1))
    t = _title(a)
    if t and not good_title(t):
        t = None
    if t and len(t) > 160:
        t = t[:160]
    return t, year


def parse_footnote(text: str, known: dict, last: list) -> list[dict]:
    """Citations in one footnote. known: folded family -> {given forms}; last: the previous
    note's citations (for Ibid.)."""
    t = flat(text)
    out: list[dict] = []
    taken: list[tuple[int, int]] = []

    def free(a, b):
        return all(b <= x or a >= y for x, y in taken)

    def add(c):
        out.append(c)
        taken.append(tuple(c["span"]))

    prev = None
    for e in bib_entries(text, None):
        # a note in bibliography form: "Dewey, Joanna. “Title.” JBL 92 (1973)" or "Pell, A. R. ...";
        # not "Velmont, Bridges, 51" (a short citation) nor "See E. Quillard, ..." (a full one)
        ok = (e["form"] == "ditto" and prev is not None) or (
            e["form"] in ("fam_given", "upper", "fam_paren")
            and ("." in (e.get("given") or "") or e.get("year"))
            and fold((e.get("given") or "").split()[0].rstrip(".")) not in LEAD_WORDS | NOT_NAMES)
        if not ok:
            continue
        e.pop("text", None)
        e["form"] = "note_bib" if e["form"] != "ditto" else "ditto"
        e["span"] = [e["span"][0], max(e["head"], e["span"][0] + 1)]
        add(e)
        prev = e
    if IBID.match(t) and last and free(0, 3):
        c = dict(last[-1])
        c.update(form="ibid", span=[0, IBID.match(t).end()], surface=IBID.match(t).group(0))
        add(c)
    for rx, form in ((FULL_FN, "full"), (CAPS_FN, "full"), (UPPER_FN, "full"), (INIT_FN, "initials")):
        for m in rx.finditer(t):
            fam = norm_family(m.group("fam"))
            ff = fold(fam).split(" ")[-1]
            if (ff in NOT_NAMES or ff in PUBLISHERS or ff in PLACES or len(ff) < 3
                    or ROMAN.match(m.group("fam")) or not free(m.start(), m.end())
                    or re.match(r"^[ldLD]['’]", m.group("fam")) or after_publisher(t, m.start("fam"))):
                continue
            given = m.group("given").strip()
            start = m.start()
            while True:                     # "See E. Ostrander", "Cf. V. K. Treve", "Per Zanforti"
                gw = given.split()
                g0 = fold(gw[0].rstrip(".")) if gw else ""
                initial = (bool(gw) and gw[0].endswith(".") and len(gw[0].rstrip(".-")) <= 2
                           and g0 not in {"cf", "ed", "tr", "st", "vv", "pp", "ss", "id", "ib", "op"})
                if gw and not initial and (g0 in LEAD_WORDS or g0 in NOT_NAMES or re.search(r"(mente|ment|ly)$", g0)):
                    rest_g = " ".join(gw[1:])
                    start = m.start("given") + (m.group("given").find(gw[1]) if len(gw) > 1 else len(m.group("given")))
                    given = rest_g
                    continue
                break
            if not given:
                continue                    # left to the short-citation pass
            title, year = _cand_title(t[m.end():]) if form == "full" else (None, None)
            if "." not in given:
                # a full name without initials: a family this book cites, or a full reference
                # (title and year follow) as in "Dorian Velmont, The Seven Bridges (… 1999)"
                if fold(given) in NOT_NAMES or fold(given) in LEAD_WORDS:
                    continue
                if fold(fam) not in known and not (title and year and m.group("tail").strip() == ","
                                                   and ff not in LEAD_WORDS
                                                   and fold(title.split()[0]).strip(",") not in PLACES):
                    continue
            if form == "initials":
                y = YEAR_RE.search(t[m.end():m.end() + 40])
                year = int(y.group(1)) if y else None
            add({"family": fam, "given": given, "title": title, "year": year, "form": form,
                 "span": [start, m.end()], "surface": t[start:m.end()].strip(" ,:(")})
    # short citations of any family with a page: "Quillard, p. 37", "Morlacchi, I, pag. 495",
    # "Velmont, 559-61", "Corran, St. Ambrel, 546", "HALLGREN, Lampenlicht, 117-19"
    pos = 0
    while True:
        m = SHORT_ANY.search(t, pos)
        if not m:
            break
        pos = m.start() + 1
        fam = strip_particle(norm_family(m.group("fam")), known)
        ff = fold(fam)
        last_w = ff.split(" ")[-1]
        if (last_w in NOT_NAMES or last_w in PUBLISHERS or last_w in PLACES or last_w in LEAD_WORDS
                or len(last_w) < 3 or ROMAN.match(m.group("fam")) or not free(m.start(), m.end("fam"))
                or title_slot(t, m.start(), taken) or after_publisher(t, m.start())):
            continue
        title = m.groupdict().get("st") or m.groupdict().get("st2")
        if title and (not short_title_ok(title) or fold(title.split()[0]) in PLACES):
            continue
        num = m.group("num") or m.group("num2")
        if num and YEAR_RE.fullmatch(num) and not title:
            continue                    # ", 1990." is a year, not a page
        year = int(m.group("ady")) if m.groupdict().get("ady") else None
        add({"family": fam, "given": None, "title": title, "year": year,
             "form": "author_date" if year else "short",
             "span": [m.start(), m.end("fam")], "surface": fam})
        pos = m.end("fam")
    # short and author-date citations: families this book already cites in full
    if known:
        for m in re.finditer(rf"(?<![\w.])(?P<fam>{FAMILY})(?P<tail>\s*(?:\(?\s*(?:1[5-9]\d\d|20[0-2]\d)[a-z]?\b|,\s*(?=[{UP}“\"«\d])|:\s*\d))", t):
            fam = strip_particle(norm_family(m.group("fam")), known)
            ff = fold(fam)
            if ff not in known or ff.split(" ")[-1] in NOT_NAMES | PUBLISHERS or not free(m.start(), m.end()):
                continue
            tail = t[m.end("fam"):]
            ym = re.match(r"\s*\(?\s*(1[5-9]\d\d|20[0-2]\d)", tail)
            year = int(ym.group(1)) if ym else None
            title = None
            if year is None:
                tm = re.match(r",\s*(.+?)(?:,\s*\d|\s\(|\.\s|;|$)", tail)
                title = tm.group(1).strip() if tm and not re.match(r"^\d", tm.group(1)) else None
                if title and len(title) > 120:
                    title = None
            add({"family": fam, "given": None, "title": title, "year": year,
                 "form": "author_date" if year else "short",
                 "span": [m.start(), m.end("fam")], "surface": fam})
    out.sort(key=lambda c: c["span"][0])
    return out


# ------------------------------------------------------------------ one book

def extract_book(path: str) -> dict:
    """Book JSON -> {book, cites: [...]} with every citation found (book-local resolution)."""
    d = json.loads(Path(path).read_text())
    bk = d["book"]
    pages = d.get("pages") or []
    bibs: list[dict] = []
    prev = None
    blocks = []
    for p in pages:
        for b in p.get("blocks") or []:
            if b.get("type") in ("bibliography", "footnote"):
                blocks.append((p, b))
    for p, b in blocks:
        if b["type"] != "bibliography":
            continue
        es = bib_entries(b.get("text") or "", prev)
        for e in es:
            e.update(block_id=b["id"], pdf_page=p.get("pdf_page"),
                     printed_page=p.get("printed_page"), source="bibliography")
            e.pop("text", None)
            bibs.append(e)
        if es:
            prev = es[-1]
        elif not DASH.match(flat(b.get("text") or "")):
            prev = prev if (b.get("text") or "")[:1].islower() else None
    # known families: bibliography plus full footnote citations with initials
    known: dict[str, set] = collections.defaultdict(set)
    for e in bibs:
        known[fold(e["family"])].add(e.get("given") or "")
    notes = [(p, b) for p, b in blocks if b["type"] == "footnote"]
    for p, b in notes:
        for m in FULL_FN.finditer(flat(b.get("text") or "")):
            g = m.group("given")
            if "." in g:
                ff = fold(norm_family(m.group("fam")))
                if ff.split(" ")[-1] not in NOT_NAMES and len(ff) >= 3:
                    known[ff].add(g.strip())
    for p, b in notes:                          # pass 1: full references with given names
        for c in parse_footnote(b.get("text") or "", known, []):
            if c["form"] == "full" and c.get("title") and c.get("year"):
                known[fold(c["family"])].add(c.get("given") or "")
    fns: list[dict] = []
    last: list = []
    for p, b in notes:
        cs = parse_footnote(b.get("text") or "", known, last)
        for c in cs:
            c.update(block_id=b["id"], pdf_page=p.get("pdf_page"),
                     printed_page=p.get("printed_page"), source="footnote")
        if cs:
            last = [c for c in cs if c["form"] != "ibid"] or last
        fns.extend(cs)
    # book-local resolution: bare family -> bibliography given; short title / year -> entry
    by_fam: dict[str, list[dict]] = collections.defaultdict(list)
    for e in bibs:
        by_fam[fold(e["family"])].append(e)
    for c in fns:
        ents = by_fam.get(fold(c["family"]))
        if not ents:
            continue
        if not c.get("given"):
            gs = {first_initial(e.get("given")) for e in ents if e.get("given")}
            if len(gs) == 1:
                c["given"] = next(e.get("given") for e in ents if e.get("given"))
        ini = first_initial(c.get("given"))
        same = [e for e in ents if not ini or first_initial(e.get("given")) in ("", ini)]
        hit = None
        if c.get("title"):
            tk = key_words(c["title"])
            for e in same:
                ek = key_words(e["title"])
                n = min(len(tk), len(ek), 4)
                if n and tk[:n] == ek[:n]:
                    hit = e
                    break
        elif c.get("year"):
            ys = [e for e in same if e.get("year") == c["year"]]
            if len(ys) == 1:
                hit = ys[0]
        if hit:
            c["bib_title"] = hit["title"]
            c["year"] = c.get("year") or hit.get("year")
            if not c.get("given"):
                c["given"] = hit.get("given")
    for c in bibs + fns:
        c["title"] = clean_title(c.get("title"))
        c["bib_title"] = clean_title(c.get("bib_title"))
        g = (c.get("given") or "").split()
        while g and "." not in g[-1] and fold(g[-1]) in NOT_NAMES:
            g.pop()                                 # "Elm R. Matthew" -> "Elm R."
        c["given"] = " ".join(g) or None
    cites = []
    for c in bibs + fns:
        cites.append({k: c.get(k) for k in ("source", "form", "family", "given", "title",
                                              "bib_title", "year", "block_id", "pdf_page",
                                              "printed_page", "span", "surface")})
    return {"book": {"id": bk["id"], "work_id": bk.get("work_id"), "title": bk.get("title"),
                     "authors": bk.get("authors"), "author_ids": bk.get("author_ids"),
                     "year": bk.get("year"), "lang": bk.get("lang"),
                     "covers": bk.get("covers"), "source_file": bk.get("source_file")},
            "n_bib_blocks": sum(1 for _, b in blocks if b["type"] == "bibliography"),
            "n_footnotes": len(notes), "cites": cites}


def write_layer(res: dict, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    bid = res["book"]["id"]
    tmp = out / f".{bid}.jsonl.tmp"
    day = time.strftime("%Y-%m-%d")
    with tmp.open("w") as f:
        f.write(json.dumps({"layer": LAYER, "version": LAYER_VERSION, "book": res["book"],
                            "n_bib_blocks": res["n_bib_blocks"],
                            "n_footnotes": res["n_footnotes"], "header": True},
                           ensure_ascii=False) + "\n")
        for c in res["cites"]:
            v = {k: c[k] for k in ("source", "form", "family", "given", "title", "bib_title",
                                   "year", "pdf_page", "printed_page", "surface") if c.get(k) is not None}
            f.write(json.dumps({"layer": LAYER, "version": LAYER_VERSION,
                                "block_id": c["block_id"], "span": c["span"], "value": v,
                                "source": "rules:citations-1", "created_at": day,
                                "confidence": CONF.get(c["form"], 0.5)},
                               ensure_ascii=False) + "\n")
    os.replace(tmp, out / f"{bid}.jsonl")
    return len(res["cites"])


CONF = {"note_bib": 0.85, "fam_paren": 0.85, "fam_given": 0.9, "upper": 0.85, "given_fam": 0.85, "upper_only": 0.6, "ditto": 0.85,
        "full": 0.8, "initials": 0.7, "short": 0.7, "author_date": 0.75, "ibid": 0.6}


def _job(args):
    path, out = args
    try:
        res = extract_book(path)
        return res["book"]["id"], write_layer(res, Path(out)), None
    except Exception as e:                      # one bad book does not stop the run
        return Path(path).stem, 0, f"{type(e).__name__}: {e}"


def cmd_extract(a) -> None:
    files = sorted(Path(a.books).glob("*.json"))
    if a.limit:
        files = files[: a.limit]
    t0 = time.time()
    n = errs = 0
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        for bid, k, err in ex.map(_job, [(str(f), str(a.out)) for f in files], chunksize=4):
            n += k
            if err:
                errs += 1
                print(f"error {bid}: {err}", file=sys.stderr)
    print(f"extract: {len(files)} books, {n} citations, {errs} errors, {time.time() - t0:.0f} s")


# ------------------------------------------------------------------ graph

def read_layers(d: Path):
    for f in sorted(d.glob("*.jsonl")):
        with f.open() as fh:
            head = json.loads(fh.readline())
            rows = [json.loads(line) for line in fh]
        yield head, rows


def load_catalog(path: Path):
    """(people by folded family, works by person id with title words, book id -> work id)."""
    people: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    works: dict[str, list[tuple[str, list[str], str]]] = collections.defaultdict(list)
    book_work: dict[str, str] = {}
    if not path.exists():
        return people, works, book_work
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    for pid, fam, given, disp in c.execute("select person_id, family, given, display from people"):
        if fam:
            people[fold(fam)].append((pid, first_initial(given)))
    for wid, title, aids in c.execute("select work_id, title, author_ids from works"):
        for pid in json.loads(aids or "[]"):
            works[pid].append((wid, key_words(title or ""), title or ""))
    for bid, wid in c.execute("select f.book_id, p.work_id from files f join file_paths p using (sha256) "
                              "where p.work_id is not null order by p.primary_copy desc"):
        book_work.setdefault(bid, wid)
    c.close()
    return people, works, book_work


def link_person(people, family: str, ini: str) -> str | None:
    cands = people.get(fold(family)) or []
    if ini:
        cands = [c for c in cands if c[1] in ("", ini)]
    ids = {c[0] for c in cands}
    return next(iter(ids)) if len(ids) == 1 else None


def title_match(tk: list[str], wk: list[str]) -> bool:
    """Cited title words tk against catalog title words wk: the first min(4, both) words agree,
    and a one-word title ("Mark", "Matthew") only takes cited titles that add numbers or a series
    ("Matthew 21-28, Hermeneia"), not "Mark 4:10 and Marcan Epistemology"."""
    if not tk or not wk:
        return False
    n = min(len(tk), len(wk), 4)
    if tk[:n] != wk[:n]:
        return False
    if n == 1:
        longer = tk if len(tk) > 1 else wk
        return all(w in SERIES_WORDS for w in longer[1:])
    return True


def link_work(works, pid: str | None, title: str | None) -> str | None:
    if not pid or not title:
        return None
    tk = key_words(title)
    if not tk:
        return None
    best = None
    for wid, wk, _ in works.get(pid, []):
        if title_match(tk, wk):
            if best and best != wid:
                return None                    # two catalog works match: leave it unlinked
            best = wid
    return best


def chunk_map(index: Path, refs: Path):
    """book_id -> [(chunk_id, pdf_start, pdf_end)] and chunk_id -> (k1, k2) narrowest passage."""
    by_book: dict[str, list[tuple[int, int, int]]] = collections.defaultdict(list)
    passage: dict[int, tuple[int, int]] = {}
    if index.exists():
        c = sqlite3.connect(f"file:{index}?mode=ro", uri=True)
        for cid, bid, a, b in c.execute("select id, book_id, pdf_start, pdf_end from chunks"):
            if bid and a is not None:
                by_book[bid].append((cid, a, b if b is not None else a))
        c.close()
    if refs.exists():
        c = sqlite3.connect(f"file:{refs}?mode=ro", uri=True)
        for cid, k1, k2 in c.execute("select chunk_id, k1, k2 from passages order by k2 - k1 desc"):
            passage[cid] = (k1, k2)            # narrowest last wins
        c.close()
    for v in by_book.values():
        v.sort(key=lambda r: (r[1], r[0]))
    return by_book, passage


def chunk_texts(index: Path, ids: list[int]) -> dict[int, str]:
    if not ids or not index.exists():
        return {}
    c = sqlite3.connect(f"file:{index}?mode=ro", uri=True)
    out = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for cid, t in c.execute(f"select id, text from chunks where id in ({','.join('?' * len(part))})", part):
            out[cid] = re.sub(r"\s+", " ", t or "")
    c.close()
    return out


SCHEMA = """
create table meta(k text primary key, v text);
create table books(book_id text primary key, work_id text, title text, authors text, year int,
    lang text, n_cites int, n_footnotes int, n_bib_blocks int);
create table authors(author_id text primary key, family text, given text, display text,
    person_id text, n_cites int, n_books int);
create table works(work_id text primary key, author_id text, title text, year int,
    catalog_work_id text, n_cites int, n_books int);
create table cites(id integer primary key, book_id text, pdf_page int, printed_page text,
    block_id text, chunk_id int, k1 int, k2 int, source text, form text, author_id text,
    work_id text, year int, surface text, span_start int, span_end int, confidence real);
"""
INDEXES = """
create index cites_author on cites(author_id);
create index cites_work on cites(work_id);
create index cites_book on cites(book_id, pdf_page);
create index cites_k on cites(k1, k2);
create index works_catalog on works(catalog_work_id);
create index works_author on works(author_id);
create index authors_person on authors(person_id);
create index authors_family on authors(family);
"""


def cmd_build(a) -> None:
    t0 = time.time()
    people, cworks, book_work = load_catalog(Path(a.catalog))
    by_book, passage = chunk_map(Path(a.index), Path(a.refs))
    heads, allrows = [], []
    for head, rows in read_layers(Path(a.layers)):
        heads.append(head)
        allrows.append(rows)
    # corpus-wide initial shares per family (for bare family names)
    fam_ini: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for rows in allrows:
        for r in rows:
            v = r["value"]
            ini = first_initial(v.get("given"))
            if ini:
                fam_ini[fold(v["family"])][ini] += 1
    authors: dict[str, dict] = {}
    works: dict[str, dict] = {}
    titles_by_author: dict[str, list[tuple[list[str], str]]] = collections.defaultdict(list)
    cites = []
    for head, rows in zip(heads, allrows):
        bk = head["book"]
        bid = bk["id"]
        chunks = by_book.get(bid, [])
        need: dict[int, list] = collections.defaultdict(list)
        for r in rows:
            v = r["value"]
            fam = v["family"]
            ini = first_initial(v.get("given"))
            if not ini:
                cnt = fam_ini.get(fold(fam))
                if cnt:
                    top, n = cnt.most_common(1)[0]
                    if n >= MERGE_SHARE * sum(cnt.values()):
                        ini = top
            aid = author_key(fam, ini.upper() if ini else None)
            au = authors.setdefault(aid, {"family": fam, "givens": collections.Counter(),
                                          "n": 0, "books": set()})
            if v.get("given"):
                au["givens"][v["given"].strip()] += 1
            au["n"] += 1
            au["books"].add(bid)
            title = v.get("bib_title") or v.get("title")
            wid = _work_id(aid, title, v.get("year"), titles_by_author)
            if wid:
                w = works.setdefault(wid, {"author_id": aid, "titles": collections.Counter(), "bib": collections.Counter(),
                                           "years": collections.Counter(), "n": 0, "books": set()})
                if title:
                    w["titles"][title] += 1
                    if v.get("source") == "bibliography" or v.get("bib_title"):
                        w["bib"][title] += 1
                if v.get("year"):
                    w["years"][v["year"]] += 1
                w["n"] += 1
                w["books"].add(bid)
            pg = v.get("pdf_page")
            cand = [c for c in chunks if pg is not None and c[1] <= pg <= c[2]]
            row = {"book_id": bid, "pdf_page": pg, "printed_page": v.get("printed_page"),
                   "block_id": r["block_id"], "chunk_id": cand[0][0] if cand else None,
                   "source": v.get("source"), "form": v.get("form"), "author_id": aid,
                   "work_id": wid, "year": v.get("year"), "surface": (v.get("surface") or "")[:160],
                   "span": r.get("span") or [None, None], "confidence": r.get("confidence"),
                   "cand": [c[0] for c in cand]}
            if len(cand) > 1:
                need[id(row)] = cand
            cites.append(row)
        # several chunks on the page: the one whose text holds the surface
        multi = [r for r in cites[-len(rows):] if len(r["cand"]) > 1] if rows else []
        if multi:
            texts = chunk_texts(Path(a.index), sorted({c for r in multi for c in r["cand"]}))
            for r in multi:
                s = re.sub(r"\s+", " ", r["surface"])[:60]
                for cid in r["cand"]:
                    if s and s in texts.get(cid, ""):
                        r["chunk_id"] = cid
                        break
    # year-only works: join the one titled work of that author and year
    titled_year: dict[tuple[str, int], set] = collections.defaultdict(set)
    for wid, w in works.items():
        if w["titles"]:
            for y in w["years"]:
                titled_year[(w["author_id"], y)].add(wid)
    remap = {}
    for wid, w in works.items():
        if not w["titles"] and w["years"]:
            y = w["years"].most_common(1)[0][0]
            t = titled_year.get((w["author_id"], y))
            if t and len(t) == 1:
                remap[wid] = next(iter(t))
    for wid, tgt in remap.items():
        src = works.pop(wid)
        dst = works[tgt]
        dst["n"] += src["n"]
        dst["books"] |= src["books"]
    for r in cites:
        r["work_id"] = remap.get(r["work_id"], r["work_id"])
    tmp = Path(str(a.out) + ".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    for i, r in enumerate(cites):
        k = passage.get(r["chunk_id"]) if r["chunk_id"] is not None else None
        r["k"] = k
    con.executemany("insert into cites values (null,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(r["book_id"], r["pdf_page"], r["printed_page"], r["block_id"], r["chunk_id"],
                      r["k"][0] if r["k"] else None, r["k"][1] if r["k"] else None, r["source"],
                      r["form"], r["author_id"], r["work_id"], r["year"], r["surface"],
                      r["span"][0], r["span"][1], r["confidence"]) for r in cites])
    arows = []
    for aid, au in authors.items():
        given = au["givens"].most_common(1)[0][0] if au["givens"] else None
        ini = aid.split("|")[1]
        disp = f"{au['family']}, {given}" if given else au["family"]
        arows.append((aid, au["family"], given, disp, link_person(people, au["family"], ini),
                      au["n"], len(au["books"])))
    con.executemany("insert into authors values (?,?,?,?,?,?,?)", arows)
    pid_of = {r[0]: r[4] for r in arows}
    wrows = []
    for wid, w in works.items():
        title = display_title(w["bib"] or w["titles"])
        year = w["years"].most_common(1)[0][0] if w["years"] else None
        wrows.append((wid, w["author_id"], title, year,
                      link_work(cworks, pid_of.get(w["author_id"]), title), w["n"], len(w["books"])))
    con.executemany("insert into works values (?,?,?,?,?,?,?)", wrows)
    linked_w = {r[0] for r in wrows if r[4]}
    ncites = collections.Counter(r["book_id"] for r in cites)
    con.executemany("insert into books values (?,?,?,?,?,?,?,?,?)",
                    [(h["book"]["id"], h["book"].get("work_id") or book_work.get(h["book"]["id"]), h["book"].get("title"),
                      json.dumps(h["book"].get("authors") or [], ensure_ascii=False),
                      h["book"].get("year"), json.dumps(h["book"].get("lang") or []),
                      ncites[h["book"]["id"]], h["n_footnotes"], h["n_bib_blocks"]) for h in heads])
    meta = {"version": GRAPH_VERSION, "layer_version": LAYER_VERSION,
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "books": len(heads),
            "cites": len(cites), "authors": len(arows), "works": len(wrows),
            "authors_linked": sum(1 for r in arows if r[4]),
            "cites_to_library": sum(1 for r in cites if r["work_id"] in linked_w),
            "works_linked": sum(1 for r in wrows if r[4]),
            "cites_with_chunk": sum(1 for r in cites if r["chunk_id"] is not None),
            "cites_with_passage": sum(1 for r in cites if r["k"])}
    con.executemany("insert into meta values (?,?)", [(k, json.dumps(v)) for k, v in meta.items()])
    con.executescript(INDEXES)
    con.commit()
    con.execute("vacuum")
    con.close()
    os.replace(tmp, a.out)
    print(json.dumps(meta), f"{time.time() - t0:.0f} s")


def display_title(titles: collections.Counter) -> str | None:
    """The most frequent title form (ties: the longer), from bibliography forms first: short titles in
    notes (`Parables`) give way to the bibliography's form when there is one."""
    if not titles:
        return None
    return max(titles.items(), key=lambda kv: (kv[1], len(kv[0]) <= 160, len(kv[0])))[0]


def _work_id(aid: str, title: str | None, year, titles_by_author) -> str | None:
    """Work key: author + first content words of the title; a short title joins a longer one
    that starts with the same words. Without a title: author + year."""
    if title:
        tk = key_words(title)
        if tk:
            for words, wid in titles_by_author[aid]:
                n = min(len(words), len(tk), 4)
                if n >= min(2, len(tk), len(words)) and words[:n] == tk[:n]:
                    return wid
            wid = f"{aid}|{' '.join(tk[:4])}"
            titles_by_author[aid].append((tk, wid))
            return wid
    if year:
        return f"{aid}|@{year}"
    return None


# ------------------------------------------------------------------ queries (MCP, server)

def open_graph(path: Path | str | None = None) -> sqlite3.Connection:
    p = Path(path or os.environ.get("BIBLICA_CITATIONS") or GRAPH)
    if not p.exists():
        raise FileNotFoundError(f"no citation graph {p}; build it with `citations.py all`")
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def find_authors(con, q: str, limit: int = 5) -> list[dict]:
    """Authors matching `Quillard`, `E. Quillard`, `Quillard, Elm` or a catalog person id."""
    q = (q or "").strip()
    if q.startswith("p_"):
        rows = con.execute("select * from authors where person_id = ? order by n_cites desc", (q,)).fetchall()
        return [dict(r) for r in rows[:limit]]
    m = re.match(rf"^(?P<fam>[^,]+),\s*(?P<given>.+)$", q)
    if m:
        fam, given = m.group("fam"), m.group("given")
    else:
        parts = q.split()
        fam = parts[-1] if parts else q
        given = " ".join(parts[:-1]) or None
        if parts and len(parts) > 1 and parts[0].lower() in {"van", "von", "de", "di", "del", "du", "le"}:
            fam, given = q, None
    ff = fold(fam)
    rows = [dict(r) for r in con.execute(
        "select * from authors where lower(family) = ? or lower(family) like ? order by n_cites desc",
        (ff, f"% {ff}")).fetchall()]
    rows = [r for r in rows if fold(r["family"]) == ff or fold(r["family"]).endswith(" " + ff)]
    ini = first_initial(given)
    if ini:
        rows = [r for r in rows if r["author_id"].split("|")[1] in ("", ini)]
    return rows[:limit]


def _book_rows(con, ids):
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    return {r["book_id"]: dict(r) for r in con.execute(f"select * from books where book_id in ({ph})", list(ids))}


def _short_book(b: dict | None) -> dict | None:
    if not b:
        return None
    au = json.loads(b.get("authors") or "[]")
    return {"book_id": b["book_id"], "author": au[0] if au else None, "title": b.get("title"),
            "year": b.get("year")}


def who_cites(con, author: str | None = None, work_id: str | None = None,
              book: str | None = None, limit: int = 30) -> dict:
    """Books (with pages) that cite an author, a cited work, or a library book (by book_id or
    catalog work id). Grouped by citing book, most citations first."""
    where, args, target = [], [], {}
    if book:
        b = con.execute("select * from books where book_id = ? or work_id = ?", (book, book)).fetchone()
        wid = b["work_id"] if b else (book if book.startswith("w_") else None)
        if not wid:
            return {"error": f"unknown book {book!r}"}
        ws = [r["work_id"] for r in con.execute("select work_id from works where catalog_work_id = ?", (wid,))]
        target = {"catalog_work_id": wid, "book": _short_book(dict(b)) if b else None, "cited_as": len(ws)}
        if not ws:
            return {"target": target, "n_cites": 0, "citing_books": []}
        where.append(f"c.work_id in ({','.join('?' * len(ws))})")
        args += ws
    elif work_id:
        where.append("c.work_id = ?")
        args.append(work_id)
        w = con.execute("select * from works where work_id = ?", (work_id,)).fetchone()
        target = {"work": dict(w) if w else None}
    elif author:
        aus = find_authors(con, author)
        if not aus:
            return {"target": {"author": author}, "n_cites": 0, "citing_books": [],
                    "note": "no cited author by that name"}
        a0 = aus[0]
        target = {"author": {k: a0[k] for k in ("author_id", "display", "person_id", "n_cites", "n_books")},
                  "other_matches": [x["display"] for x in aus[1:]]}
        where.append("c.author_id = ?")
        args.append(a0["author_id"])
    else:
        return {"error": "give author, work_id or book"}
    rows = con.execute(f"select c.book_id, c.pdf_page, c.printed_page, c.chunk_id, c.work_id, c.source "
                       f"from cites c where {' and '.join(where)} order by c.book_id, c.pdf_page", args).fetchall()
    per: dict[str, dict] = {}
    for r in rows:
        g = per.setdefault(r["book_id"], {"n": 0, "pages": [], "pdf_pages": [], "chunk_ids": [],
                                          "works": collections.Counter()})
        g["n"] += 1
        pg = r["printed_page"] or (f"pdf {r['pdf_page']}" if r["pdf_page"] is not None else None)
        if pg and pg not in g["pages"] and len(g["pages"]) < 12:
            g["pages"].append(pg)
            g["pdf_pages"].append(r["pdf_page"])
        if r["chunk_id"] is not None and r["chunk_id"] not in g["chunk_ids"] and len(g["chunk_ids"]) < 5 and r["source"] == "footnote":
            g["chunk_ids"].append(r["chunk_id"])
        if r["work_id"]:
            g["works"][r["work_id"]] += 1
    bks = _book_rows(con, per)
    wt = _work_titles(con, {w for g in per.values() for w in g["works"]})
    out = []
    for bid, g in sorted(per.items(), key=lambda kv: -kv[1]["n"])[:limit]:
        out.append({**(_short_book(bks.get(bid)) or {"book_id": bid}), "n_cites": g["n"],
                    "pages": g["pages"], "pdf_pages": g["pdf_pages"], "chunk_ids": g["chunk_ids"],
                    "works": [wt.get(w, w) for w, _ in g["works"].most_common(3)]})
    return {"target": target, "n_cites": len(rows), "n_books": len(per), "citing_books": out}


def _work_titles(con, wids) -> dict:
    wids = [w for w in wids if w]
    if not wids:
        return {}
    out = {}
    for i in range(0, len(wids), 500):
        part = wids[i:i + 500]
        for r in con.execute(f"select w.work_id, w.title, w.year, a.display from works w join authors a "
                             f"on a.author_id = w.author_id where w.work_id in ({','.join('?' * len(part))})", part):
            out[r["work_id"]] = _wlabel(r)
    return out


def _wlabel(r) -> str:
    t = r["title"] or "(no title)"
    return f"{r['display']}, {t}" + (f" ({r['year']})" if r["year"] else "")


def book_cites(con, book: str, limit: int = 40) -> dict:
    """What a book cites: top works and top authors, with pages."""
    b = con.execute("select * from books where book_id = ? or work_id = ?", (book, book)).fetchone()
    if not b:
        return {"error": f"no citation data for book {book!r} (only book JSON sources are parsed)"}
    bid = b["book_id"]
    works = con.execute(
        "select c.work_id, w.title, w.year, w.catalog_work_id, a.display, count(*) n, "
        "group_concat(distinct coalesce(c.printed_page, 'pdf ' || c.pdf_page)) pages "
        "from cites c join works w on w.work_id = c.work_id join authors a on a.author_id = w.author_id "
        "where c.book_id = ? group by c.work_id order by n desc, w.title limit ?", (bid, limit)).fetchall()
    authors = con.execute(
        "select a.author_id, a.display, a.person_id, count(*) n from cites c join authors a "
        "on a.author_id = c.author_id where c.book_id = ? group by a.author_id order by n desc limit ?",
        (bid, limit)).fetchall()
    cat = _catalog_books(con, {r["catalog_work_id"] for r in works if r["catalog_work_id"]})
    return {"book": _short_book(dict(b)), "n_cites": b["n_cites"],
            "works": [{"work_id": r["work_id"], "label": _wlabel(r), "n": r["n"],
                       "pages": (r["pages"] or "").split(",")[:8],
                       "in_library": cat.get(r["catalog_work_id"])} for r in works],
            "authors": [{"author_id": r["author_id"], "display": r["display"], "n": r["n"],
                         "person_id": r["person_id"]} for r in authors]}


def _catalog_books(con, wids) -> dict:
    """catalog work id -> one library book_id of it (from the books table)."""
    wids = [w for w in wids if w]
    if not wids:
        return {}
    ph = ",".join("?" * len(wids))
    return {r["work_id"]: r["book_id"] for r in con.execute(
        f"select work_id, book_id from books where work_id in ({ph})", wids)}


def pericope_cites(con, k1: int, k2: int, limit: int = 25) -> dict:
    """Most-cited works and authors in passages commenting a verse range (keys as verse_index)."""
    rows = con.execute(
        "select c.work_id, w.title, w.year, w.catalog_work_id, a.display, count(*) n, "
        "count(distinct c.book_id) nb from cites c join works w on w.work_id = c.work_id "
        "join authors a on a.author_id = w.author_id where c.k1 <= ? and c.k2 >= ? "
        "and c.source = 'footnote' group by c.work_id order by nb desc, n desc limit ?",
        (k2, k1, limit)).fetchall()
    arows = con.execute(
        "select a.author_id, a.display, a.person_id, count(*) n, count(distinct c.book_id) nb "
        "from cites c join authors a on a.author_id = c.author_id where c.k1 <= ? and c.k2 >= ? "
        "and c.source = 'footnote' group by a.author_id order by nb desc, n desc limit ?",
        (k2, k1, limit)).fetchall()
    cat = _catalog_books(con, {r["catalog_work_id"] for r in rows if r["catalog_work_id"]})
    return {"works": [{"work_id": r["work_id"], "label": _wlabel(r), "n_cites": r["n"],
                       "n_books": r["nb"], "in_library": cat.get(r["catalog_work_id"])} for r in rows],
            "authors": [{"author_id": r["author_id"], "display": r["display"], "n_cites": r["n"],
                         "n_books": r["nb"], "person_id": r["person_id"]} for r in arows]}


def graph_info(con) -> dict:
    return {r["k"]: json.loads(r["v"]) for r in con.execute("select k, v from meta")}


# ------------------------------------------------------------------ hand-check sample

def cmd_sample(a) -> None:
    """Seeded sample of footnote and bibliography blocks with what was extracted, for a hand
    check (gold written next to it). Stratified by language; at most `per_book` blocks a book."""
    rng = random.Random(a.seed)
    layers = {f.stem: f for f in Path(a.layers).glob("*.jsonl")}
    by_lang = collections.defaultdict(list)
    for bid, f in layers.items():
        head = json.loads(f.open().readline())
        lang = (head["book"].get("lang") or ["?"])[0]
        if head["n_footnotes"] + head["n_bib_blocks"] >= 20:
            by_lang[lang].append(bid)
    want = {"en": a.n * 4 // 10, "it": a.n * 3 // 10, "fr": a.n // 10, "es": a.n // 20, "de": a.n // 20}
    want["?"] = a.n - sum(want.values())
    out = []
    for lang, k in want.items():
        bids = sorted(by_lang.get(lang, []))
        rng.shuffle(bids)
        bids = bids[: max(2, min(len(bids), k // a.per_book + 1))]
        got = 0
        for bid in bids:
            d = json.loads((Path(a.books) / f"{bid}.json").read_text())
            cites = collections.defaultdict(list)
            for line in list(layers[bid].open())[1:]:
                r = json.loads(line)
                cites[r["block_id"]].append(r["value"] | {"span": r["span"]})
            blocks = [(p, b) for p in d["pages"] for b in p["blocks"] if b["type"] in ("footnote", "bibliography")]
            pick = rng.sample(blocks, min(a.per_book, len(blocks), k - got))
            for p, b in pick:
                out.append({"book_id": bid, "lang": lang, "author": (d["book"].get("authors") or [""])[0],
                            "block_id": b["id"], "type": b["type"], "pdf_page": p["pdf_page"],
                            "text": flat(b.get("text") or ""),
                            "extracted": [{k: c.get(k) for k in ("form", "family", "given", "title", "bib_title", "year")}
                                          for c in cites.get(b["id"], [])]})
            got += len(pick)
            if got >= k:
                break
    Path(a.out).mkdir(parents=True, exist_ok=True)
    with (Path(a.out) / "sample.jsonl").open("w") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"sample: {len(out)} blocks from {len({r['book_id'] for r in out})} books -> {a.out}/sample.jsonl")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("extract", "all"):
        s = sub.add_parser(name)
        s.add_argument("--books", default=str(BOOKS))
        s.add_argument("--jobs", type=int, default=4)
        s.add_argument("--limit", type=int)
    for name in ("build", "all"):
        s = sub.choices[name] if name in sub.choices else sub.add_parser(name)
        s.add_argument("--index", default=str(INDEX))
        s.add_argument("--refs", default=str(REFS))
        s.add_argument("--catalog", default=str(CATALOG))
        s.add_argument("--out", default=str(GRAPH)) if name == "build" else None
    for s in (sub.choices["extract"], sub.choices["build"], sub.choices["all"]):
        s.add_argument("--layers", default=str(LAYER_DIR))
    sub.choices["all"].add_argument("--graph", dest="out", default=str(GRAPH))
    sub.choices["extract"].set_defaults(out=None)
    s = sub.add_parser("who-cites")
    s.add_argument("author")
    s = sub.add_parser("cites")
    s.add_argument("book")
    s = sub.add_parser("pericope")
    s.add_argument("ref")
    s = sub.add_parser("sample")
    s.add_argument("--n", type=int, default=120)
    s.add_argument("--seed", type=int, default=7)
    s.add_argument("--per-book", type=int, default=8)
    s.add_argument("--books", default=str(BOOKS))
    s.add_argument("--layers", default=str(LAYER_DIR))
    s.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "extract":
        a.out = a.layers
        cmd_extract(a)
    elif a.cmd == "build":
        cmd_build(a)
    elif a.cmd == "all":
        graph = a.out
        a.out = a.layers
        cmd_extract(a)
        a.out = graph
        cmd_build(a)
    elif a.cmd == "sample":
        cmd_sample(a)
    else:
        con = open_graph()
        if a.cmd == "who-cites":
            r = who_cites(con, author=a.author) if not re.fullmatch(r"[0-9a-f]{12}|w_\w+", a.author) \
                else who_cites(con, book=a.author)
        elif a.cmd == "cites":
            r = book_cites(con, a.book)
        else:
            import verse_index as VI
            from biblica_mcp import parse_range
            b, (c1, v1), (c2, v2), _ = parse_range(a.ref)
            r = pericope_cites(con, VI.key(b, c1, v1), VI.key(b, c2, v2))
        print(json.dumps(r, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
