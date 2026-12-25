"""Files Biblica AI makes for a user (P8.9): PDF, Word, Excel, PowerPoint or HTML from content the
model writes (filemaker.py does the formats). Each file is kept under the chat's private state
folder, in a folder named by a random id, for KEEP_S; the link the model gives the user is
GET /api/chat/file?id=<id>, served as a download (never shown inline, so an HTML file cannot run
on the app's origin). Ids are 22 random URL-safe characters: only the user the answer went to
knows one."""
from __future__ import annotations

import json
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

import filemaker as FM

KEEP_S = 7 * 86400
PRUNE_EVERY_S = 3600
MAX_TITLE = 200
ID_RX = re.compile(r"[A-Za-z0-9_-]{22}")
NAME = "make_file"
READ_NAME = "file_content"            # P8.9b: the content of a file made before, to change it
SPEC = {
    "name": NAME,
    "description": (
        "Make a file the user can download, when the user asks for a document, a handout, a "
        "table, slides or a page: format pdf, docx (Word), xlsx (Excel), pptx (PowerPoint) or html. "
        "Write the whole content in `content` as markdown: # headings, paragraphs, - lists, "
        "> quotes, | pipe | tables |, **bold**, *italic*, links; a line with only --- starts a "
        "new slide (pptx) or page (pdf, docx). For xlsx put the data in pipe tables (one sheet "
        "per table, named by the heading above it). Keep the library's citation links "
        "[Author, Title, page](biblica:...) in the content: the file shows their text. Returns "
        "{url, name, format, size}; then give the user the link as [name](url) in the answer. "
        "Make one file per request; do not paste the whole content again in the answer. To change "
        "a file made before, read it with file_content, then call make_file with the whole edited "
        "content and `replaces` = its file id: a new version is made, the old one stays."),
    "input_schema": {"type": "object", "properties": {
        "format": {"type": "string", "enum": list(FM.FORMATS)},
        "title": {"type": "string", "description": "the document's title (also its file name)"},
        "content": {"type": "string", "description": "the whole document as markdown"},
        "replaces": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None,
                     "description": "the file id of the version this one changes (from file_content)"}},
        "required": ["format", "title", "content"]},
}
READ_SPEC = {
    "name": READ_NAME,
    "description": (
        "The content (markdown), title and format of a file made before in this app, by its file "
        "id (the `id=` of its link /api/chat/file?id=…, or the file_id of the reading journey). "
        "Use it before changing a file the user has open or names, then make_file with `replaces`."),
    "input_schema": {"type": "object", "properties": {
        "file_id": {"type": "string", "description": "22 characters"}},
        "required": ["file_id"]},
}


def validate(args) -> str | None:
    if not isinstance(args, dict):
        return "arguments must be an object"
    extra = set(args) - {"format", "title", "content", "replaces"}
    if extra:
        return f"unknown arguments: {', '.join(sorted(extra))}"
    if args.get("format") not in FM.FORMATS:
        return f"format must be one of {', '.join(FM.FORMATS)}"
    if not isinstance(args.get("title"), str) or not args["title"].strip() or len(args["title"]) > MAX_TITLE:
        return f"title must be 1 to {MAX_TITLE} characters"
    c = args.get("content")
    if not isinstance(c, str) or not c.strip():
        return "content must be non-empty markdown"
    if len(c) > FM.MAX_CONTENT:
        return f"content is over {FM.MAX_CONTENT} characters"
    r = args.get("replaces")
    if r is not None and not (isinstance(r, str) and ID_RX.fullmatch(r)):
        return "replaces must be a file id (22 characters) or null"
    return None


def validate_read(args) -> str | None:
    if not isinstance(args, dict) or set(args) != {"file_id"}:
        return "give file_id only"
    if not isinstance(args["file_id"], str) or not ID_RX.fullmatch(args["file_id"]):
        return "file_id must be 22 characters (the id= of the file's link)"
    return None


# PDFium is not thread-safe, not even with two different documents, and the Reader asks for
# several pages of a file at once: one drawing at a time
PDFIUM = threading.Lock()


