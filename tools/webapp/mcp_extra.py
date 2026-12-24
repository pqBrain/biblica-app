"""The Biblica tools only the MCP server has (mcp_http.py, decision 0164): what the web app and
its chat can do beyond the seven library tools, for a client such as OpenMausBot.

    names, citations        biblica_mcp.py, as in the stdio server
    find_books              the catalog: which books, by author, title, series, language, year
    compare                 up to 4 books on one verse range (the web app's Compare tab)
    catholic_search, web_read   the chat's allowlisted Catholic web sources (providers/web.py)
    make_file, file_content     a PDF, Word, Excel, PowerPoint or HTML file (chat_files.py)

The web and file tools need the chat service (and follow the admin's web switch); without it
they are not listed. `make_file` writes one file under the chat's state folder, kept 7 days; its
link opens only behind the site's sign-in. `BIBLICA_MCP_FILES=0` leaves both file tools off.
Over MCP, `make_file` and the web tools are limited for all users together (FILES and WEB:
at once, a minute, an hour), and files to FILES_MAX_BYTES on disk (the web chat's own files
and lookups are not counted and have their own limits).
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque

from providers import tools as T
from providers import web as W

import chat_files as CF
import mcp_app as A
import libsearch as LS

MAX_BOOKS = 50
FILES_MAX_BYTES = 300_000_000


class Limit:
    """`at_once` calls running, `per_min` and `per_hour` started, for all users together."""

    def __init__(self, at_once: int, per_min: int, per_hour: int):
        self.per_min, self.per_hour = per_min, per_hour
        self.running = threading.BoundedSemaphore(at_once)
        self.started: deque = deque()
        self.lock = threading.Lock()

    def run(self, what: str, call) -> dict:
        if not self.running.acquire(timeout=20):
            return {"error": f"too many {what} at once: try again in a moment"}
        try:
            with self.lock:
                now = time.monotonic()
                while self.started and now - self.started[0] > 3600:
                    self.started.popleft()
                if len(self.started) >= self.per_hour or sum(now - t < 60 for t in self.started) >= self.per_min:
                    return {"error": f"too many {what} just now: try again later"}
                self.started.append(now)
            return call()
        finally:
            self.running.release()


FILES = Limit(2, 10, 60)
WEB = Limit(4, 30, 300)
CHAT_TOOLS = (*W.NAMES, CF.NAME, CF.READ_NAME)

def _str(d: str) -> dict:
    return {"type": "string", "description": d}


FIND_BOOKS = {
    "name": "find_books",
    "description": (
        "The library's catalog: which books it holds, before or instead of a passage search "
        "(\"what do you have by Marcus?\", \"Italian commentaries on Mark after 2000\"). Every "
        "filter is optional; words match without case or accents. author: family name. title: "
        "words of the title or series. lang: en, it, fr, de, es, la, vi. gospel: Matthew, Mark, "
        "Luke, John. genre: e.g. commentary, study, devotional, thesis. Returns `total`, up to "
        f"{MAX_BOOKS} books (book_id for read, cite, citations, compare; then offset for more) "
        "and the counts by language and gospel of all matches. With no filter: what the library "
        "holds."),
    "input_schema": {"type": "object", "properties": {
        "author": _str("family name"), "title": _str("words of the title or series"),
        "lang": _str("language code"), "gospel": _str("Matthew, Mark, Luke or John"),
        "genre": _str("kind of book"), "year_from": {"type": "integer"},
        "year_to": {"type": "integer"}, "offset": {"type": "integer", "minimum": 0}}},
}
COMPARE = {
    "name": "compare",
    "description": (
        "Set 1 to 4 books side by side on one verse or verse range: for each, the passages that "
        "cite or comment it (at most `per_book`, in reading order, cut to the start; read(chunk_id) "
        "gives a passage whole). books: book_id values from find_books, search or passage_map."),
    "input_schema": {"type": "object", "properties": {
        "ref": _str("e.g. \"Mk 4,35-41\""),
        "books": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4},
        "per_book": {"type": "integer", "minimum": 1, "maximum": 6}},
        "required": ["ref", "books"]},
}
# what the chat's descriptions say about its own page does not hold for another client
FILE_DESCRIPTION = (
    "Make a file the user can download, when they ask for a document, a handout, a table or "
    "slides: format pdf, docx (Word), xlsx (Excel), pptx (PowerPoint) or html. Write the whole "
    "content in `content` as markdown (# headings, - lists, > quotes, | pipe | tables |, links; a "
    "line with only --- starts a new slide), with the citations and their page links. Returns "
    "{url, name}: give the user the link as [name](url). The file is kept 7 days. To change one, "
    "read it with file_content, then call make_file with the whole new content and `replaces` = "
    "its file id.")


# added to the server instructions: how the web app's chat behaves, for another client
GUIDE = """

