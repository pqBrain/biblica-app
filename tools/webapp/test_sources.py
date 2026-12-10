"""Tests of the Library sources API (tools/webapp/sources.py, P5.11)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sources as SRC  # noqa: E402

MAP = {"version": 1, "survey_date": "2026-12-04", "statuses": ["done", "not_started"],
       "tree": {"n": "BIBLICA", "size": 30, "count": 3, "st": {"done": 1, "not_started": 2},
                "dirs": [{"n": "A", "size": 20, "count": 2, "st": {"done": 1, "not_started": 1}, "dirs": [],
                          "files": [["x.pdf", 10, "2026-01-01", "done", 1, "F/x.pdf"],
                                    ["y.pdf", 10, "2026-01-02", "not_started", 0]]}],
                "files": [["z.doc", 10, "2026-01-03", "not_started", 0]]}}


@pytest.fixture()
def root(tmp_path):
    p = tmp_path / SRC.REL
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(MAP))
    return tmp_path


def test_root_and_drill(root):
    d = SRC.query([root], {})
    assert d["available"] and d["node"]["count"] == 3 and d["dirs"][0]["name"] == "A"
    assert d["files"][0]["name"] == "z.doc" and d["crumbs"] == ["BIBLICA"]
    a = SRC.query([root], {"path": "A"})
    assert a["crumbs"] == ["BIBLICA", "A"] and len(a["files"]) == 2
    assert a["files"][0] == {"name": "x.pdf", "size": 10, "mtime": "2026-01-01", "status": "done",
                             "cloud": True, "book": "F/x.pdf"}


def test_status_filter(root):
    d = SRC.query([root], {"path": "A", "status": "done"})
    assert [f["name"] for f in d["files"]] == ["x.pdf"] and d["files_total"] == 1
    top = SRC.query([root], {"status": "done"})
    assert top["files"] == [] and [x["name"] for x in top["dirs"]] == ["A"]


def test_missing_folder_and_no_map(root, tmp_path_factory):
    with pytest.raises(FileNotFoundError):
        SRC.query([root], {"path": "nope"})
    assert SRC.query([tmp_path_factory.mktemp("empty")], {})["available"] is False


def test_book_ids_and_index(root):
    """P8.26: a map file carries the OCR queue's book id (7th field, or the triage table's), and
    ?index=1 lists every such book with its folder path, for the Nguồn sách tree."""
    (root / SRC.BOOKS).parent.mkdir(parents=True)
    (root / SRC.BOOKS).write_text("book_id,folder,file\nabc123def456,F,x.pdf\n")
    a = SRC.query([root], {"path": "A"})
    assert a["files"][0]["id"] == "abc123def456" and "id" not in a["files"][1]
    ix = SRC.query([root], {"index": "1"})
    assert ix["available"] and ix["books"] == {"abc123def456": ["A", "done"]}
