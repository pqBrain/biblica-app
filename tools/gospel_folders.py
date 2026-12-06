#!/usr/bin/env python3
"""P5.9: the one map from a book folder to the Gospel its commentaries cover.

Every tool that needs "which Gospel is this folder" reads it here (pipeline `cover`, book JSON
`covers`, catalog `gospels_covered`, verse placement, OCR route, Claude OCR order, the web
server's PDF view, add_books and book_folders). A new Gospel folder is one line in FOLDERS.

The folder names are the ones of the ledger: each is a folder (or a link, see
tools/corpus/book_folders.py) at the repository root. ONEDRIVE gives where each lives in the
owner's synced OneDrive, relative to the OneDrive root. Standard library only; the PC app ships
this file (it sits at the top of tools/).
"""
from __future__ import annotations

import re
import unicodedata

# folder -> OSIS book (the order is the processing order: Mark first, as in P5)
FOLDERS: dict[str, str] = {
    "Commentari - Marco": "Mark",
    "01.Matteo-Commentari": "Matt",
    "Commentari - Luca": "Luke",
    "Commentari - Giovanni": "John",
    # P5.14 (decision 0103): studies, devotional books and theses on Matthew (genre by folder,
    # tools/frontmeta.py FOLDER_GENRE)
    "02.Matteo-Saggi": "Matt",
    "01a. Matteo-Spirituale": "Matt",
    "02a. Thesis": "Matt",
}
# OSIS book -> the English name used in front matter `gospel` and the search filters
NAME: dict[str, str] = {"Matt": "Matthew", "Mark": "Mark", "Luke": "Luke", "John": "John"}
# canonical order of the Gospels (front matter lists, filter menus)
ORDER: tuple[str, ...] = ("Matthew", "Mark", "Luke", "John")
# where each folder lives in the owner's OneDrive (relative to the OneDrive root)
ONEDRIVE: dict[str, str] = {
    "Commentari - Marco": "BIBLICA/04. Commentari - Vangeli/Commentari - Marco",
    "01.Matteo-Commentari": "BIBLICA/00. MATTEO/01.Matteo-Commentari",
    "Commentari - Luca": "BIBLICA/04. Commentari - Vangeli/Commentari - Luca",
    "Commentari - Giovanni": "BIBLICA/04. Commentari - Vangeli/Commentari - Giovanni",
    "02.Matteo-Saggi": "BIBLICA/00. MATTEO/02.Matteo-Saggi",
    "01a. Matteo-Spirituale": "BIBLICA/00. MATTEO/01a. Matteo-Spirituale",
    "02a. Thesis": "BIBLICA/00. MATTEO/02a. Thesis",
    "04. Commentari - Vangeli": "BIBLICA/04. Commentari - Vangeli",
    "Gospels - Catholic": "BIBLICA/04. Commentari - Vangeli/Gospels - Catholic",
    "Tieng Viet": "BIBLICA/04. Commentari - Vangeli/Tiếng Việt",
    "Serie - Vangeli": "BIBLICA/03. Commentari",
}

# P5.12 (decision 0098): folders that hold commentaries on several Gospels. A file's Gospel
# comes from its file name (the Gospels it names, canonical order); a name that names none
# ("The Gospels", "I quattro vangeli", "Synoptic") covers all four, or the three Synoptics.
# Only the top level of each is read, like any book folder: the 04 root link shows only its
# loose files (its Mark, Luke and John sub-folders are their own folders above).
MULTI: tuple[str, ...] = ("04. Commentari - Vangeli", "Gospels - Catholic", "Tieng Viet", "Serie - Vangeli")
# folders whose entries are links to single files spread over sub-folders of the OneDrive folder
# in ONEDRIVE (the Gospel volumes of the commentary series): data/series-gospel-volumes.csv,
# made by `tools/corpus/book_folders.py curate`. The OneDrive map matches them by file name.
CURATED: dict[str, str] = {"Serie - Vangeli": "data/series-gospel-volumes.csv"}
# every book folder, single-Gospel first (what add_books, triage and the PDF view read)
ALL: tuple[str, ...] = (*FOLDERS, *MULTI)

