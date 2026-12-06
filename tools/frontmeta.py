"""Front matter fields for the app (P6.0e, decision 0027): `genre`, `covers`, `translation_of`.

Pure functions over catalog values (title, subtitle, series, authors, work kind, covers_range,
links); tools/corpus/library.py calls them per file and writes low-confidence values to the review
file. No book text is read.

genre (a list; a book can have several), values from decision 0027:

    exegetical, patristic, translator's handbook, background, homiletic, devotional
    + study and thesis (P5.14, decision 0103: by folder when no rule matches, FOLDER_GENRE)
    + "bible text" for open Bible texts (SBLGNT, Vulgate, KJV …; a default chosen here)

Each rule is a regex on one field (title + subtitle, series, authors) with a confidence. A
book's confidence is the lowest of the rules that chose its genres; `exegetical` with no rule
at all (a book about a Gospel whose title says nothing) is `low` and goes to review.

covers: OSIS ranges parsed from the catalog `covers_range` (which comes from the file name):
`1–7` -> `Matt.1-Matt.7`, `8,27-16,20` -> `Mark.8.27-Mark.16.20`, `ch 11–28`, `Mt 1–7`,
`Matthew 5,3-7,27 and Luke 6,20-49` (two ranges). A range that is not chapters (homily
numbers, `Libri X-XII`) or goes past the last chapter is not parsed: `covers` stays absent and
the raw text goes to review. Absent `covers` means the whole Gospel(s) in `gospel` (not
checked); a volume without a range goes to review.

translation_of: the catalog edition link (`editions.translation_of`, high), else a
`work_links` `possible_translation` pair (same first author, same Gospel, other language;
low): the later edition (on a tie the one not in English) is taken as the translation.
"""
from __future__ import annotations

import re
import unicodedata

GENRES = ["exegetical", "patristic", "translator's handbook", "background", "homiletic",
          "devotional", "study", "thesis", "bible text"]
# P5.14 (decision 0103): a book in one of these folders that no title or series rule places
# takes the folder's genre (a monograph is a study, not a commentary). Rules still win, so a
# commentary filed among the studies stays exegetical.
FOLDER_GENRE = {"02.Matteo-Saggi": "study", "02a. Thesis": "thesis", "01a. Matteo-Spirituale": "devotional"}
ALIASES = {"fathers": "patristic", "father": "patristic", "patristics": "patristic",
           "translator": "translator's handbook", "translators": "translator's handbook",
           "handbook": "translator's handbook", "translator's": "translator's handbook",
           "translators handbook": "translator's handbook", "exegesis": "exegetical",
           "homily": "homiletic", "preaching": "homiletic", "bible": "bible text",
           "studies": "study", "monograph": "study", "monographs": "study", "saggi": "study",
           "theses": "thesis", "dissertation": "thesis", "dissertations": "thesis", "tesi": "thesis"}
RANK = {"high": 3, "medium": 2, "low": 1}


def fold(s: str | None) -> str:
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower().replace("’", "'")


def genre_value(name: str) -> str | None:
    """A user's genre word -> the stored value (`Fathers` -> patristic), None if unknown."""
    k = fold(name).strip()
    if k in GENRES:
        return k
    if not k:
        return None
    return ALIASES.get(k) or next((g for g in GENRES if g.startswith(k)), None)


