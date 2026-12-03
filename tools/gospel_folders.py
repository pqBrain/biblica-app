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

# folder -> OSIS book (the order is the processing order: Mark first, as in P5)
FOLDERS: dict[str, str] = {
    "Commentari - Marco": "Mark",
    "01.Matteo-Commentari": "Matt",
    "Commentari - Luca": "Luke",
    "Commentari - Giovanni": "John",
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
}


def folder_of(path: str | None) -> str:
    """The book folder of a repo-relative path ("Commentari - Luca/Bovon, F., ….pdf")."""
    return (path or "").replace("\\", "/").split("/", 1)[0]


def osis_of(folder_or_path: str | None) -> str | None:
    """OSIS book ("Luke") of a folder or a path inside one; None for an unknown folder."""
    return FOLDERS.get(folder_of(folder_or_path))


def gospel_of(folder_or_path: str | None) -> str | None:
    """English Gospel name ("Matthew") of a folder or a path inside one; None when unknown."""
    b = osis_of(folder_or_path)
    return NAME[b] if b else None
