# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "python-docx>=1.1", "openpyxl>=3.1", "python-pptx>=1.0", "fpdf2>=2.8", "pypdf>=4"]
# ///
"""Tests of filemaker.py: chat content -> pdf, docx, xlsx, pptx, html. Each format is read back
with its own library: the Vietnamese and Greek text survive, the biblica: citation URL is gone,
the table is there, and untrusted content cannot inject HTML or spreadsheet formulas."""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import filemaker as F  # noqa: E402

VI = "Đức Giêsu là Đấng Messia"
GREEK = "ἀγάπη"
HEBREW = "מָשִׁיחַ"
SAMPLE = f"""# Tình yêu trong Tin Mừng Marcô

{VI}; chữ Hy Lạp **{GREEK}** và chữ Do Thái *{HEBREW}* [Marcus, Mark 1–8, 179](biblica:marcus-2000@205 "the kingdom").
Xem thêm [Vatican](https://www.vatican.va/archive/) cho văn kiện.

- Điểm thứ nhất về `{GREEK}`
- Điểm thứ hai
  - ý phụ
1. Bước một
2. Bước hai

> Lời trích dẫn ngắn của tác giả.

---

## Bảng so sánh

| Tác giả | Năm | Quan điểm |
|---|---:|---|
| Marcus | 2000 | {GREEK} là trung tâm |
| Collins | 2007 | =cmd() |

```
code line 1
code line 2
```
"""


def _make(fmt: str, content: str = SAMPLE, title: str = "Tình yêu – ἀγάπη"):
    return F.make(fmt, title, content, lang="vi")


def _check_text(text: str) -> None:
    assert VI in text
    assert GREEK in text
    assert "biblica:" not in text and "marcus-2000" not in text
    assert "Marcus, Mark 1–8, 179" in text


# --- parser ------------------------------------------------------------------------------------


def test_parse_blocks():
    kinds = [b.kind for b in F.parse(SAMPLE)]
    assert kinds == ["heading", "para", "list", "quote", "break", "heading", "table", "code"]
    table = next(b for b in F.parse(SAMPLE) if b.kind == "table")
    assert table.header == ["Tác giả", "Năm", "Quan điểm"] and len(table.rows) == 2
    lst = F.parse(SAMPLE)[2]
    assert [(lv, o) for _, lv, o in lst.items] == [(0, False), (0, False), (1, False), (0, True), (0, True)]


def test_inline_links():
    runs = F.inline('a **b** [Cit, 3](biblica:x@1 "q") [w](https://e.org/a_(b)) [j](javascript:alert(1)) *i*')
    assert "".join(r.text for r in runs) == "a b Cit, 3 w j i"
    hrefs = {r.text: r.href for r in runs}
    assert hrefs["Cit, 3"] is None and hrefs["w"] == "https://e.org/a_(b)" and hrefs["j"] is None
    assert any(r.bold and r.text == "b" for r in runs) and any(r.italic and r.text == "i" for r in runs)


# --- errors and names ----------------------------------------------------------------------------


def test_errors():
    with pytest.raises(F.FileError):
        F.make("exe", "t", "x")
    with pytest.raises(F.FileError):
        F.make("pdf", "t", "   \n ")
    with pytest.raises(F.FileError):
        F.make("html", "t", "x" * (F.MAX_CONTENT + 1))
    with pytest.raises(F.FileError):
        F.make("html", "t" * 500, "x")
    with pytest.raises(F.FileError):
        F.make("html", None, "x")  # type: ignore[arg-type]


def test_file_name_slug():
    _, name, mime = F.make("html", "Đức Giêsu: ἀγάπη / ../../etc <x>", "x")
    assert name == "duc-giesu-etc-x.html" and mime.startswith("text/html")
    assert F.slug("ἀγάπη") == "biblica"
    assert F.slug("a" * 100) == "a" * 60
    _, name, _ = F.make("docx", "", "x")
    assert name == "biblica.docx"