class ChatFiles:
    def __init__(self, root: Path):
        self.root, self.lock = root, threading.Lock()

    def make(self, args: dict, via: str | None = None) -> dict:
        bad = validate(args)
        if bad:
            return {"error": bad}
        try:
            data, name, mime = FM.make(args["format"], args["title"], args["content"])
        except FM.FileError as e:
            return {"error": str(e)}
        fid = secrets.token_urlsafe(16)[:22]
        d = self.root / fid
        prev = self.meta(args.get("replaces")) if args.get("replaces") else None
        version = (int(prev.get("version") or 1) + 1) if prev else 1
        with self.lock:
            self.prune()
            d.mkdir(parents=True, mode=0o700)
            (d / "file").write_bytes(data)
            (d / "content.md").write_text(args["content"], encoding="utf-8")
            (d / "meta.json").write_text(json.dumps({
                "name": name, "mime": mime, "t": time.time(), "format": args["format"],
                "title": args["title"].strip(), "version": version, "via": via,
                "replaces": args.get("replaces") if prev else None}), encoding="utf-8")
        return {"url": f"/api/chat/file?id={fid}", "file_id": fid, "name": name,
                "format": args["format"], "size": len(data), "version": version,
                "note": f"Give the user this link in the answer: [{name}](/api/chat/file?id={fid})"}

    def meta(self, fid) -> dict | None:
        """The file's description and content (the Reader shows it; file_content gives it to
        the model), or None when the id is bad, unknown or expired."""
        if not isinstance(fid, str) or not ID_RX.fullmatch(fid):
            return None
        d = self.root / fid
        try:
            m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            if time.time() - float(m.get("t") or 0) > KEEP_S:
                return None
            content = (d / "content.md").read_text(encoding="utf-8") if (d / "content.md").exists() else ""
        except (OSError, ValueError):
            return None
        return {"file_id": fid, "name": m.get("name"), "format": m.get("format"),
                "title": m.get("title") or m.get("name"), "version": m.get("version") or 1,
                "replaces": m.get("replaces"), "t": m.get("t"), "size": (d / "file").stat().st_size,
                "url": f"/api/chat/file?id={fid}", "content": content}

    def read(self, args: dict) -> dict:
        bad = validate_read(args)
        if bad:
            return {"error": bad}
        m = self.meta(args["file_id"])
        if m is None:
            return {"error": "no such file (files are kept 7 days)"}
        return {k: m[k] for k in ("file_id", "title", "format", "version", "content")}

    def get(self, fid: str) -> tuple[bytes, str, str] | None:
        if not isinstance(fid, str) or not ID_RX.fullmatch(fid):
            return None
        d = self.root / fid
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            if time.time() - float(meta.get("t") or 0) > KEEP_S:
                return None
            return (d / "file").read_bytes(), str(meta["name"]), str(meta["mime"])
        except (OSError, ValueError, KeyError):
            return None

    # ---- owner, 2026-12-07: the Reader shows a file as its format looks, or as text ----
    PREVIEW_ROWS, PREVIEW_COLS = 500, 40

    def _dir(self, fid) -> Path | None:
        if self.meta(fid) is None:
            return None
        return self.root / fid

    def _preview_pdf(self, fid: str) -> Path | None:
        """The PDF whose pages show the file: the file itself for a PDF, a PDF made from the
        same content for Word (kept next to the file as preview.pdf)."""
        m = self.meta(fid)
        if m is None or m["format"] not in ("pdf", "docx"):
            return None
        d = self.root / fid
        if m["format"] == "pdf":
            return d / "file"
        pv = d / "preview.pdf"
        with self.lock:
            if not pv.exists():
                data, _, _ = FM.make("pdf", m["title"] or "Biblica", m["content"] or " ")
                pv.write_bytes(data)
        return pv

    def preview(self, fid: str) -> dict | None:
        """How the Reader draws the file in its own format: `pages` (pdf, docx: page images
        from /api/chat/file?id=&page=n), `sheets` (xlsx: the cells of each sheet), `slides`
        (pptx: the content's slides, drawn by the page), or `none` (html)."""
        m = self.meta(fid)
        if m is None:
            return None
        fmt = m["format"]
        if fmt in ("pdf", "docx"):
            import pypdfium2 as pdfium
            pv = str(self._preview_pdf(fid))
            with PDFIUM:
                doc = pdfium.PdfDocument(pv)
                try:
                    sizes = [list(doc.get_page_size(i)) for i in range(len(doc))]
                finally:
                    doc.close()
            return {"kind": "pages", "n": len(sizes), "sizes": sizes}
        if fmt == "xlsx":
            import openpyxl
            import io
            wb = openpyxl.load_workbook(io.BytesIO((self.root / fid / "file").read_bytes()), read_only=True, data_only=True)
            sheets = []
            try:
                for ws in wb.worksheets:
                    rows = []
                    for row in ws.iter_rows(max_row=self.PREVIEW_ROWS, max_col=self.PREVIEW_COLS, values_only=True):
                        rows.append(["" if v is None else str(v) for v in row])
                    while rows and not any(rows[-1]):
                        rows.pop()
                    width = max((max((i + 1 for i, v in enumerate(r) if v), default=0) for r in rows), default=0)
                    rows = [r[:width] for r in rows]
                    sheets.append({"name": ws.title, "rows": rows})
            finally:
                wb.close()
            return {"kind": "sheets", "sheets": sheets}
        if fmt == "pptx":
            return {"kind": "slides"}
        return {"kind": "none"}

    def page_png(self, fid: str, n: int, width: int) -> bytes | None:
        """Page n (from 1) of the file's preview PDF as a PNG, `width` pixels wide."""
        pv = self._preview_pdf(fid)
        if pv is None:
            return None
        import io
        import pypdfium2 as pdfium
        with PDFIUM:
            doc = pdfium.PdfDocument(str(pv))
            try:
                if not 1 <= n <= len(doc):
                    return None
                page = doc[n - 1]
                w, _ = page.get_size()
                img = page.render(scale=max(0.5, min(4.0, width / w))).to_pil().copy()
            finally:
                doc.close()
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        return buf.getvalue()

    def used(self, via: str) -> int:
        """Bytes on disk of the files made through `via`."""
        total = 0
        with self.lock:
            for d in self.root.iterdir() if self.root.is_dir() else []:
                try:
                    if json.loads((d / "meta.json").read_text(encoding="utf-8")).get("via") == via:
                        total += sum(f.stat().st_size for f in d.iterdir())
                except (OSError, ValueError):
                    continue
        return total

    def keep_pruned(self, every: float = PRUNE_EVERY_S) -> threading.Event:
        """Remove old files now and then every `every` seconds, whether or not anyone makes
        one; set the returned event to stop."""
        stop = threading.Event()

        def loop() -> None:
            while True:
                try:
                    with self.lock:
                        self.prune()
                except OSError:
                    pass
                if stop.wait(every):
                    return
        threading.Thread(target=loop, name="prune-files", daemon=True).start()
        return stop

    def prune(self) -> None:
        now = time.time()
        if not self.root.is_dir():
            return
        for d in self.root.iterdir():
            try:
                t = json.loads((d / "meta.json").read_text(encoding="utf-8")).get("t") or 0
            except (OSError, ValueError):
                t = d.stat().st_mtime
            if now - float(t) > KEEP_S and ID_RX.fullmatch(d.name):
                shutil.rmtree(d, ignore_errors=True)
