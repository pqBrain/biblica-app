"""The page view inside an MCP client's chat (MCP Apps, decision 0164): a book page as an image
with the cited passage marked (the block bboxes the web Reader draws), previous and next, and a
link to the Reader.

    show_page    model and view: what page is shown, in words, so the answer works without a view
    page_image   the view only (`visibility: ["app"]`): the image and the boxes, on demand

`BIBLICA_MCP_PAGE_VIEW=0` leaves both tools and the view off. The view gets its images through
the MCP connection, so whoever may use the client sees them without the site's own sign-in.
Only a library book id and a page number reach the renderer; size and rate are capped.
"""
from __future__ import annotations

import base64
import io
import os
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import urlencode

URI = "ui://biblica/page.html"
MIME = "text/html;profile=mcp-app"
HTML = Path(__file__).resolve().parent / "mcp_page.html"
TOOLS_APP = ("show_page", "page_image")
PROBE_S = 25                         # show_page waits this long to learn if there is an image
MAX_IMAGE = 450_000                  # bytes of JPEG: the host's result limit is about 900 KB
MAX_WIDTH = 1100
RATE = 60                            # page images in RATE_WINDOW seconds, all users together
RATE_WINDOW = 60.0

_recent: deque = deque()
_rate_lock = threading.Lock()


def enabled(env=None) -> bool:
    return (os.environ if env is None else env).get("BIBLICA_MCP_PAGE_VIEW", "1") != "0"


_PAGE = {"book": {"type": "string", "description": "book_id, from search, read or find_books"},
         "pdf_page": {"type": "integer", "minimum": 1}}
SHOW = {
    "name": "show_page",
    "title": "Trang sách",
    "description": (
        "Show the user a page of a PDF book inside the chat, with the cited passage marked. Call it "
        "whenever they ask to see a page, the book, the PDF, the original or the source (in any "
        "language, e.g. \"cho tôi xem trang sách\", \"cho xem pdf\"): search first if needed, show "
        "the best passage and list the others as links. Do not say you cannot show files. "
        "book: book_id; pdf_page: the hit's pdf_page; chunk_id: the hit's id, to "
        "mark that passage. If the chat cannot show pages, give the user `page_link`."),
    "input_schema": {"type": "object",
                     "properties": {**_PAGE, "chunk_id": {"anyOf": [{"type": "integer"}, {"type": "null"}]}},
                     "required": ["book", "pdf_page"]},
    "_meta": {"ui": {"resourceUri": URI, "visibility": ["model", "app"]}},
}
IMAGE = {
    "name": "page_image",
    "title": "Ảnh trang sách",
    "description": "The image of one book page and its marked boxes, for the page view.",
    "input_schema": {"type": "object",
                     "properties": {**_PAGE, "chunk_id": {"anyOf": [{"type": "integer"}, {"type": "null"}]}},
                     "required": ["book", "pdf_page"]},
    "_meta": {"ui": {"resourceUri": URI, "visibility": ["app"]}},
}


def specs() -> list[dict]:
    return [SHOW, IMAGE] if enabled() else []


def resources() -> list[dict]:
    return [{"uri": URI, "name": "biblica_page", "description": "A book page with a passage marked",
             "mimeType": MIME}] if enabled() else []


def read_resource(uri: str) -> dict | None:
    if uri != URI or not enabled():
        return None
    return {"contents": [{"uri": URI, "mimeType": MIME, "text": HTML.read_text(encoding="utf-8"),
                          "_meta": {"ui": {"prefersBorder": True}}}]}


def _take() -> bool:
    with _rate_lock:
        now = time.monotonic()
        while _recent and now - _recent[0] > RATE_WINDOW:
            _recent.popleft()
        if len(_recent) >= RATE:
            return False
        _recent.append(now)
        return True


def available(app, book_id: str, pdf: int) -> bool:
    """The page renders (a small try; a PDF still downloading after PROBE_S counts as not yet)."""
    if not _take():
        return True                              # too busy to look: page_image will say
    got: list[bool] = []

    def probe() -> None:
        try:
            app.page_png({"book": book_id, "pdf": str(pdf), "w": "300"})
            got.append(True)
        except Exception:  # noqa: BLE001  whatever the reason, there is no image to show
            got.append(False)
    t = threading.Thread(target=probe, name="probe-page", daemon=True)
    t.start()
    t.join(PROBE_S)
    return bool(got and got[0])


def jpeg(png: bytes, limit: int = MAX_IMAGE) -> bytes:
    """A page PNG as a JPEG of at most `limit` bytes: lower quality first, then smaller."""
    from PIL import Image
    img = Image.open(io.BytesIO(png)).convert("RGB")
    while True:
        for q in (80, 65, 50):
            out = io.BytesIO()
            img.save(out, "JPEG", quality=q)
            if out.tell() <= limit:
                return out.getvalue()
        img = img.resize((img.width * 3 // 4, img.height * 3 // 4))


def run(name: str, args: dict, M, app, passage_words, base: str | None) -> dict:
    """show_page or page_image (arguments already validated)."""
    b = M.books().get(args["book"])                 # an id only: never a path
    if b is None:
        return {"error": "no such book: give the book_id of a search result"}
    if not str(b.meta.get("source") or "").lower().endswith(".pdf"):
        return {"error": "this book has no page images (not a PDF); cite it with its page_link"}
    pdf, chunk = args["pdf_page"], args.get("chunk_id")
    q = {"book": b.book_id, "pdf": str(pdf)}
    hl = passage_words(b.book_id, chunk) if chunk is not None else ""
    if hl:
        q["hl"] = hl
    page = app.read(q)
    if "error" in page:
        return page
    pages = page.get("pages") or []
    if not pages:
        return {"error": "no such page in this book"}
    printed = pages[0].get("printed_page")
    link = {"book": b.book_id, "pdf": pdf, **({"chunk": chunk} if chunk is not None else {})}
    out = {"book": b.book_id, "pdf_page": pdf, "printed_page": printed,
           "cite": M.short_cite(b, printed, pdf)}
    if base:
        out["page_link"] = f"{base}/open?{urlencode(link)}"
        out["pdf_link"] = f"{base}/open?{urlencode({'book': b.book_id, 'pdf': pdf, 'as': 'pdf'})}"
    if name == "show_page":
        out["image"] = available(app, b.book_id, pdf)
        out["marked"] = out["image"] and bool(page.get("hl_blocks"))
        out["note"] = (("shown in the page view when the chat supports it; still quote the passage "
                        "and give page_link in your answer") if out["image"] else
                       ("the page image is not available: do not say the page is shown; quote "
                        "the passage and give page_link"))
        return out
    if not _take():
        return {"error": "too many pages in a minute: wait a little"}
    try:
        png, *_ = app.page_png({"book": b.book_id, "pdf": str(pdf), "w": str(MAX_WIDTH)})
    except (OSError, RuntimeError, ValueError, IndexError) as e:
        return {"error": f"the page image is not available ({type(e).__name__})"}
    geo = page.get("geometry") or {}
    marked = set(page.get("hl_blocks") or [])
    boxes = []
    if geo.get("width") and geo.get("height"):
        for bl in page.get("blocks") or []:
            if bl.get("bbox") and bl.get("id") in marked:
                x0, y0, x1, y1 = bl["bbox"]
                boxes.append([round(x0 / geo["width"], 4), round(y0 / geo["height"], 4),
                              round(x1 / geo["width"], 4), round(y1 / geo["height"], 4)])
    out.update(image="data:image/jpeg;base64," + base64.b64encode(jpeg(png)).decode(),
               boxes=boxes, prev=page.get("prev"), next=page.get("next"))
    return out
