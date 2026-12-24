# /// script
# requires-python = ">=3.11"
# dependencies = ["python-docx>=1.1", "openpyxl>=3.1", "python-pptx>=1.0", "fpdf2>=2.8"]
# ///
"""Turn content written by the chat model into a downloadable file (pdf, docx, xlsx, pptx, html).

The content is markdown-like text from the model (untrusted). One small block parser below reads
it; every format renders the same blocks:

- blocks: `#`..`####` headings, paragraphs, `-`/`*`/`1.` lists (two levels), `>` quotes, pipe
  tables (header row + `---` separator), fenced code, and `---` alone on a line as a page or
  slide break;
- inline: `**bold**`, `*italic*`/`_italic_`, `` `code` ``, `[text](url)`. App citation links
  (`[Marcus, Mark 1–8, 179](biblica:... "quote")`) keep only their visible text; http(s) links
  stay links where the format allows; any other link becomes plain text.

The libraries are imported inside each format function, so importing this module is cheap.

    data, name, mime = make("docx", "Bài nghiên cứu", text)

Standalone check: `uv run tools/webapp/filemaker.py <fmt> <title> <file.md> <out>`.
"""
from __future__ import annotations

import datetime as _dt
import html as _html
import io
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

FORMATS = ("pdf", "docx", "xlsx", "pptx", "html")
MAX_CONTENT = 200_000  # characters
MAX_TITLE = 200  # characters
MAX_INLINE = 8_000  # characters of one paragraph read for marks at a time

MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "html": "text/html; charset=utf-8",
}


class FileError(ValueError):
    """The request cannot be turned into a file (bad format, empty or too long content, ...)."""


# ---------------------------------------------------------------------------------------------
# Input cleaning and file name
# ---------------------------------------------------------------------------------------------

# Characters that XML 1.0 (docx, xlsx, pptx) refuses, plus lone surrogates.
_BAD_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    return _BAD_CHARS.sub("", text)


def slug(title: str) -> str:
    """ASCII file-name stem: a-z, 0-9 and hyphens, at most 60 characters, 'biblica' if empty."""
    text = title.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = text[:60].rstrip("-")
    return text or "biblica"


# ---------------------------------------------------------------------------------------------
# Markdown-like parser (blocks and inline runs)
# ---------------------------------------------------------------------------------------------


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    href: str | None = None  # only http(s) URLs


@dataclass
class Block:
    kind: str  # heading | para | list | quote | table | code | break
    text: str = ""
    level: int = 0  # heading level 1-4
    items: list | None = None  # list: [(text, level 0/1, ordered)]
    header: list | None = None  # table header cells (raw inline text)
    rows: list | None = None  # table body rows


_INLINE = re.compile(
    r"""
    (?P<tick>`+)(?P<code>.+?)(?P=tick)
  | \[(?P<ltext>(?:[^\[\]]|\[[^\[\]]*\])*)\]
    \(\s*<?(?P<url>[^\s()<>]*(?:\([^\s()]*\)[^\s()<>]*)*)>?(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)
  | \*\*(?P<b1>.+?)\*\*
  | (?<!\w)__(?P<b2>.+?)__(?!\w)
  | (?<![\w*])\*(?P<i1>[^\s*](?:.*?[^\s*])?)\*(?![\w*])
  | (?<!\w)_(?P<i2>[^\s_](?:.*?[^\s_])?)_(?!\w)
    """,
    re.X,
)

_WEB_URL = re.compile(r"^https?://[^\s<>\"']+$", re.I)


def _safe_href(url: str) -> str | None:
    url = (url or "").strip()
    return url if _WEB_URL.match(url) else None