This chat can show book pages: asked to see a page or the PDF, call show_page for the best
passage (list others as links); never say you cannot show files.
Also: find_books (catalog), compare, citations, names. Read
Scripture in the Catholic tradition (Dei Verbum), present other views fairly, and keep library,
Church web source and general knowledge apart."""

def specs(service: bool) -> list[dict]:
    """The extra tools, in a fixed order; `service`: the chat service is running."""
    base = {t["name"]: t for t in T.spec()["tools"]}
    out = [base["names"], base["citations"], FIND_BOOKS, COMPARE]
    if service:
        out += W.SPEC
        if os.environ.get("BIBLICA_MCP_FILES", "1") != "0":
            out += [{**CF.SPEC, "description": FILE_DESCRIPTION}, CF.READ_SPEC]
    return out + A.specs()


def make_file(files, args: dict) -> dict:
    """`files.make` within the MCP limits."""
    def make() -> dict:
        if files.used("mcp") >= FILES_MAX_BYTES:
            return {"error": "the space for files is full: files are removed after 7 days"}
        return files.make(args, via="mcp")
    return FILES.run("files", make)

def run(name: str, args: dict, M, app, service, library, base: str | None, skip) -> dict:
    """One extra tool call (validated). `library(name, args)` runs one of the seven."""
    if name == "names":
        return M.tool_names(**args)
    if name == "citations":
        return M.tool_citations(**args)
    if name == "find_books":
        return find_books(M, args, skip)
    if name == "compare":
        q = {"ref": args["ref"], "books": ",".join(args["books"]), "per_book": str(args.get("per_book") or 3)}
        out = app.compare(q)
        for bk in out.get("books") or []:
            bk.pop("path", None)
            bk.pop("source", None)
            b = M.books().get(bk.get("book_id"))
            for p in bk.get("passages") or []:
                if b is not None:
                    p["cite"] = M.short_cite(b, p.get("printed_page"), p.get("pdf_page"))
        return out
    if name in CHAT_TOOLS:
        if name == CF.NAME:
            out = make_file(service.files, args)
        elif name in W.NAMES:
            out = WEB.run("web lookups", lambda: service.tool({"tool": name, "arguments": args}))
        else:
            out = service.tool({"tool": name, "arguments": args})
        if name == CF.NAME and base and str(out.get("url") or "").startswith("/"):
            out = {**out, "url": base + out["url"]}
        return out
    return library(name, args)


def find_books(M, args: dict, skip) -> dict:
    """`skip(meta)`: the open Bible texts, which are not catalog books."""
    fold = lambda s: LS.fold(str(s or ""))  # noqa: E731
    author, title = fold(args.get("author")), fold(args.get("title")).split()
    lang, gospel, genre = (fold(args.get(k)) for k in ("lang", "gospel", "genre"))
    lo, hi, found = args.get("year_from"), args.get("year_to"), []
    for b in M.books().values():
        m = b.meta
        if skip(m):
            continue
        year = str(m.get("year") or "")[:4]
        year = int(year) if year.isdigit() else None
        if (lo is not None and (year is None or year < lo)) or (hi is not None and (year is None or year > hi)):
            continue
        names = fold("; ".join(b.authors))
        if author and author not in names:
            continue
        head = fold(f"{m.get('title')} {m.get('subtitle') or ''} {m.get('series') or ''}")
        if not all(w in head for w in title):
            continue
        if lang and lang != fold(m.get("lang")):
            continue
        if gospel and gospel not in [fold(g) for g in m.get("gospel") or []]:
            continue
        if genre and not any(genre in fold(g) for g in m.get("genre") or []):
            continue
        found.append((names, year or 0, fold(m.get("title")), b))
    found.sort(key=lambda x: x[:3])
    langs, gospels = {}, {}
    for *_, b in found:
        langs[b.meta.get("lang") or "?"] = langs.get(b.meta.get("lang") or "?", 0) + 1
        for g in b.meta.get("gospel") or []:
            gospels[g] = gospels.get(g, 0) + 1
    start = max(0, int(args.get("offset") or 0))
    books = []
    for *_, b in found[start:start + MAX_BOOKS]:
        row = {k: v for k, v in b.brief().items() if k != "path" and k != "source" and v not in (None, "")}
        if b.meta.get("series"):
            row["series"] = b.meta["series"]
        books.append(row)
    return {"total": len(found), "offset": start, "books": books, "langs": langs, "gospels": gospels}
