# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "zstandard>=0.22", "requests>=2.31"]
# ///
"""Tests for tools/webapp/lazy_books.py (P8.33): book JSON fetched on demand, with a fake
fetcher (no network), then over the fake SharePoint share link.

Run: uv run --with pytest --with zstandard --with requests pytest tools/webapp/test_lazy_books.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import threading
import time
from pathlib import Path

import pytest
import zstandard

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lazy_books as LB  # noqa: E402

REL = "build/books/0123456789ab.json"


def make_release(tmp_path: Path, books: dict[str, bytes]) -> tuple[Path, Path, Path]:
    """(install root, data folder <install>/data/versions/<v>, published folder with books/)."""
    inst, pub = tmp_path / "Biblica", tmp_path / "od"
    data = inst / "data" / "versions" / "2026.12.14.1"
    data.mkdir(parents=True)
    recs = []
    for rel, raw in books.items():
        z = zstandard.ZstdCompressor(level=3).compress(raw)
        sha = hashlib.sha256(raw).hexdigest()
        obj = f"books/{sha[:2]}/{sha}.json.zst"
        (pub / obj).parent.mkdir(parents=True, exist_ok=True)
        (pub / obj).write_bytes(z)
        recs.append({"path": rel, "size": len(raw), "sha256": sha, "obj": obj, "obj_size": len(z),
                     "obj_sha256": hashlib.sha256(z).hexdigest(), "codec": "zstd"})
    (data / "manifest.json").write_text(json.dumps({"data_version": "2026.12.14.1", "books": recs}))
    (inst / "install.json").write_text(json.dumps({"data_source": str(pub)}))
    return inst, data, pub


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("BIBLICA_INSTALL_ROOT", "BIBLICA_BOOKS_SOURCE", "BIBLICA_BOOKS_CACHE"):
        monkeypatch.delenv(k, raising=False)


class CountingFetcher:
    def __init__(self, src: str, delay: float = 0.0, fail: bool = False):
        self.src, self.delay, self.fail, self.calls = Path(src), delay, fail, []

    def __call__(self, rel: str) -> bytes:
        self.calls.append(rel)
        time.sleep(self.delay)
        if self.fail:
            raise TimeoutError("offline")
        return (self.src / rel).read_bytes()


def store_with(fetchers: list, **kw) -> LB.LazyBooks:
    def factory(src):
        fetchers.append(CountingFetcher(src, **kw))
        return fetchers[-1]
    return LB.LazyBooks(fetcher_factory=factory)


def test_fetch_once_then_from_the_cache(tmp_path):
    raw = json.dumps({"pages": [{"pdf_page": 1, "blocks": []}]}).encode()
    inst, data, _ = make_release(tmp_path, {REL: raw})
    fs: list = []
    st = store_with(fs)
    assert st.cache_dir(data) == inst / "data" / "books"         # the sync target's books/
    assert st.read(data, REL) == raw
    cached = inst / "data" / "books" / f"{hashlib.sha256(raw).hexdigest()}.json.zst"
    assert cached.is_file() and zstandard.ZstdDecompressor().decompress(cached.read_bytes()) == raw
    assert LB.LazyBooks(fetcher_factory=lambda s: pytest.fail("fetched again")).read(data, REL) == raw
    assert len(fs[0].calls) == 1
    assert st.read(data, "build/books/not-listed.json") is None


def test_local_json_and_zst_win(tmp_path):
    inst, data, _ = make_release(tmp_path, {REL: b'{"pages": []}'})
    st = LB.LazyBooks(fetcher_factory=lambda s: pytest.fail("no fetch for a local file"))
    (data / "build" / "books").mkdir(parents=True)
    (data / "build/books/0123456789ab.json.zst").write_bytes(zstandard.ZstdCompressor().compress(b'{"z": 1}'))
    assert st.read(data, REL) == b'{"z": 1}'
    (data / REL).write_bytes(b'{"plain": 1}')
    assert st.read(data, REL) == b'{"plain": 1}'


def test_one_fetch_per_book_across_threads(tmp_path):
    raw = b'{"pages": [' + b'{"pdf_page": 1},' * 2000 + b'{}]}'
    _, data, _ = make_release(tmp_path, {REL: raw})
    fs: list = []
    st = store_with(fs, delay=0.3)
    out = []
    ts = [threading.Thread(target=lambda: out.append(st.read(data, REL))) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert out == [raw] * 8 and sum(len(f.calls) for f in fs) == 1


def test_offline_returns_none_and_retries_later(tmp_path):
    raw = b'{"pages": []}'
    _, data, _ = make_release(tmp_path, {REL: raw})
    fs: list = []
    st = store_with(fs, fail=True)
    st.retry_s = 0.2
    assert st.read(data, REL) is None
    assert st.read(data, REL) is None and len(fs[0].calls) == 1     # not tried again at once
    time.sleep(0.25)
    fs[0].fail = False
    assert st.read(data, REL) == raw and len(fs[0].calls) == 2


def test_object_that_does_not_match_the_manifest_is_refused(tmp_path):
    raw = b'{"pages": []}'
    _, data, pub = make_release(tmp_path, {REL: raw})
    rec = json.loads((data / "manifest.json").read_text())["books"][0]
    (pub / rec["obj"]).write_bytes(zstandard.ZstdCompressor().compress(b'{"evil": 1}'))
    st = store_with([])
    assert st.read(data, REL) is None
    assert not any((data.parents[1] / "books").glob("*.json.zst"))   # nothing cached


def test_damaged_cache_is_fetched_again(tmp_path):
    raw = b'{"pages": [1, 2, 3]}'
    inst, data, _ = make_release(tmp_path, {REL: raw})
    c = inst / "data" / "books" / f"{hashlib.sha256(raw).hexdigest()}.json.zst"
    c.parent.mkdir(parents=True)
    c.write_bytes(b"not zstd")
    fs: list = []
    assert store_with(fs).read(data, REL) == raw and len(fs[0].calls) == 1


def test_no_source_and_overrides(tmp_path, monkeypatch):
    raw = b'{"pages": []}'
    inst, data, pub = make_release(tmp_path, {REL: raw})
    (inst / "install.json").write_text("{}")
    assert store_with([]).read(data, REL) is None                 # no data_source: no overlay
    monkeypatch.setenv("BIBLICA_BOOKS_SOURCE", str(pub))
    monkeypatch.setenv("BIBLICA_BOOKS_CACHE", str(tmp_path / "cache"))
    assert LB.LazyBooks().read(data, REL) == raw                  # the real Fetcher on a folder
    assert any((tmp_path / "cache").glob("*.json.zst"))


def test_fetch_through_a_share_link(tmp_path, monkeypatch):
    import fake_sharepoint as FS
    raw = json.dumps({"pages": [{"pdf_page": 7, "blocks": [{"bbox": [1, 2, 3, 4]}]}]}).encode()
    inst, data, pub = make_release(tmp_path, {REL: raw})
    monkeypatch.setenv("BIBLICA_PDF_ALLOW_HOSTS", "127.0.0.1")
    sp = FS.FakeSharePoint(pub).start()
    try:
        (inst / "install.json").write_text(json.dumps({"data_source": sp.link}))
        st = LB.LazyBooks()
        assert st.read(data, REL) == raw and st.fetched == 1
    finally:
        sp.stop()