# (genre, field, regex on the folded field, confidence, reason)
# fields: "title" (title + subtitle + volume title), "series", "author", "kind" (work kind)
RULES: list[tuple[str, str, str, str, str]] = [
    # patristic
    ("patristic", "kind", r"^ancient_text$", "high", "catalog work kind ancient_text"),
    ("patristic", "series", r"testi patristici|post-nicene fathers|commentata dai padri|"
     r"ancient christian commentary", "high", "patristic series"),
    ("patristic", "author", r"\b(origen|origene|chrysostom|crisostomo|jerome|girolamo|hilary of|"
     r"ilario|chromatius|cromazio|augustine of hippo|ambrose|bede|ephrem|cyril of|theophylact)\b",
     "high", "Church Father as author"),
    ("patristic", "author", r"\bthomas aquinas\b", "medium", "medieval author (Aquinas)"),
    ("patristic", "title", r"\b(padri|fathers|patristic|catena)\b|incomplete commentary on matthew",
     "high", "patristic title"),
    # translator's handbook
    ("translator's handbook", "title", r"translator|\bhandbook on the (greek|gospel)|"
     r"exegetical summary|word studies|greek new testament for the english reader|"
     r"analisi (filologica|linguistica)|testo greco, neovolgata", "high", "handbook title"),
    ("translator's handbook", "series", r"baylor handbook|exegetical guide to the greek",
     "high", "Greek-text handbook series"),
    ("translator's handbook", "title", r"\btextual commentary|greek manuscripts", "medium",
     "text-critical reference"),
    # background
    ("background", "title", r"background|talmud|hebraica|rabbinic|judaic|hellenistic commentary|"
     r"texte zum|social science|socio-?political|sociopolitica|pseudepigrapha|qumran",
     "high", "background title"),
    ("background", "series", r"backgrounds commentary|texte zum", "high", "background series"),
    # homiletic
    ("homiletic", "title", r"preach|homil|omeli|\bsermons\b|sermon bible|communicator's commentary|"
     r"feasting on the gospels|exalting jesus|\bexpository\b|pastoral", "high", "homiletic title"),
    ("homiletic", "series", r"teaching and preaching|teach the text|macarthur new testament", "medium",
     "series for preachers and teachers"),
    ("homiletic", "title", r"macarthur new testament", "medium", "expository sermon series"),
    # devotional
    ("devotional", "title", r"spiritual|spirituale|meditation|meditazion|devotion|for everyone|"
     r"life application|bible stud|reflective|catechesi|catechetical|catechumenal|navarre|"
     r"thru the bible|life-study|\bbe loyal\b|lectio divina|esegetico-spirituale|quiz",
     "high", "devotional title"),
    ("devotional", "series", r"spiritual commentar|catechesi|bible trivia", "high", "devotional series"),
    ("devotional", "author", r"\bbarclay\b", "medium", "Daily Study Bible author"),
    # exegetical (also alongside another genre when the title says it)
    ("exegetical", "title", r"exeget|esege|greek text|critical|commentary on the greek|"
     r"analisi|theological exposition|commento esegetico", "high", "exegetical title"),
    ("exegetical", "series", r"word biblical|hermeneia|anchor bible|international critical|"
     r"new international commentary|baker exegetical|zondervan exegetical|sacra pagina|pillar|"
     r"new testament library|new american commentary|cambridge|interpreter's bible|"
     r"expositor's|catholic commentary|jerome biblical|paideia|smyth|concordia|ivp|"
     r"critical and exegetical|textes et commentaires|lectio divina|oxford bible|"
     r"cornerstone|niv application|collegeville|wiley blackwell|believers church|"
     r"commentary on the new testament|epworth|pelican|penguin|church commentary|weiss|"
     r"brazos|holman|college press|westminster|layman's|beacon|st. andrew|"
     r"commentario biblico|readings, a new|analyzed bible|ecs study|bible study textbook",
     "high", "commentary series"),
    ("exegetical", "title", r"comment|commento|commentar|comentario|kommentar|exposition|notes on|"
     r"explanatory notes|introduzione, traduzione|introduction and|with introduction",
     "medium", "commentary title"),
]

GOSPEL_TITLE = re.compile(r"\b(matth?ew|mark|matteo|marco|matthieu|marc|mateo|marcos|matthaus|"
                          r"markus|gospel|vangelo|evangile|evangelio|evangelo|mt|mc|mk)\b")
EXCLUSIVE_EXEGETICAL = re.compile(r"exeget|esege|greek text|critical|commentary on the greek")


def classify_genre(*, title: str | None = None, subtitle: str | None = None,
                   volume_title: str | None = None, series: str | None = None,
                   authors: list[str] | None = None, work_kind: str | None = None,
                   source_kind: str | None = None, folder: str | None = None) -> tuple[list[str], str, list[str]]:
    """(genres in GENRES order, confidence high|medium|low, reasons)."""
    if source_kind == "bible_text" or work_kind == "bible_text":
        return ["bible text"], "high", ["Bible text"]
    if source_kind == "patristic":
        return ["patristic"], "high", ["open source kind patristic"]
    fields = {"title": fold(" ".join(x for x in (title, subtitle, volume_title) if x)),
              "series": fold(series), "author": fold("; ".join(authors or [])),
              "kind": fold(work_kind)}
    hits: dict[str, tuple[str, str]] = {}
    for g, f, rx, conf, why in RULES:
        if fields[f] and re.search(rx, fields[f]):
            if g not in hits or RANK[conf] > RANK[hits[g][0]]:
                hits[g] = (conf, why)
    if source_kind == "pd_commentary" and not hits:
        hits["exegetical"] = ("medium", "public-domain commentary")
    if work_kind == "compilation":
        return ["exegetical"], "low", ["compilation (lists, notes): genre unclear"]
    others = [g for g in hits if g != "exegetical"]
    if others and "exegetical" in hits and not EXCLUSIVE_EXEGETICAL.search(fields["title"]):
        # a series or a generic "commentary" word does not add exegetical to e.g. a background
        # commentary or a homily; an explicit exegetical title does
        if hits["exegetical"][1] != "exegetical title":
            del hits["exegetical"]
    if not hits and folder in FOLDER_GENRE:
        return [FOLDER_GENRE[folder]], "medium", [f"folder {folder} (no title rule)"]
    if not hits:
        if GOSPEL_TITLE.search(fields["title"]):
            return ["exegetical"], "medium", ["default: title names a Gospel, no other rule"]
        return ["exegetical"], "low", ["no rule matched (default)"]
    genres = [g for g in GENRES if g in hits]
    conf = min((hits[g][0] for g in genres), key=lambda c: RANK[c])
    return genres, conf, [f"{g}: {hits[g][1]}" for g in genres]


