# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8"]
# ///
"""The Reader's /api/read (server.py): a link without a page opens the book at its start, and the
text of a long page or of long DOCX lines comes whole.

    uv run --with pytest python -m pytest tools/webapp/test_fix_reader.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as W  # noqa: E402

PDF, DOCX = "aaaa00000001", "bbbb00000002"


def _front(**kw) -> str:
    return "---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in kw.items()) + "---\n\n"


@pytest.fixture
def app(monkeypatch, tmp_path):
    d = tmp_path / "Commentari - Marco"
    d.mkdir()
    long_page = "\n\n".join(f"Capoverso {i}: " + "il seme cresce da sé " * 20 for i in range(60))
    (d / "Rossi, A., Marco (2001).pdf.md").write_text(
        _front(book_id=PDF, author=["Rossi, A."], title="Marco", year="2001", lang="it", gospel=["Mark"],
               source="Commentari - Marco/Rossi, A., Marco (2001).pdf")
        + f"<!-- p. 10 | pdf 12 -->\nIl seme.\n\n<!-- p. 11 | pdf 13 -->\n{long_page}\n\n<!-- p. 12 | pdf 14 -->\nFine.\n",
        encoding="utf-8")
    (d / "Nguyen, B., Mark (2022) VIET.docx.md").write_text(
        _front(book_id=DOCX, author=["Nguyen, B."], title="Mark", year="2022", lang="vi", gospel=["Mark"],
               kind="docx", source="Commentari - Marco/Nguyen, B., Mark (2022) VIET.docx")
        + "\n\n".join(f"Đoạn {i}. " + "Chúa Giêsu nói về hạt giống " * 30 for i in range(1, 200)) + "\n", encoding="utf-8")
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path))
    monkeypatch.setenv("BIBLICA_CATALOG", str(tmp_path / "no-catalog.sqlite"))
    W.M.reset()
    yield W.App(preload=False)
    W.M.reset()


def test_a_link_without_a_page_opens_the_book_at_its_start(app):
    r = app.read({"book": PDF})
    assert "error" not in r, r
    assert r["pages"][0]["pdf_page"] == 12 and r["next"] == 13
    r = app.read({"book": DOCX})
    assert "error" not in r, r
    assert r["pageless"] is True and r["markdown"].startswith("Đoạn 1.")       # not the file's front matter
    assert r["prev_line"] is None and r["next_line"]


def test_a_page_asked_of_a_docx_opens_it_at_its_start(app):
    # the citation box links every library book with pdf=1 (citations.js); a DOCX has no pages
    r = app.read({"book": DOCX, "pdf": "1"})
    assert "error" not in r, r
    assert r["pageless"] is True and r["markdown"].startswith("Đoạn 1.")


def test_a_page_the_book_does_not_have_is_still_an_error(app):
    assert "not in this book" in app.read({"book": PDF, "pdf": "99"})["error"]
    assert "not found" in app.read({"book": PDF, "printed": "99"})["error"]


def test_docx_windows_hold_every_line_they_name(app):
    lines, _ = W.M.load(W.M.resolve(DOCX).path)
    seen, line = lines.index("---", 1) + 1, "1"
    while line:
        r = app.read({"book": DOCX, "line": line})
        a, z = r["lines"]
        assert a == seen + 1
        assert r["markdown"] == "\n".join(lines[a - 1:z]).strip("\n")
        seen, line = z, str(r["next_line"] or "")
    assert seen == len(lines)


def test_a_line_past_the_end_shows_the_end(app):
    # an old link into a DOCX that has been made again, shorter
    r = app.read({"book": DOCX, "line": "99999"})
    assert r["lines"][0] <= r["lines"][1] == r["n_lines"] and "Đoạn 199." in r["markdown"]


def test_a_long_page_comes_whole(app):
    pg = app.read({"book": PDF, "pdf": "13"})["pages"][0]
    assert "Capoverso 0:" in pg["markdown"] and "Capoverso 59:" in pg["markdown"]
    assert "Fine." not in pg["markdown"] and not pg.get("truncated")


def test_the_notes_of_a_citation_have_their_vietnamese_words(app, tmp_path):
    """The citation box shows the server's warning and note through tr(): i18n.js has them."""
    vi = (Path(W.__file__).parent / "static" / "i18n.js").read_text(encoding="utf-8")
    said = {app.cite(q).get(k) for q in ({"book": DOCX}, {"book": PDF, "pdf": "12"}, {"book": PDF, "pdf": "99"})
            for k in ("warning", "note")} - {None}
    assert len(said) == 3
    assert [s for s in said if f"'{s}':" not in vi] == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