# Gospel names in file names (folded: lower case, no accents). Vietnamese per UBKT 2025 and
# older spellings (Matthêu, Mátthêu, Marcô, Máccô, Luca, Gioan).
_NAMED = {
    "Matt": r"\b(matthew|matteo|matthieu|mateo|matthaus|matthaeus|mattheu|matheu|mt|mat)\b",
    "Mark": r"\b(mark|marco|marc|marcos|markus|marcu|macco|mk)\b",
    "Luke": r"\b(luke|luca|luc|lucas|lukas|lk)\b",
    "John": r"\b(john|giovanni|jean|juan|johannes|gioan|jn)\b",
}
# names that look like a Gospel but are not one (a person named Matteo or Giovanni, the
# Johannine letters, Revelation, John Chrysostom, Matthew Henry)
_NOT = (r"\b(john|giovanni) (chrysostom|crisostomo)\b", r"\bmatthew henry\b", r"\bjohn (wesley|wesleys|gill|gills|calvin|calvins|henry)\b",
        r"\b(1|2|3|i|ii|iii)[ ,&-]*(1|2|3|i|ii|iii)?[ ,&-]*(and )?(3 )?(john|jn|giovanni)\b",
        r"\b(lettere?|letters?|epistles?) (of |di )?(john|giovanni)\b",
        r"\b(revelation|apocalypse|apocalisse) of john\b",
        r"\bmatteo (crimella|fossati)\b", r"\b(giovanni claudio|renzo infante|giacomo perego)\b",
        r"\bmarco (nobile|zappella|rossetti)\b", r"\bluca mazzinghi\b")
_SYNOPTIC = r"\b(synoptic|sinottic|synoptique|synoptiker)"


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in s if not unicodedata.combining(c)).lower().replace("_", " ")


def named_gospels(text: str | None) -> list[str]:
    """OSIS books of the Gospels a title or file name names, canonical order."""
    f = _fold(text or "")
    f = re.sub(r"\b(gospel|vangelo|evangile) (and|e|et) (the )?(epistles?|letters?|lettere) (of|di|de) (john|giovanni|jean)\b",
               "gospel of john", f)
    for rx in _NOT:
        f = re.sub(rx, " ", f)
    order = ("Matt", "Mark", "Luke", "John")
    out = {b for b in order if re.search(_NAMED[b], f)}
    # a range ("Matthew-Luke", "Matthew to Acts", "Matthew - John") covers the Gospels between
    alt = "|".join(f"(?P<{b}>{_NAMED[b][3:-3]})" for b in order)
    for m in re.finditer(rf"\b(?:{alt})\b\s*(?:-|to|a|bis)\s*\b(?:(?P<end>{'|'.join(_NAMED[b][3:-3] for b in order)}|acts|atti|actes|apg))\b", f):
        first = next(b for b in order if m.group(b))
        end = m.group("end")
        # "Luke-Acts" is Luke's two volumes; "Matthew to Acts" runs through every Gospel
        last = (first if first == "Luke" else "John") if end in ("acts", "atti", "actes", "apg") else next(
            b for b in order if re.fullmatch(_NAMED[b][3:-3], end))
        i, j = order.index(first), order.index(last)
        if i <= j:
            out.update(order[i:j + 1])
    return [b for b in order if b in out]


def folder_of(path: str | None) -> str:
    """The book folder of a repo-relative path ("Commentari - Luca/Bovon, F., ….pdf")."""
    return (path or "").replace("\\", "/").split("/", 1)[0]


def _file_of(path: str | None) -> str:
    p = (path or "").replace("\\", "/")
    return p.split("/", 1)[1] if "/" in p else ""


def osis_of(folder_or_path: str | None) -> str | None:
    """OSIS book ("Luke") of a folder or a path inside one; None for an unknown folder. In a
    multi-Gospel folder (MULTI) the file name decides: the one Gospel it names, else None (a
    book on several Gospels has no single context book)."""
    folder = folder_of(folder_or_path)
    if folder in MULTI:
        named = named_gospels(_file_of(folder_or_path))
        return named[0] if len(named) == 1 else None
    return FOLDERS.get(folder)


def osis_list(folder_or_path: str | None) -> list[str]:
    """Every OSIS Gospel a book covers by its folder (and, in a MULTI folder, its file name):
    one for a Gospel folder; in a MULTI folder the Gospels named, else the three Synoptics
    ("Synoptic") or all four; [] for an unknown folder or a MULTI folder without a file."""
    folder = folder_of(folder_or_path)
    if folder in MULTI:
        fn = _file_of(folder_or_path)
        if not fn:
            return []
        named = named_gospels(fn)
        if named:
            return named
        if re.search(_SYNOPTIC, _fold(fn)):
            return ["Matt", "Mark", "Luke"]
        return ["Matt", "Mark", "Luke", "John"]
    b = FOLDERS.get(folder)
    return [b] if b else []


def gospel_of(folder_or_path: str | None) -> str | None:
    """English Gospel name ("Matthew") of a folder or a path inside one; None when unknown
    (or a multi-Gospel book)."""
    b = osis_of(folder_or_path)
    return NAME[b] if b else None


def gospels_of(folder_or_path: str | None) -> list[str]:
    """English names of osis_list (front matter `gospel`)."""
    return [NAME[b] for b in osis_list(folder_or_path)]