# ---------------------------------------------------------------- covers

OSIS = {"Matthew": "Matt", "Mark": "Mark", "Luke": "Luke", "John": "John"}
LAST_CHAPTER = {"Matt": 28, "Mark": 16, "Luke": 24, "John": 21}
BOOK_WORDS = [
    (r"mt|matt?h?|matthew|matteo|matthieu|mateo|matthaus", "Matt"),
    (r"mc|mk|mar|mark|marco|marc|marcos|markus", "Mark"),
    (r"lc|lk|luke|luca|luc|lucas|lukas", "Luke"),
    (r"gv|jn|john|giovanni|jean|juan|johannes", "John"),
]
DASH = "[-–—]"
SEG_RE = re.compile(
    r"^(?:(?P<book>[a-z]+)\.?\s+)?"
    rf"(?P<c1>\d+)(?:,(?P<v1>\d+)(?:\.\d+)*)?\s*{DASH}\s*(?P<c2>\d+)(?:,(?P<v2>\d+))?$")


def book_code(word: str | None) -> str | None:
    if not word:
        return None
    w = fold(word)
    for rx, code in BOOK_WORDS:
        if re.fullmatch(rx, w):
            return code
    return None


NOT_CHAPTERS = re.compile(r"homil|omeli|\blibri\b|\btrattati\b|\bsermons\b|\bpredich")


def parse_covers(text: str | None, gospels: list[str] | None,
                 title: str | None = None) -> tuple[list[str] | None, str]:
    """(OSIS ranges, why) from a catalog `covers_range`; None when it cannot be read as
    chapters of a Gospel. A title about homilies or books (`Omelie … 1 (1–25)`) means the
    numbers are not chapters."""
    if not text or not text.strip():
        return None, "no range"
    if NOT_CHAPTERS.search(fold(title)) or NOT_CHAPTERS.search(fold(text)):
        return None, f"numbers are not chapters (homilies or books): {text!r}"
    default = [OSIS[g] for g in gospels or [] if g in OSIS]
    out = []
    for seg in re.split(r"\s+(?:and|e|et|y|und)\s+|;\s*", text.strip()):
        m = SEG_RE.match(re.sub(r"^(?:ch|chs|chapters?|capp?)\.?\s+", "", fold(seg).strip()))
        if not m:
            return None, f"not a chapter range: {text!r}"
        book = book_code(m["book"]) if m["book"] else None
        if m["book"] and not book:
            return None, f"unknown book word {m['book']!r} in {text!r}"
        if not book:
            if len(default) != 1:
                return None, f"range {text!r} but gospel is {gospels!r}"
            book = default[0]
        c1, c2 = int(m["c1"]), int(m["c2"])
        v1, v2 = m["v1"], m["v2"]
        if v1 and not v2:
            # `1,1.2-15`: start has a verse, end has none -> a verse in the same chapter
            c2, v2 = c1, m["c2"]
        if not (1 <= c1 <= c2 <= LAST_CHAPTER[book]):
            return None, f"chapters {c1}-{c2} outside {book} 1-{LAST_CHAPTER[book]}: {text!r}"
        a = f"{book}.{c1}" + (f".{v1}" if v1 else "")
        b = f"{book}.{c2}" + (f".{v2}" if v2 else "")
        out.append(f"{a}-{b}")
    return out, "parsed"


def covers_chapters(covers: list[str] | None, osis: str, chapter: int, verse: int | None = None) -> bool:
    """Does a `covers` list include osis chapter[:verse]? None/empty covers = the whole book
    (`gospel` decides). A chapter alone matches any range that touches it."""
    if not covers:
        return True
    for r in covers:
        a, _, b = r.partition("-")
        pa, pb = a.split("."), (b or a).split(".")
        if pa[0] != osis:
            continue
        s = (int(pa[1]), int(pa[2]) if len(pa) > 2 else 0)
        e = (int(pb[1]), int(pb[2]) if len(pb) > 2 else 999)
        if verse is None:
            if s[0] <= chapter <= e[0]:
                return True
        elif s <= (chapter, verse) <= e:
            return True
    return False