# --- formats ---------------------------------------------------------------------------------------


def test_html():
    data, name, mime = _make("html")
    assert name.endswith(".html") and mime == F.MIME["html"]
    text = data.decode("utf-8")
    _check_text(text)
    assert "<title>Tình yêu – ἀγάπη</title>" in text
    assert HEBREW in text
    assert '<a href="https://www.vatican.va/archive/"' in text
    assert "<table>" in text and "<th>Tác giả</th>" in text
    assert 'class="page"' in text
    evil, _, _ = F.make("html", "<script>x</script>", 'Hi <script>alert(1)</script> [x](javascript:alert(1)) <img src=x onerror=y>')
    evil = evil.decode()
    assert "<script" not in evil and "&lt;script&gt;" in evil
    assert "javascript:" not in evil and "<img" not in evil


def test_docx():
    from docx import Document

    data, name, _ = _make("docx")
    doc = Document(io.BytesIO(data))
    assert doc.core_properties.title == "Tình yêu – ἀγάπη"
    text = "\n".join(p.text for p in doc.paragraphs)
    _check_text(text)
    styles = {p.style.name for p in doc.paragraphs}
    assert {"Title", "Heading 1", "Heading 2", "List Bullet", "List Number"} <= styles
    assert len(doc.tables) == 1
    table = doc.tables[0]
    assert table.cell(0, 0).text == "Tác giả" and table.cell(1, 2).text == f"{GREEK} là trung tâm"
    assert table.cell(0, 0).paragraphs[0].runs[0].bold
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/_rels/document.xml.rels").decode()
    assert "https://www.vatican.va/archive/" in xml and "biblica:" not in xml


def test_xlsx():
    from openpyxl import load_workbook

    data, _, _ = _make("xlsx")
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Bảng so sánh"]
    ws = wb.active
    assert ws["A1"].value == "Tác giả" and ws["A1"].font.bold
    assert ws["B2"].value == 2000 and isinstance(ws["B2"].value, int)
    assert ws["C2"].value == f"{GREEK} là trung tâm"
    assert ws["C3"].value == "=cmd()" and ws["C3"].data_type == "s"
    assert ws.freeze_panes == "A2"
    sheet_xml = zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in sheet_xml
    # no table: one "Text" sheet with a row per block, formulas neutralised
    data, _, _ = F.make("xlsx", "t", f"{VI}\n\n- =HYPERLINK(\"x\")\n- @SUM(1)\n\n[a](biblica:x@1)")
    ws = load_workbook(io.BytesIO(data))["Text"]
    values = [c.value for c in ws["A"]]
    assert VI in values and "a" in values
    assert all(c.data_type == "s" for c in ws["A"])
    assert "<f>" not in zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml").decode()


def test_xlsx_sheet_names():
    content = "# A: b/c?\n\n|x|y|\n|-|-|\n|1|2|\n\n# A: b/c?\n\n|x|y|\n|-|-|\n|3|4|\n\n|p|\n|-|\n|q|\n"
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(F.make("xlsx", "t", content)[0]))
    assert wb.sheetnames == ["A bc", "A bc (2)", "A bc (3)"]


def test_pptx():
    from pptx import Presentation

    data, _, _ = _make("pptx")
    prs = Presentation(io.BytesIO(data))
    assert abs(prs.slide_width / prs.slide_height - 16 / 9) < 0.01
    texts, tables = [], []
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                texts.append(shape.text_frame.text)
            if shape.has_table:
                tables.append(shape.table)
    text = "\n".join(texts)
    _check_text(text)
    assert texts[0] == "Tình yêu – ἀγάπη"  # title slide
    assert len(prs.slides) >= 3  # title + one per section
    assert tables and tables[0].cell(0, 0).text == "Tác giả"
    xml = b"".join(
        zipfile.ZipFile(io.BytesIO(data)).read(n) for n in zipfile.ZipFile(io.BytesIO(data)).namelist()
    )
    assert b"biblica:" not in xml