def inline(text: str, bold: bool = False, italic: bool = False, href: str | None = None) -> list[Run]:
    """Split one line of inline markdown into styled runs."""
    if len(text) > MAX_INLINE:  # an unclosed mark is searched to the end of the text: keep that short
        cut = text.rfind(" ", MAX_INLINE // 2, MAX_INLINE) + 1 or MAX_INLINE
        runs = []
        while text:
            runs += inline(text[:cut], bold, italic, href)
            text = text[cut:]
            cut = text.rfind(" ", MAX_INLINE // 2, MAX_INLINE) + 1 or MAX_INLINE
        return runs
    runs: list[Run] = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            runs.append(Run(text[pos : m.start()], bold, italic, False, href))
        if m.group("code") is not None:
            runs.append(Run(m.group("code"), bold, italic, True, href))
        elif m.group("ltext") is not None:
            # biblica: citation links and any non-web scheme keep their visible text only
            link = href or _safe_href(m.group("url"))
            runs.extend(inline(m.group("ltext"), bold, italic, link))
        elif m.group("b1") is not None or m.group("b2") is not None:
            runs.extend(inline(m.group("b1") or m.group("b2"), True, italic, href))
        else:
            runs.extend(inline(m.group("i1") or m.group("i2"), bold, True, href))
        pos = m.end()
    if pos < len(text):
        runs.append(Run(text[pos:], bold, italic, False, href))
    return [r for r in runs if r.text]


def plain(text: str) -> str:
    """Visible text of a line of inline markdown."""
    return "".join(r.text for r in inline(text))


_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_HR = re.compile(r"^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^(\s*)([-*+•]|\d{1,3}[.)])\s+(.*)$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)]


def _table_start(lines: list[str], i: int) -> bool:
    return (
        "|" in lines[i]
        and i + 1 < len(lines)
        and "|" in lines[i + 1]
        and _TABLE_SEP.match(lines[i + 1]) is not None
    )


def _starts_block(lines: list[str], i: int) -> bool:
    line = lines[i]
    return bool(
        _FENCE.match(line) or _HR.match(line) or _HEADING.match(line) or _ITEM.match(line)
        or _QUOTE.match(line) or _table_start(lines, i)
    )


def parse(content: str) -> list[Block]:
    lines = content.split("\n")
    blocks: list[Block] = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if m := _FENCE.match(line):
            fence = m.group(1)
            body = []
            i += 1
            while i < n and not lines[i].strip().startswith(fence):
                body.append(lines[i])
                i += 1
            i += 1  # the closing fence (or end of text)
            blocks.append(Block("code", "\n".join(body).rstrip("\n")))
            continue
        if _HR.match(line):
            blocks.append(Block("break"))
            i += 1
            continue
        if m := _HEADING.match(line):
            blocks.append(Block("heading", m.group(2), level=min(len(m.group(1)), 4)))
            i += 1
            continue
        if _table_start(lines, i):
            header = _cells(line)
            rows = []
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                row = _cells(lines[i])
                row = (row + [""] * len(header))[: len(header)]
                rows.append(row)
                i += 1
            blocks.append(Block("table", header=header, rows=rows))
            continue
        if _QUOTE.match(line):
            body = []
            while i < n and (m := _QUOTE.match(lines[i])):
                body.append(m.group(1).strip())
                i += 1
            blocks.append(Block("quote", " ".join(b for b in body if b)))
            continue
        if _ITEM.match(line):
            items: list = []
            base = len(_ITEM.match(line).group(1).expandtabs(4))
            while i < n and lines[i].strip():
                if m := _ITEM.match(lines[i]):
                    indent = len(m.group(1).expandtabs(4))
                    ordered = m.group(2)[0].isdigit()
                    items.append([m.group(3).strip(), 1 if indent - base >= 2 else 0, ordered])
                elif lines[i].startswith((" ", "\t")) or not _starts_block(lines, i):
                    items[-1][0] += " " + lines[i].strip()  # continuation line
                else:
                    break
                i += 1
            blocks.append(Block("list", items=[tuple(x) for x in items]))
            continue
        body = [line.strip()]
        i += 1
        while i < n and lines[i].strip() and not _starts_block(lines, i):
            body.append(lines[i].strip())
            i += 1
        blocks.append(Block("para", " ".join(body)))
    return blocks


def _drop_title_heading(blocks: list[Block], title: str) -> list[Block]:
    """Skip a leading heading that repeats the document title (the title is rendered anyway)."""
    if blocks and blocks[0].kind == "heading" and plain(blocks[0].text).strip().casefold() == title.casefold():
        return blocks[1:]
    return blocks


# ---------------------------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------------------------


def make(fmt: str, title: str, content: str, lang: str = "") -> tuple[bytes, str, str]:
    """-> (data, file_name, mime). Raise FileError on bad format, title or content."""
    fmt = (fmt or "").strip().lower().lstrip(".") if isinstance(fmt, str) else ""
    if fmt not in FORMATS:
        raise FileError(f"unknown format: choose one of {', '.join(FORMATS)}")
    if not isinstance(title, str):
        raise FileError("title must be text")
    title = re.sub(r"\s+", " ", _clean(title)).strip()
    if len(title) > MAX_TITLE:
        raise FileError(f"title longer than {MAX_TITLE} characters")
    title = title or "Biblica"
    if not isinstance(content, str):
        raise FileError("content must be text")
    if len(content) > MAX_CONTENT:
        raise FileError(f"content longer than {MAX_CONTENT} characters")
    content = _clean(content)
    if not content.strip():
        raise FileError("empty content")
    lang = re.sub(r"[^A-Za-z-]", "", lang or "")[:12]
    blocks = _drop_title_heading(parse(content), title)
    data = _RENDER[fmt](title, blocks, lang)
    return data, f"{slug(title)}.{fmt}", MIME[fmt]


# ---------------------------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------------------------

_CSS = """
body{font-family:Georgia,"Times New Roman",serif;color:#1f1f1f;background:#fff;max-width:46rem;
margin:2rem auto;padding:0 1.2rem;line-height:1.6;font-size:17px}
h1,h2,h3,h4,h5{line-height:1.25;margin:1.4em 0 .5em}h1.doc-title{font-size:1.9em;margin-top:0}
a{color:#1a4f8a}blockquote{margin:1em 0;padding:.2em 1em;border-left:3px solid #b9b2a3;
color:#444;font-style:italic}code,pre{font-family:Menlo,Consolas,"DejaVu Sans Mono",monospace;
font-size:.88em;background:#f4f2ee}pre{padding:.8em;overflow-x:auto;white-space:pre-wrap}
table{border-collapse:collapse;margin:1em 0;width:100%}th,td{border:1px solid #9a9a9a;
padding:.35em .55em;text-align:left;vertical-align:top}th{background:#efebe4}
hr.page{border:0;border-top:1px dashed #bbb;margin:2em 0}footer{margin-top:3em;color:#777;
font-size:.85em}@media print{body{margin:0;max-width:none;font-size:12pt}
hr.page{break-after:page;border:0}a{color:inherit}}
"""


def _html_runs(runs: list[Run]) -> str:
    out = []
    for r in runs:
        s = _html.escape(r.text, quote=True)
        if r.code:
            s = f"<code>{s}</code>"
        if r.italic:
            s = f"<em>{s}</em>"
        if r.bold:
            s = f"<strong>{s}</strong>"
        if r.href:
            s = f'<a href="{_html.escape(r.href, quote=True)}" rel="noopener noreferrer">{s}</a>'
        out.append(s)
    return "".join(out)


def _html_inline(text: str) -> str:
    return _html_runs(inline(text))


def render_html(title: str, blocks: list[Block], lang: str) -> bytes:
    esc = _html.escape
    body: list[str] = [f'<h1 class="doc-title">{esc(title)}</h1>']
    for b in blocks:
        if b.kind == "heading":
            lv = b.level + 1  # h1 is the document title
            body.append(f"<h{lv}>{_html_inline(b.text)}</h{lv}>")
        elif b.kind == "para":
            body.append(f"<p>{_html_inline(b.text)}</p>")
        elif b.kind == "quote":
            body.append(f"<blockquote><p>{_html_inline(b.text)}</p></blockquote>")
        elif b.kind == "code":
            body.append(f"<pre><code>{esc(b.text)}</code></pre>")
        elif b.kind == "break":
            body.append('<hr class="page">')
        elif b.kind == "table":
            head = "".join(f"<th>{_html_inline(c)}</th>" for c in b.header)
            rows = "".join(
                "<tr>" + "".join(f"<td>{_html_inline(c)}</td>" for c in row) + "</tr>" for row in b.rows
            )
            body.append(f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>")
        elif b.kind == "list":
            body.append(_html_list(b.items))
    date = _dt.date.today().isoformat()
    lang_attr = f' lang="{esc(lang)}"' if lang else ""
    doc = (
        f"<!DOCTYPE html>\n<html{lang_attr}>\n<head>\n<meta charset=\"utf-8\">\n"
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        "style-src 'unsafe-inline'; img-src data:\">\n"
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n<main>\n"
        + "\n".join(body)
        + f"\n</main>\n<footer>Biblica AI · {date}</footer>\n</body>\n</html>\n"
    )
    return doc.encode("utf-8")


def _html_list(items: list) -> str:
    out: list[str] = []
    stack: list[str] = []  # open list tags, one per level
    for text, level, ordered in items:
        tag = "ol" if ordered else "ul"
        while len(stack) > level + 1:
            out.append(f"</li></{stack.pop()}>")
        if len(stack) == level + 1 and stack[-1] != tag:
            out.append(f"</li></{stack.pop()}>")
        if len(stack) < level + 1:
            while len(stack) < level + 1:
                out.append(f"<{tag}>")
                stack.append(tag)
        else:
            out.append("</li>")
        out.append(f"<li>{_html_inline(text)}")
    while stack:
        out.append(f"</li></{stack.pop()}>")
    html = "".join(out)
    # first item of each list has no </li> to close before it
    return re.sub(r"<(ul|ol)></li>", r"<\1>", html)


# ---------------------------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------------------------


def _docx_runs(par, runs: list[Run], italic: bool = False) -> None:
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    for r in runs:
        if r.href:
            r_id = par.part.relate_to(r.href, RT.HYPERLINK, is_external=True)
            link = OxmlElement("w:hyperlink")
            link.set(qn("r:id"), r_id)
            run = par.add_run(r.text)
            run.font.color.rgb = RGBColor(0x1A, 0x4F, 0x8A)
            run.font.underline = True
            link.append(run._r)  # move the run inside the hyperlink element
            par._p.append(link)
        else:
            run = par.add_run(r.text)
        run.bold = r.bold or None
        run.italic = (r.italic or italic) or None
        if r.code:
            run.font.name = "Courier New"
            run.font.size = Pt(10)


def render_docx(title: str, blocks: list[Block], lang: str) -> bytes:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.shared import Cm, Pt

    doc = Document()
    doc.core_properties.title = title
    doc.core_properties.author = "Biblica AI"
    if lang:
        doc.core_properties.language = lang
    doc.add_heading(title, 0)
    for b in blocks:
        if b.kind == "heading":
            _docx_runs(doc.add_heading("", b.level), inline(b.text))
        elif b.kind == "para":
            _docx_runs(doc.add_paragraph(), inline(b.text))
        elif b.kind == "quote":
            par = doc.add_paragraph()
            par.paragraph_format.left_indent = Cm(1)
            par.paragraph_format.right_indent = Cm(1)
            _docx_runs(par, inline(b.text), italic=True)
        elif b.kind == "code":
            par = doc.add_paragraph()
            par.paragraph_format.left_indent = Cm(0.5)
            lines = b.text.split("\n")
            for k, line in enumerate(lines):
                run = par.add_run(line)
                run.font.name = "Courier New"
                run.font.size = Pt(9)
                if k < len(lines) - 1:
                    run.add_break(WD_BREAK.LINE)
        elif b.kind == "break":
            doc.add_page_break()
        elif b.kind == "list":
            for text, level, ordered in b.items:
                style = ("List Number" if ordered else "List Bullet") + (" 2" if level else "")
                _docx_runs(doc.add_paragraph(style=style), inline(text))
        elif b.kind == "table":
            table = doc.add_table(rows=1 + len(b.rows), cols=len(b.header))
            table.style = "Table Grid"
            for row_i, row in enumerate([b.header] + b.rows):
                for col_i, cell_text in enumerate(row):
                    par = table.cell(row_i, col_i).paragraphs[0]
                    runs = inline(cell_text)
                    if row_i == 0:
                        for r in runs:
                            r.bold = True
                    _docx_runs(par, runs)
            doc.add_paragraph()
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------------------------

_NUMBER = re.compile(r"^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$")
_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")


def _xlsx_value(cell, text: str) -> None:
    """Write text into a cell: plain numbers as numbers, anything else as a string, never a formula."""
    text = text.strip()
    if _NUMBER.match(text) and len(text) < 16:
        num = text.replace(",", "")
        cell.value = float(num) if "." in num else int(num)
        return
    cell.value = text
    cell.data_type = "s"  # openpyxl marks text starting with '=' as a formula; undo that
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        cell.quotePrefix = True  # Excel keeps it as text when the user edits the cell


def _sheet_name(raw: str, used: set[str]) -> str:
    name = _SHEET_BAD.sub("", plain(raw)).strip().strip("'").strip() or "Table"
    name = name[:31]
    base, k = name, 2
    while name.casefold() in used:
        suffix = f" ({k})"
        name = base[: 31 - len(suffix)] + suffix
        k += 1
    used.add(name.casefold())
    return name


def render_xlsx(title: str, blocks: list[Block], lang: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.properties.title = title
    wb.properties.creator = "Biblica AI"
    if lang:
        wb.properties.language = lang
    ws0 = wb.active
    used: set[str] = set()
    tables = []
    heading = ""
    for b in blocks:
        if b.kind == "heading":
            heading = b.text
        elif b.kind == "table":
            tables.append((heading, b))
    wrap = Alignment(wrap_text=True, vertical="top")
    if tables:
        for k, (head, b) in enumerate(tables):
            ws = ws0 if k == 0 else wb.create_sheet()
            ws.title = _sheet_name(head or (title if k == 0 else f"Table {k + 1}"), used)
            widths = [0] * len(b.header)
            for row_i, row in enumerate([b.header] + b.rows, start=1):
                for col_i, text in enumerate(row, start=1):
                    value = plain(text)
                    cell = ws.cell(row=row_i, column=col_i)
                    _xlsx_value(cell, value)
                    cell.alignment = wrap
                    if row_i == 1:
                        cell.font = Font(bold=True)
                    longest = max((len(x) for x in value.split("\n")), default=0)
                    widths[col_i - 1] = max(widths[col_i - 1], longest)
            for col_i, w in enumerate(widths, start=1):
                ws.column_dimensions[get_column_letter(col_i)].width = min(60, max(8, w + 2))
            ws.freeze_panes = "A2"
    else:
        ws = ws0
        ws.title = "Text"
        row_i = 1
        cell = ws.cell(row=row_i, column=1)
        _xlsx_value(cell, title)
        cell.font = Font(bold=True, size=14)
        for b in blocks:
            texts: list[tuple[str, bool]] = []
            if b.kind == "heading":
                texts = [(plain(b.text), True)]
            elif b.kind in ("para", "quote"):
                texts = [(plain(b.text), False)]
            elif b.kind == "code":
                texts = [(b.text, False)]
            elif b.kind == "list":
                texts = [(("    " if lv else "") + "• " + plain(t), False) for t, lv, _ in b.items]
            for text, bold in texts:
                row_i += 1
                cell = ws.cell(row=row_i, column=1)
                _xlsx_value(cell, text)
                cell.alignment = wrap
                if bold:
                    cell.font = Font(bold=True)
        ws.column_dimensions["A"].width = 100
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------------------------
# PPTX
# ---------------------------------------------------------------------------------------------

_MAX_ITEMS = 10  # text items per slide
_MAX_CHARS = 900  # text characters per slide
_MAX_ROWS = 10  # table body rows per slide


def _sections(blocks: list[Block]) -> list[list[Block]]:
    if any(b.kind == "break" for b in blocks):
        out, cur = [], []
        for b in blocks:
            if b.kind == "break":
                out.append(cur)
                cur = []
            else:
                cur.append(b)
        out.append(cur)
    else:
        out, cur = [], []
        for b in blocks:
            if b.kind == "heading" and b.level <= 2 and cur:
                out.append(cur)
                cur = []
            cur.append(b)
        out.append(cur)
    return [s for s in out if s]


def _pptx_runs(par, runs: list[Run], size, italic: bool = False, bold: bool = False) -> None:
    from pptx.util import Pt

    for r in runs:
        run = par.add_run()
        run.text = r.text
        run.font.size = size
        if r.bold or bold:
            run.font.bold = True
        if r.italic or italic:
            run.font.italic = True
        if r.code:
            run.font.name = "Courier New"
        if r.href:
            run.hyperlink.address = r.href
    if not runs:
        par.font.size = size or Pt(18)


def _no_bullet(par) -> None:
    from pptx.oxml.ns import qn

    ppr = par._p.get_or_add_pPr()
    for child in list(ppr):
        if child.tag in (qn("a:buNone"), qn("a:buChar"), qn("a:buAutoNum")):
            ppr.remove(child)
    ppr.set("marL", "0")
    ppr.set("indent", "0")
    ppr.append(ppr.makeelement(qn("a:buNone"), {}))


def render_pptx(title: str, blocks: list[Block], lang: str) -> bytes:
    from pptx import Presentation
    from pptx.util import Emu, Inches, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    prs.core_properties.title = title
    prs.core_properties.author = "Biblica AI"
    if lang:
        prs.core_properties.language = lang
    W, H = prs.slide_width, prs.slide_height
    margin = Inches(0.6)

    def place(slide, ph_idx, top, height):
        ph = slide.placeholders[ph_idx]
        ph.left, ph.top, ph.width, ph.height = margin, top, Emu(W - 2 * margin), height
        return ph

    first = prs.slides.add_slide(prs.slide_layouts[0])
    place(first, 0, Inches(2.2), Inches(1.8)).text = title
    place(first, 1, Inches(4.2), Inches(1.0)).text = "Biblica AI · " + _dt.date.today().isoformat()

    def title_slide(text: str, layout: int):
        slide = prs.slides.add_slide(prs.slide_layouts[layout])
        ph = place(slide, 0, Inches(0.35), Inches(1.0))
        ph.text_frame.text = ""
        _pptx_runs(ph.text_frame.paragraphs[0], inline(text), Pt(30 if len(plain(text)) < 60 else 24))
        return slide

    def text_slide(head: str, items: list[tuple[str, str, int]]):
        slide = title_slide(head, 1)
        body = place(slide, 1, Inches(1.5), Inches(5.6))
        tf = body.text_frame
        tf.word_wrap = True
        total = sum(len(plain(t)) for _, t, _ in items)
        size = Pt(22 if total < 350 else 18 if total < 600 else 16 if total < 800 else 14)
        for k, (kind, text, level) in enumerate(items):
            par = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
            if kind == "code":
                _pptx_runs(par, [Run(text, code=True)], Pt(max(10, size.pt - 4)))
            else:
                _pptx_runs(par, inline(text), size, italic=(kind == "quote"), bold=(kind == "heading"))
            if kind == "item":
                par.level = level
            else:
                _no_bullet(par)

    def table_slide(head: str, b: Block):
        ncols = len(b.header)
        for start in range(0, max(1, len(b.rows)), _MAX_ROWS):
            rows = b.rows[start : start + _MAX_ROWS]
            slide = title_slide(head + (" (…)" if start else ""), 5)
            shape = slide.shapes.add_table(
                1 + len(rows), ncols, margin, Inches(1.5), Emu(W - 2 * margin),
                Emu(int(Inches(0.45)) * (1 + len(rows))),
            )
            table = shape.table
            size = Pt(14 if ncols <= 3 and len(rows) <= 6 else 12 if ncols <= 5 else 10)
            for r_i, row in enumerate([b.header] + rows):
                for c_i, text in enumerate(row):
                    tf = table.cell(r_i, c_i).text_frame
                    tf.word_wrap = True
                    tf.text = ""
                    _pptx_runs(tf.paragraphs[0], inline(text), size, bold=(r_i == 0))

    for section in _sections(blocks):
        head = title
        rest = section
        for k, b in enumerate(section):
            if b.kind == "heading":
                head = b.text
                rest = section[:k] + section[k + 1 :]
                break
        items: list[tuple[str, str, int]] = []
        pages: list = []  # ("text", items) or ("table", block), in order

        def flush():
            if items:
                pages.append(("text", list(items)))
                items.clear()

        for b in rest:
            if b.kind == "table":
                flush()
                pages.append(("table", b))
                continue
            new: list[tuple[str, str, int]] = []
            if b.kind == "list":
                new = [("item", t, lv) for t, lv, _ in b.items]
            elif b.kind in ("para", "quote", "heading", "code"):
                new = [(b.kind, b.text, 0)]
            for it in new:
                chars = sum(len(plain(t)) for _, t, _ in items)
                if items and (len(items) >= _MAX_ITEMS or chars + len(plain(it[1])) > _MAX_CHARS):
                    flush()
                items.append(it)
        flush()
        if not pages:
            title_slide(head, 5)
        for k, (kind, payload) in enumerate(pages):
            shown = head + (" (…)" if k and kind == "text" else "")
            if kind == "text":
                text_slide(shown, payload)
            else:
                table_slide(head, payload)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------------------------

# (regular, bold, italic, bold italic); the first group found is the main family, the regular
# file of every other group found is a fallback font for glyphs the main family lacks.
_MAC = "/System/Library/Fonts/Supplemental/"
_WIN = "C:\\Windows\\Fonts\\"
FONT_GROUPS: list[tuple[str, ...]] = [
    (_MAC + "Arial.ttf", _MAC + "Arial Bold.ttf", _MAC + "Arial Italic.ttf", _MAC + "Arial Bold Italic.ttf"),
    (_MAC + "Arial Unicode.ttf",),
    ("/Library/Fonts/Arial Unicode.ttf",),
    (_MAC + "Times New Roman.ttf", _MAC + "Times New Roman Bold.ttf", _MAC + "Times New Roman Italic.ttf",
     _MAC + "Times New Roman Bold Italic.ttf"),
    (_WIN + "arial.ttf", _WIN + "arialbd.ttf", _WIN + "ariali.ttf", _WIN + "arialbi.ttf"),
    (_WIN + "segoeui.ttf", _WIN + "segoeuib.ttf", _WIN + "segoeuii.ttf", _WIN + "segoeuiz.ttf"),
    (_WIN + "times.ttf", _WIN + "timesbd.ttf", _WIN + "timesi.ttf", _WIN + "timesbi.ttf"),
    (_WIN + "ARIALUNI.TTF",),
]
_LINUX_DEJAVU = ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf", "DejaVuSans-BoldOblique.ttf")


def find_fonts() -> list[tuple[str | None, ...]]:
    """Font groups present on this machine, main family first."""
    groups = list(FONT_GROUPS)
    root = Path("/usr/share/fonts")
    if root.is_dir():
        found = {p.name: str(p) for p in root.rglob("DejaVuSans*.ttf")}
        if _LINUX_DEJAVU[0] in found:
            groups.append(tuple(found.get(n, "") for n in _LINUX_DEJAVU))
    out = []
    seen = set()
    for g in groups:
        if not Path(g[0]).is_file() or Path(g[0]).name.lower() in seen:
            continue
        seen.add(Path(g[0]).name.lower())
        out.append(tuple(p if p and Path(p).is_file() else None for p in g))
    return out


_HEBREW = re.compile(r"[\u0590-\u05FF\uFB1D-\uFB4F]+(?:[ \u05BE][\u0590-\u05FF\uFB1D-\uFB4F]+)*")
_CLUSTER = re.compile(r"[^\u0591-\u05C7]?[\u0591-\u05C7]*")


def _visual_hebrew(text: str) -> str:
    """Reverse Hebrew spans into visual order (marks stay after their letter), for PDFs written
    without a text shaper. Lines that wrap inside a Hebrew span still come out in logical order."""

    def flip(m: re.Match) -> str:
        clusters = [c for c in _CLUSTER.findall(m.group(0)) if c]
        return "".join(reversed(clusters))

    return _HEBREW.sub(flip, text)


def render_pdf(title: str, blocks: list[Block], lang: str) -> bytes:
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    groups = find_fonts()
    if not groups:
        raise FileError("no Unicode font for PDF")
    main = groups[0]

    class _PDF(FPDF):
        def footer(self):
            self.set_y(-12)
            self.set_font("Main", "", 8)
            self.set_text_color(120, 120, 120)
            self.cell(0, 8, str(self.page_no()), align="C")
            self.set_text_color(0, 0, 0)

    pdf = _PDF(format="A4")
    pdf.set_title(title)
    pdf.set_author("Biblica AI")
    pdf.set_creator("Biblica AI")
    if lang:
        pdf.set_lang(lang)
    for style, path in zip(("", "B", "I", "BI"), main + (None,) * (4 - len(main))):
        pdf.add_font("Main", style, path or main[0])
    fallbacks = []
    for k, g in enumerate(groups[1:]):
        pdf.add_font(f"Fb{k}", "", g[0])
        fallbacks.append(f"Fb{k}")
    if fallbacks:
        pdf.set_fallback_fonts(fallbacks, exact_match=False)
    shaped = False
    try:
        import uharfbuzz  # noqa: F401  (optional: proper Hebrew right-to-left and mark placement)

        pdf.set_text_shaping(True)
        shaped = True
    except Exception:
        pass
    fix = (lambda s: s) if shaped else _visual_hebrew

    pdf.set_auto_page_break(True, margin=18)
    pdf.set_margins(20, 18, 20)
    pdf.add_page()
    left = pdf.l_margin
    body, lh = 11, 5.8

    def write_runs(runs: list[Run], size: float, height: float, italic: bool = False, bold: bool = False):
        for r in runs:
            style = ("B" if (r.bold or bold) else "") + ("I" if (r.italic or italic) else "")
            pdf.set_font("Main", style, size - (1 if r.code else 0))
            if r.href:
                pdf.set_text_color(26, 79, 138)
                pdf.write(height, fix(r.text), link=r.href)
                pdf.set_text_color(0, 0, 0)
            else:
                pdf.write(height, fix(r.text))
        pdf.ln(height)

    pdf.set_font("Main", "B", 20)
    pdf.multi_cell(0, 9, fix(title), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    sizes = {1: (17, 8), 2: (14.5, 7), 3: (12.5, 6.2), 4: (11.5, 6)}
    for b in blocks:
        pdf.set_left_margin(left)
        pdf.set_x(left)
        if b.kind == "heading":
            size, height = sizes[b.level]
            pdf.ln(3)
            write_runs(inline(b.text), size, height, bold=True)
            pdf.ln(1)
        elif b.kind == "para":
            write_runs(inline(b.text), body, lh)
            pdf.ln(2)
        elif b.kind == "quote":
            pdf.set_left_margin(left + 8)
            pdf.set_x(left + 8)
            pdf.set_text_color(70, 70, 70)
            write_runs(inline(b.text), body, lh, italic=True)
            pdf.set_text_color(0, 0, 0)
            pdf.ln(2)
        elif b.kind == "code":
            pdf.set_font("Main", "", 9)
            pdf.set_fill_color(244, 242, 238)
            pdf.multi_cell(0, 4.8, fix(b.text), fill=True, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
        elif b.kind == "break":
            pdf.add_page()
        elif b.kind == "list":
            number = 0
            for text, level, ordered in b.items:
                number = number + 1 if ordered and level == 0 else number
                indent = left + 6 + 6 * level
                marker = f"{number}." if ordered and level == 0 else ("•" if level == 0 else "◦")
                pdf.set_font("Main", "", body)
                pdf.set_x(indent - 6)
                pdf.cell(6, lh, marker)
                pdf.set_left_margin(indent)
                write_runs(inline(text), body, lh)
                pdf.set_left_margin(left)
            pdf.ln(2)
        elif b.kind == "table":
            pdf.set_font("Main", "", 9.5)
            with pdf.table(
                text_align="LEFT", line_height=5, padding=1.5,
                headings_style=FontFace(emphasis="BOLD", fill_color=(239, 235, 228)),
            ) as table:
                for row in [b.header] + b.rows:
                    tr = table.row()
                    for text in row:
                        tr.cell(fix(plain(text)))
            pdf.ln(3)
    return bytes(pdf.output())


_RENDER = {"html": render_html, "docx": render_docx, "xlsx": render_xlsx, "pptx": render_pptx, "pdf": render_pdf}


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 5:
        sys.exit("usage: filemaker.py <pdf|docx|xlsx|pptx|html> <title> <content.md> <out-file>")
    data, name, mime = make(sys.argv[1], sys.argv[2], Path(sys.argv[3]).read_text(encoding="utf-8"))
    Path(sys.argv[4]).write_bytes(data)
    print(f"{sys.argv[4]}: {len(data)} bytes ({name}, {mime})")
