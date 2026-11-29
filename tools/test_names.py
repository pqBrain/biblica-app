# /// script
# requires-python = ">=3.10"
# dependencies = ["pytest>=8"]
# ///
"""Tests of tools/names.py, the UBKT 2025 tables and the old-form lint (P8.6).

    uv run --with pytest pytest tools/test_names.py

The handbook table (data/names/ubkt-2025.tsv) is not in the public app repo (decision 0070):
the tests that need it skip there; the book table, the curated old forms and the lint of the
curated forms run everywhere.
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import bibleref as B  # noqa: E402
import names as N  # noqa: E402

need_table = pytest.mark.skipif(not N.available(), reason="no data/names/ubkt-2025.tsv")


def rows(p: Path) -> list[dict]:
    with p.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader((ln for ln in f if not ln.startswith("#")), delimiter="\t"))


# ---------------------------------------------------------------- the handbook table

@need_table
def test_table_shape():
    rs = rows(N.table_path())
    assert len(rs) == 4947                      # 5,862 docx rows, 915 repeated copies merged
    assert len({r["id"] for r in rs}) == len(rs)
    assert sum(1 for r in rs if not r["ubkt"]) == 1          # Bết A-nát: UBKT cell empty
    assert sum(1 for r in rs if r["ref_book"]) == len(rs)    # every entry has a first reference
    assert all(r["cgkpv"] for r in rs)
    first = rs[0]
    assert (first["ubkt"], first["cgkpv"], first["ref_book"], first["ref"]) == ("Ả Rập", "Ả-rập", "2 Sb", "9,14")


@need_table
def test_rows_for_a_human_look_are_flagged():
    rs = rows(N.table_path())
    differ = [r for r in rs if "copy_differs" in r["flags"]]
    assert len(differ) == 6
    assert all(r["dup_rows"] for r in differ)


@need_table
@pytest.mark.parametrize("form,want", [
    ("Gia-cô-bê", "Giacôbê"), ("gia cô bê", "Giacôbê"), ("Giacobe", "Giacôbê"), ("James", "Giacôbê"),
    ("Phao-lô", "Phaolô"), ("Paul", "Phaolô"), ("Paulus", "Phaolô"),
    ("Giê-su", "Giêsu"), ("Jesus", "Giêsu"), ("Ιησους", "Giêsu"), ("Ἰησοῦς", "Giêsu"),
    ("Mát-thêu", "Matthêu"), ("Matthieu", "Matthêu"), ("Mác-cô", "Marcô"),
    ("Ả-rập", "Ả Rập"), ("A-vát-đôn", "Abadđon"), ("Abaddon", "Abadđon"),
    ("Giê-ru-sa-lem", "Giêrusalem"), ("Ít-ra-en", "Israel"), ("Na-da-rét", "Nazaret"),
    ("Đa-vít", "Đavid"), ("Đavít", "Đavid"), ("Máccô", "Marcô"),
])
def test_to_ubkt(form, want):
    assert N.to_ubkt(form) == want


@need_table
def test_unknown_name():
    assert N.to_ubkt("Zzyzx") is None
    assert N.lookup("") == []


@need_table
def test_homonyms_keep_their_reference():
    ms = N.lookup("Giu-đa")
    assert len(ms) >= 10
    assert all(m.entry.first_ref for m in ms)
    assert len({m.entry.homonym for m in ms}) == len(ms)


@need_table
def test_ambiguity_resolved_by_reference():
    # two persons "Ê-li-a" with different UBKT forms: the prophet (2 V) and Êliab (Gđt 8,1)
    assert {m.entry.ubkt for m in N.lookup("Ê-li-a")} == {"Êlia", "Êliab"}
    assert N.to_ubkt("Ê-li-a") == "Êlia"
    assert N.to_ubkt("Ê-li-a", ref="Gđt 8,1") == "Êliab"
    assert N.to_ubkt("Ê-li-a", ref="Jdt") == "Êliab"
    assert N.to_ubkt("Ê-li-a", ref="2 V 1,12") == "Êlia"


@need_table
def test_gentilic_only_when_nothing_else():
    assert N.to_ubkt("Na-da-rét") == "Nazaret"          # not "Người Nazaret"


@need_table
def test_find_in_text_and_glossary():
    t = "Ông Phao-lô viết cho Ti-mô-thê ở Ê-phê-xô; Giêsu ở Ca-phác-na-um."
    sp = N.find_in_text(t)
    assert [(s.text, s.ubkt, s.old) for s in sp] == [
        ("Phao-lô", "Phaolô", True), ("Ti-mô-thê", "Timôthê", True), ("Ê-phê-xô", "Êphêsô", True),
        ("Giêsu", "Giêsu", False), ("Ca-phác-na-um", "Capharnaum", True)]
    assert N.glossary_line("Thánh Phao-lô và James ở Galilee") == "Phao-lô → Phaolô; James → Giacôbê; Galilee → Galilê"


@need_table
@pytest.mark.parametrize("text", [
    "Các nhà chú giải nói gì về hạt giống tự mọc?", "Tin Mừng nói gì về Nước Trời?",
    "Những người nghèo khó được gọi là có phúc.", "Theo các tác giả, ý nghĩa là gì?",
])
def test_no_glossary_for_common_vietnamese_words(text):
    assert N.glossary_line(text) == ""


# ---------------------------------------------------------------- books and abbreviations

def test_book_table_parses_in_bibleref():
    bt = N.book_table()
    assert len(bt) == 73
    for abbr, r in bt.items():
        for txt, want in ((f"{abbr} 1,1", f"{r['osis']}.1.1"), (f"(x. {abbr} 1,2-3)", f"{r['osis']}.1.2-{r['osis']}.1.3")):
            got = [x.key() for x in B.find_refs(txt, "vi")]
            assert want in got, (txt, got)
        assert f"{r['osis']}.1.1" in [x.key() for x in B.query_refs(f"{abbr} 1,1", "vi")]


def test_old_abbreviations_still_parse():
    assert [x.key() for x in B.find_refs("Ov 1,1", "vi")] == ["Obad.1.1"]
    assert [x.key() for x in B.find_refs("Ôv 1,1", "vi")] == ["Obad.1.1"]


def test_vietnamese_tt_is_following_verses():
    r = B.find_refs("x. 2 Sb 16,7tt và St 1,2 tt.", "vi")
    assert [x.key() for x in r] == ["2Chr.16.7", "Gen.1.2"]
    assert all(x.ff for x in r)


@need_table
def test_handbook_references_parse():
    rs = rows(N.table_path())
    ok = 0
    for r in rs:
        got = B.find_refs(f"{r['ref_book']} {r['ref']}", "vi")
        ok += bool(got) and got[0].key().split(".")[0] == N._osis_of(r["ref_book"])
    # 12 do not: Greek Esther verse letters past d (Et 1,1r), verses past the chapter end
    # (1 Sb 4,47; Is 29,1-27), a chapter alone (Hc 27) and a handbook typo (1 St 8,37).
    assert ok >= len(rs) - 12, ok


def test_web_ui_book_table_matches():
    js = (HERE / "webapp" / "static" / "text.js").read_text(encoding="utf-8")
    m = re.search(r"export const BOOK_VI = \{([^}]*)\}", js)
    got = dict(re.findall(r"'?(\w+)'?: '([^']+)'", m.group(1)))
    assert got == {r["osis"]: a for a, r in N.book_table().items()}


# ---------------------------------------------------------------- the old-form lint

def test_curated_old_forms_point_to_ubkt_forms():
    rs = rows(N.OLD_FORMS)
    assert len(rs) >= 60
    if N.available():
        for r in rs:
            assert N.is_ubkt(r["ubkt"]), r
            assert not N.is_ubkt(r["old"]), r


def test_scan_finds_old_forms():
    t = "Tin Mừng Máccô và Mátthêu; ông Phi-e-rơ."
    assert [(o, n) for _, o, n in N.scan(t)] == [("Máccô", "Marcô"), ("Mátthêu", "Matthêu"), ("Phi-e-rơ", "Phêrô")]
    if N.available():
        assert ("Phao-lô", "Phaolô") in [(o, n) for _, o, n in N.scan("thánh Phao-lô")]
    assert N.scan("Tin Mừng Marcô và Matthêu, thánh Phaolô") == []


# Vietnamese text of the app and the docs: interface strings, chat and MCP prompts, the
# installer and tray, the Vietnamese guides and release notes.
LINTED = [
    "tools/webapp/static/**/*.js", "tools/webapp/static/*.html", "tools/webapp/chat_prompt.md",
    "tools/webapp/chat.py", "tools/biblica_mcp.py", "tools/release/*.ps1", "tools/release/*.tmpl",
    "tools/release/*.md", "tools/release/tray/*", "tools/release/setup/*", "docs/*.vi.md",
    "docs/release-notes.md", "docs/adding-books.md",
]


def linted_files() -> list[Path]:
    out = []
    for g in LINTED:
        out += [p for p in ROOT.glob(g) if p.is_file()]
    return sorted(set(out))


# Old forms a file names on purpose, as an example of input (the `names` tool docstring).
ALLOWED = {"tools/biblica_mcp.py": {"Gia-cô-bê"}}


def test_no_old_name_forms_in_vietnamese_text():
    files = linted_files()
    assert files
    bad = []
    for p in files:
        t = p.read_text(encoding="utf-8", errors="replace")
        for off, old, new in N.scan(t):
            if old in ALLOWED.get(p.relative_to(ROOT).as_posix(), ()):
                continue
            bad.append(f"{p.relative_to(ROOT)}:{t.count(chr(10), 0, off) + 1}: {old} → {new}")
    assert not bad, "old name forms (use the UBKT 2025 form):\n" + "\n".join(bad)