def test_pptx_long_content_splits():
    from pptx import Presentation

    content = "## Many\n\n" + "\n".join(f"- point {k}" for k in range(25))
    prs = Presentation(io.BytesIO(F.make("pptx", "t", content)[0]))
    assert len(prs.slides) == 1 + 3  # title slide + 25 bullets at 10 per slide


def test_pdf():
    if not F.find_fonts():
        pytest.skip("no Unicode font on this machine")
    from pypdf import PdfReader

    data, name, mime = _make("pdf")
    assert data.startswith(b"%PDF") and name.endswith(".pdf") and mime == "application/pdf"
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) == 2  # the --- break starts page 2
    text = "\n".join(p.extract_text() for p in reader.pages)
    norm = " ".join(text.split())
    assert "Giêsu" in norm and "Messia" in norm and "Đức" in norm
    assert GREEK in norm
    assert "Tác giả" in norm  # the table
    assert "biblica:" not in norm and b"biblica:" not in data
    assert b"https://www.vatican.va/archive/" in data  # kept as a link annotation
    assert reader.metadata.title == "Tình yêu – ἀγάπη"


def test_no_font_raises(monkeypatch):
    monkeypatch.setattr(F, "find_fonts", lambda: [])
    with pytest.raises(F.FileError, match="no Unicode font"):
        F.make("pdf", "t", "x")


def test_reader_preview_of_each_format(tmp_path):
    """Owner, 2026-12-07: the Reader shows a made file as its format looks: page images for PDF
    and Word, cells for Excel, slides for PowerPoint."""
    if not F.find_fonts():
        pytest.skip("no Unicode font on this machine (the PDF cannot be made)")
    import chat_files as CF
    files = CF.ChatFiles(tmp_path)
    content = "# Title\n\nA paragraph.\n\n---\n\n## Second\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    ids = {f: files.make({"format": f, "title": "Test", "content": content})["file_id"]
           for f in ("pdf", "docx", "xlsx", "pptx", "html")}
    for f in ("pdf", "docx"):
        pv = files.preview(ids[f])
        assert pv["kind"] == "pages" and pv["n"] >= 1, (f, pv)
        png = files.page_png(ids[f], 1, 600)
        assert png and png[:8] == b"\x89PNG\r\n\x1a\n"
        assert files.page_png(ids[f], pv["n"] + 1, 600) is None
    sh = files.preview(ids["xlsx"])
    assert sh["kind"] == "sheets" and any("1" in r for s in sh["sheets"] for r in s["rows"])
    assert files.preview(ids["pptx"]) == {"kind": "slides"}
    assert files.preview(ids["html"]) == {"kind": "none"}
    assert files.preview("x" * 22) is None


def test_used_space_and_pruning_without_a_new_file(tmp_path, monkeypatch):
    import time

    import chat_files as CF
    files = CF.ChatFiles(tmp_path / "files")
    fid = files.make({"format": "html", "title": "t", "content": "c"}, via="mcp")["file_id"]
    files.make({"format": "html", "title": "t", "content": "c"})
    one = files.used("mcp")
    assert 0 < one == sum(f.stat().st_size for f in (files.root / fid).iterdir())
    monkeypatch.setattr(CF, "KEEP_S", -1)
    stop = files.keep_pruned(every=0.05)
    for _ in range(100):
        if not any(files.root.iterdir()):
            break
        time.sleep(0.05)
    stop.set()
    assert not any(files.root.iterdir())


def test_long_text_with_unclosed_marks_is_quick():
    import time

    import filemaker as FM
    text = "word *a " * 24_000
    t = time.perf_counter()
    runs = FM.inline(text)
    assert time.perf_counter() - t < 15 and "".join(r.text for r in runs) == text
    long = "x " * 6_000 + "**bold** end"
    assert [r.text for r in FM.inline(long) if r.bold] == ["bold"]
