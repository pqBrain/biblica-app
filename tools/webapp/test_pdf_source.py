# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "requests>=2.31", "pypdfium2>=4.30", "pillow>=10"]
# ///
"""Tests for P8.3b: Reader PDFs from one OneDrive/SharePoint folder link, against a fake
SharePoint (tools/webapp/fake_sharepoint.py): listing with subfolders, matching, re-opening
the link on 401/403, Range reads through the sparse cache, whole downloads with the sha256
check, LRU eviction, the page image identical to the local one, and the Settings API.

Run: uv run --with pytest --with requests --with pypdfium2 --with pillow pytest tools/webapp/test_pdf_source.py
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fake_sharepoint as FS  # noqa: E402
import pdf_source as PS  # noqa: E402
import render_worker  # noqa: E402


def make_pdf(path: Path, pages: int = 3, seed: int = 0) -> Path:
    """A real PDF of a few noisy pages (so it spans many Range blocks)."""
    from PIL import Image
    import random
    rnd = random.Random(seed)
    ims = []
    for i in range(pages):
        im = Image.new("RGB", (300, 400), (255, 255, 255))
        px = im.load()
        for _ in range(4000):
            px[rnd.randrange(300), rnd.randrange(400)] = (rnd.randrange(256), i * 60 % 256, 0)
        ims.append(im)
    path.parent.mkdir(parents=True, exist_ok=True)
    ims[0].save(path, "PDF", save_all=True, append_images=ims[1:], resolution=72)
    return path


@pytest.fixture
def share(tmp_path, monkeypatch):
    """A shared folder holding the two book folders (one PDF each), a DOCX, an unmatched PDF,
    and a nested subfolder."""
    root = tmp_path / "share"
    make_pdf(root / "Commentari - Marco" / "Author, A., Mark (2000).pdf", seed=1)
    make_pdf(root / "01.Matteo-Commentari" / "Writer, B., Matthew (1990).pdf", seed=2)
    make_pdf(root / "01.Matteo-Commentari" / "extra" / "Nobody, Z., Unknown (1900).pdf", seed=3)
    (root / "Commentari - Marco" / "notes.docx").write_bytes(b"docx")
    monkeypatch.setenv("BIBLICA_PDF_ALLOW_HOSTS", "127.0.0.1")
    monkeypatch.setattr(PS, "BLOCK", 4096)          # many blocks on a small test PDF
    fake = FS.FakeSharePoint(root).start()
    yield fake, root
    fake.stop()


def ref_for(root: Path, rel: str, book_id: str, size_delta: float = 0.0) -> PS.BookRef:
    p = root / rel
    return PS.BookRef(book_id, rel, round(p.stat().st_size / 1e6, 1) + size_delta,
                      hashlib.sha256(p.read_bytes()).hexdigest())


MARK = "Commentari - Marco/Author, A., Mark (2000).pdf"
MATT = "01.Matteo-Commentari/Writer, B., Matthew (1990).pdf"


# ---------------------------------------------------------------- link and listing

def test_link_allowed_and_masked(monkeypatch):
    monkeypatch.delenv("BIBLICA_PDF_ALLOW_HOSTS", raising=False)
    assert PS.link_allowed("https://contoso-my.sharepoint.com/:f:/g/personal/x/EAbc?e=1")
    assert not PS.link_allowed("http://contoso-my.sharepoint.com/:f:/g/x")        # not https
    assert not PS.link_allowed("https://evil.example.com/sharepoint.com")
    assert not PS.link_allowed("http://127.0.0.1:8790/x")
    m = PS.mask_link("https://contoso-my.sharepoint.com/:f:/g/personal/x/EAbcSECRET?e=Zz9q")
    assert m == "contoso-my.sharepoint.com/…Zz9q" and "SECRET" not in m


def test_open_and_list_recurses(share):
    fake, root = share
    f = PS.SharePointFolder(fake.link)
    lst = f.list_tree()
    assert f.root == FS.ROOT and f.site.endswith(FS.SITE)
    rels = sorted(x.rel for x in lst.files)
    assert rels == sorted([MARK, MATT, "Commentari - Marco/notes.docx",
                           "01.Matteo-Commentari/extra/Nobody, Z., Unknown (1900).pdf"])
    assert lst.folders == 3
    size = {x.rel: x.size for x in lst.files}
    assert size[MARK] == (root / MARK).stat().st_size


def test_download_url_on_an_unopened_folder_is_absolute(share):
    """A listing from the disk cache leaves the folder unopened after a restart: the first
    download URL must still be absolute (was '/_layouts/15/download.aspx?...', MissingSchema)."""
    fake, _ = share
    lst = PS.SharePointFolder(fake.link).list_tree()
    f = next(x for x in lst.files if x.rel == MARK)
    fresh = PS.SharePointFolder(fake.link)            # as after a restart: never opened
    url = fresh.download_url(f)
    assert url.startswith(fake.base) and "/_layouts/15/download.aspx?SourceUrl=" in url
    r = fresh.request(url)
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"


def test_listing_without_cookie_is_refused(share):
    import requests
    fake, _ = share
    r = requests.get(fake.base + FS.SITE + f"/_api/web/GetFolderByServerRelativePath(decodedurl='{FS.ROOT}')/Files")
    assert r.status_code == 403


def test_reopens_link_on_403(share):
    fake, _ = share
    f = PS.SharePointFolder(fake.link)
    f.list_tree()
    assert f.opens == 1
    fake.expire()                                    # the anonymous session ends
    lst = f.list_tree()
    assert f.opens == 2 and len(lst.files) == 4


def test_open_does_not_load_the_folder_page(share):
    """The owner's tenant took 121 s to serve onedrive.aspx: open() stops at its redirect."""
    fake, _ = share
    PS.SharePointFolder(fake.link).list_tree()
    assert fake.count("page") == 0 and fake.count("link") == 1


def test_file_link_is_refused_with_advice(share):
    fake, _ = share
    fake.shared_file = FS.ROOT + "/" + MARK
    f = PS.SharePointFolder(fake.file_link)
    with pytest.raises(ValueError, match=r"shares one file \(Author, A., Mark \(2000\).pdf\), not a folder"):
        f.list_tree()


def test_refused_link_reports_sharing(share):
    fake, _ = share
    f = PS.SharePointFolder(fake.base + "/not-a-share")
    with pytest.raises(PS.AuthError, match="Anyone with the link"):
        f.open()


# ---------------------------------------------------------------- matching

def test_match_by_path_name_and_size(share):
    fake, root = share
    files = PS.SharePointFolder(fake.link).list_tree().files
    refs = [ref_for(root, MARK, "mark1"), ref_for(root, MATT, "matt1"),
            PS.BookRef("gone1", "Commentari - Marco/Missing (1950).pdf", 1.0, None)]
    m = PS.match(refs, files)
    assert m["matched"]["mark1"].rel == MARK and m["how"]["mark1"] == "path"
    assert m["missing"] == ["gone1"]
    assert m["unmatched"] == ["01.Matteo-Commentari/extra/Nobody, Z., Unknown (1900).pdf"]
    assert m["other_files"] == 1
    # moved to another folder: found by file name
    moved = PS.BookRef("mark2", "Other folder/Author, A., Mark (2000).pdf", refs[0].size_mb, None)
    m2 = PS.match([moved], files)
    assert m2["how"]["mark2"] == "name"
    # same name, different size: not matched, counted as a size mismatch
    bad = ref_for(root, MARK, "mark3", size_delta=5.0)
    m3 = PS.match([bad], files)
    assert m3["matched"] == {} and m3["size_mismatch"] == ["mark3"]


def test_match_when_link_is_a_book_folder(share):
    fake, root = share
    files = [PS.RemoteFile(rel="Author, A., Mark (2000).pdf", name="Author, A., Mark (2000).pdf",
                           size=(root / MARK).stat().st_size, server_url="/x/Author, A., Mark (2000).pdf")]
    m = PS.match([ref_for(root, MARK, "mark1")], files)
    assert m["how"]["mark1"] == "path"


# ---------------------------------------------------------------- Range reads

def range_file(fake, root, tmp_path, rel=MARK, **kw):
    folder = PS.SharePointFolder(fake.link)
    lst = folder.list_tree()
    f = next(x for x in lst.files if x.rel == rel)
    cache = PS.PdfCache(tmp_path / "cache")
    part, blocks = cache.ensure_part("b1", f.size)
    return folder, f, cache, PS.RangeBlockFile(folder.download_url(f), folder.cookies(), f.size,
                                                str(part), str(blocks), **kw)


def test_range_reads_exact_bytes_and_caches(share, tmp_path):
    fake, root = share
    data = (root / MARK).read_bytes()
    _, _, cache, rf = range_file(fake, root, tmp_path)
    rf.seek(5000)
    assert rf.read(10000) == data[5000:15000]
    rf.seek(-100, 2)
    assert rf.read(100) == data[-100:]
    n = rf.requests
    assert n >= 2 and all(r for _, r, _ in fake.log if r)             # every download was ranged
    assert {c for k, _, c in fake.log if k == "download"} == {206}
    rf.seek(6000)
    assert rf.read(5000) == data[6000:11000] and rf.requests == n     # served from the cache
    rf.close()
    rf2 = PS.RangeBlockFile(rf.url, {}, rf.size, rf.part, rf.blocks)  # another worker, same cache
    rf2.seek(5000)
    assert rf2.read(10000) == data[5000:15000] and rf2.requests == 0
    rf2.close()


def test_range_auth_error_on_expired_cookie(share, tmp_path):
    fake, root = share
    _, _, _, rf = range_file(fake, root, tmp_path)
    fake.expire()
    with pytest.raises(PS.AuthError):
        rf.read(100)
    rf.close()


def test_range_ignored_by_server_still_reads(share, tmp_path):
    """A server may answer 200 (whole file) to a ranged request: the client slices it."""
    fake, root = share
    data = (root / MARK).read_bytes()

    class NoRange:
        def __init__(self, s):
            self.s = s

        def get(self, url, headers=None, **kw):
            return self.s.get(url, **kw)                # drop the Range header

    folder, f, cache, rf = range_file(fake, root, tmp_path)
    rf.s = NoRange(rf.s)
    rf.seek(9000)
    assert rf.read(3000) == data[9000:12000]
    rf.close()


def test_range_render_identical_to_local(share, tmp_path):
    """The page image read over Range equals the local one, so the bbox overlay lands the same."""
    fake, root = share
    folder, f, cache, rf = range_file(fake, root, tmp_path)
    rf.close()
    spec = {"url": folder.download_url(f), "cookies": folder.cookies(), "size": f.size,
            "part": rf.part, "blocks": rf.blocks}
    remote = render_worker.render(spec, 1, 600)
    local = render_worker.render(str(root / MARK), 1, 600)
    assert remote == local
    assert render_worker.STATS["requests"] >= 1


def test_range_promoted_to_whole_when_complete(share, tmp_path):
    fake, root = share
    folder, f, cache, rf = range_file(fake, root, tmp_path)
    rf.read(f.size)
    rf.close()
    assert cache.part_complete("b1")
    sha = hashlib.sha256((root / MARK).read_bytes()).hexdigest()
    assert cache.promote("b1", sha)
    assert cache.whole("b1").read_bytes() == (root / MARK).read_bytes()


# ---------------------------------------------------------------- PdfSource: whole downloads, cache

def make_source(fake, root, tmp_path, refs=None, **kw):
    cfg = PS.Config(tmp_path / "cfg" / "web.json")
    cfg.save({"pdf_source_link": fake.link, "pdf_source_mode": "auto"})
    refs = refs or [ref_for(root, MARK, "mark1"), ref_for(root, MATT, "matt1")]
    return PS.PdfSource(config=cfg, cache=PS.PdfCache(tmp_path / "cache", **kw), refs=lambda: refs,
                        local_disabled=True)


def test_whole_download_progress_and_sha(share, tmp_path):
    fake, root = share
    src = make_source(fake, root, tmp_path)
    st = src.state("mark1", None)
    assert st["state"] == "remote" and st["total"] == (root / MARK).stat().st_size
    st = src.prepare("mark1", ref_for(root, MARK, "x").sha256)
    assert st["state"] in ("downloading", "cached")
    src.wait("mark1", 10)
    assert src.state("mark1", None)["state"] == "cached"
    assert src.cache.whole("mark1").read_bytes() == (root / MARK).read_bytes()
    assert {c for k, r, c in fake.log if k == "download"} == {200}    # one whole GET


def test_whole_download_rejects_wrong_sha(share, tmp_path):
    fake, root = share
    src = make_source(fake, root, tmp_path)
    src.prepare("mark1", "0" * 64)
    src.wait("mark1", 10)
    st = src.state("mark1", None)
    assert "sha256 differs" in st.get("error", "") and not src.cache.whole("mark1").exists()


def test_big_book_uses_range(share, tmp_path, monkeypatch):
    fake, root = share
    monkeypatch.setattr(PS, "WHOLE_MAX", 1000)          # every test PDF counts as big
    src = make_source(fake, root, tmp_path)
    assert src.state("mark1", None)["state"] == "range"
    assert src.prepare("mark1", None)["state"] == "range"            # no whole download
    spec = src.range_spec("mark1")
    assert Path(spec["part"]).exists() and spec["size"] == (root / MARK).stat().st_size
    assert "FedAuth" in spec["cookies"]


def test_local_first_and_modes(share, tmp_path):
    fake, root = share
    src = make_source(fake, root, tmp_path)
    src.local_disabled = False
    assert src.state("mark1", root / MARK)["state"] == "local"
    src.config.save({"pdf_source_mode": "remote"})
    assert src.state("mark1", root / MARK)["state"] == "remote"
    src.config.save({"pdf_source_mode": "local"})
    assert src.state("mark1", None)["state"] == "none"


def test_cache_lru_cap(tmp_path):
    c = PS.PdfCache(tmp_path / "c", cap=2_500_000)
    c.root.mkdir(parents=True)
    for i, name in enumerate(("a", "b", "c")):
        p = c.whole(name)
        p.write_bytes(os.urandom(1_000_000))
        os.utime(p, (time.time() - 100 + i, time.time() - 100 + i))
    c.touch(c.whole("a"))                                   # a is now the most recent
    assert c.evict() == 1
    assert not c.whole("b").exists() and c.whole("a").exists() and c.whole("c").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode bits; on Windows the installer sets the ACL (P8.5d)")
def test_config_file_is_private(tmp_path):
    cfg = PS.Config(tmp_path / "x" / "web.json")
    cfg.save({"pdf_source_link": "https://t.sharepoint.com/:f:/g/secret"})
    assert stat.S_IMODE(cfg.path.stat().st_mode) == 0o600
    assert cfg.load()["pdf_source_link"].endswith("secret")


# ---------------------------------------------------------------- the web server

@pytest.fixture
def web(share, tmp_path, monkeypatch):
    """The server with an empty library, one fake book whose PDF is only in the shared folder,
    and renders run in-process."""
    fake, root = share
    monkeypatch.setenv("BIBLICA_LIBRARY", str(tmp_path / "lib"))
    import server as W
    W.M.reset()
    sha = hashlib.sha256((root / MARK).read_bytes()).hexdigest()
    book = SimpleNamespace(book_id="mark1", meta={"source": MARK, "sha256": sha, "pages": 3},
                           path=tmp_path / "x.md")
    monkeypatch.setattr(W.M, "resolve", lambda b: book if b == "mark1" else (_ for _ in ()).throw(ValueError("no book")))
    src = make_source(fake, root, tmp_path, refs=[ref_for(root, MARK, "mark1")])
    monkeypatch.setattr(W, "SOURCE", src)

    class InProc(W.Renderer):
        def pool(self):
            class P:
                def submit(self, fn, *a):
                    return SimpleNamespace(result=lambda timeout=None: fn(*a))
            return P()

    monkeypatch.setattr(W, "RENDER", InProc())
    app = W.App(preload=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), W.make_handler(app, None))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield W, f"http://127.0.0.1:{srv.server_address[1]}", fake, root, src
    srv.shutdown()
    W.M.reset()


def call(url, body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    h = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers={**h, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
            return r.status, dict(r.headers), (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, dict(e.headers), (json.loads(raw) if raw.startswith(b"{") else raw)


def test_reader_page_from_shared_folder_whole(web):
    W, base, fake, root, src = web
    code, _, st = call(base + "/api/pdf_state?book=mark1")
    assert code == 200 and st["state"] in ("downloading", "cached")
    code, hdr, png = call(base + "/api/page.png?book=mark1&pdf=2&w=600")
    assert code == 200 and hdr["X-Pdf-Source"] == "cached"
    assert png == W.render_worker.render(str(root / MARK), 1, 600)[0]
    assert call(base + "/api/pdf_state?book=mark1")[2]["state"] == "cached"
    code, _, pdf = call(base + "/api/pdf?book=mark1")
    assert code == 200 and pdf == (root / MARK).read_bytes()


def test_reader_page_over_range_with_reauth(web, monkeypatch):
    W, base, fake, root, src = web
    monkeypatch.setattr(W.PS, "WHOLE_MAX", 1000)
    assert call(base + "/api/pdf_state?book=mark1")[2]["state"] == "range"
    code, hdr, png = call(base + "/api/page.png?book=mark1&pdf=1&w=600")
    assert code == 200 and hdr["X-Pdf-Source"] == "range"
    assert png == W.render_worker.render(str(root / MARK), 0, 600)[0]
    opens = src.folder.opens
    fake.expire()                                          # session ends between two pages
    code, hdr, png = call(base + "/api/page.png?book=mark1&pdf=3&w=600")
    assert code == 200 and src.folder.opens == opens + 1
    assert png == W.render_worker.render(str(root / MARK), 2, 600)[0]
    # the whole PDF is proxied with Range for a big book
    code, hdr, part = call(base + "/api/pdf?book=mark1", headers={"Range": "bytes=0-99"})
    assert code == 206 and part == (root / MARK).read_bytes()[:100]


def test_settings_api_masks_link_and_validates(web):
    W, base, fake, root, src = web
    code, _, s = call(base + "/api/settings")
    assert code == 200 and s["link_set"] and fake.link not in json.dumps(s)
    assert s["link_masked"].endswith(fake.link[-4:])
    code, _, err = call(base + "/api/settings", {"link": "https://example.com/folder"})
    assert code == 400 and "SharePoint" in err["error"]
    code, _, t = call(base + "/api/settings/test", {"link": fake.link})
    assert code == 200 and t["ok"] and t["matched"] == 1 and t["unmatched"] == 2
    assert fake.link not in json.dumps(t)
    code, _, s = call(base + "/api/settings", {"mode": "remote", "cache_gb": 2})
    assert code == 200 and s["mode"] == "remote" and s["cache"]["cap_bytes"] == 2 * 10 ** 9
    code, _, s = call(base + "/api/settings", {"link": ""})
    assert not s["link_set"]


def test_settings_post_refuses_foreign_origin(web):
    W, base, *_ = web
    code, _, err = call(base + "/api/settings", {"link": ""}, headers={"Origin": "https://evil.example"})
    assert code == 403
    req = urllib.request.Request(base + "/api/settings", data=b"link=", headers={"Content-Type": "application/x-www-form-urlencoded"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert e.value.code == 415


def test_no_source_says_so(web):
    W, base, fake, root, src = web
    src.config.save({"pdf_source_link": None})
    src.reset()
    code, _, st = call(base + "/api/pdf_state?book=mark1")
    assert st["state"] == "none" and "Settings" in st["reason"]


# ---------------------------------------------------------------- the owner's real tree (2026-11-27)

def test_match_nfd_names():
    """OneDrive kept macOS NFD names: 28 of 517 accented titles missed before NFC matching."""
    import unicodedata
    name = "Bonnard, P., L'évangile selon Saint Matthieu (1963).pdf"
    f = PS.RemoteFile(rel="00. MATTEO/01.Matteo-Commentari/" + unicodedata.normalize("NFD", name),
                      name=unicodedata.normalize("NFD", name), size=2_000_000, server_url="/x/1")
    m = PS.match([PS.BookRef("b", "01.Matteo-Commentari/" + name, 2.0, None)], [f])
    assert m["how"] == {"b": "path"}


def test_walk_stops_when_every_book_found_and_listing_is_kept(share, tmp_path):
    fake, root = share
    for i in range(30):                                   # unrelated folders, listed last
        (root / f"zz{i:02d} other").mkdir()
        (root / f"zz{i:02d} other" / "x.pdf").write_bytes(b"%PDF")
    src = make_source(fake, root, tmp_path)
    m = src.refresh()
    assert len(m["matched"]) == 2 and src.listing.listed >= 1
    full = PS.SharePointFolder(fake.link).list_tree()
    assert full.complete and full.listed == 34          # root + 2 book folders + extra + 30
    # the listing is reused from disk by a new process (no listing request)
    before = fake.count("api")
    src2 = make_source(fake, root, tmp_path)
    assert len(src2.refresh()["matched"]) == 2 and fake.count("api") == before
    assert fake.link not in src2._listing_path(fake.link).read_text()


def test_walk_lists_commentary_folders_first(share):
    fake, root = share
    for i in range(20):
        (root / f"aa{i:02d} misc").mkdir()
    seen = []
    f = PS.SharePointFolder(fake.link)
    orig = f._folder_page
    f._folder_page = lambda p: (seen.append(p), orig(p))[1]
    f.list_tree(workers=1)
    names = [p.rsplit("/", 1)[-1] for p in seen[1:]]
    first_misc = min(i for i, n in enumerate(names) if n.startswith("aa"))
    assert {"Commentari - Marco", "01.Matteo-Commentari", "extra"} == set(names[:first_misc])


def test_books_added_after_the_listing_are_found_by_listing_again(share, tmp_path, monkeypatch):
    """P5.12c: a data release adds books whose PDFs sit in folders the kept listing never saw
    (a curated `Serie - Vangeli` book lives in a series sub-folder of `03. Commentari`, found by
    file name; `Tieng Viet` is `Tiếng Việt` on OneDrive). The kept listing is made again when
    books are missing and it is older than RELIST_INCOMPLETE; before that it is reused."""
    fake, root = share
    for i in range(130):                                   # unrelated folders, listed last
        (root / f"zz{i:03d} other").mkdir()
        (root / f"zz{i:03d} other" / "x.pdf").write_bytes(b"%PDF")
    refs = [ref_for(root, MARK, "mark1"), ref_for(root, MATT, "matt1")]
    src = make_source(fake, root, tmp_path, refs=refs)
    assert len(src.refresh()["matched"]) == 2 and not src.listing.complete
    # the release adds a series volume and a Vietnamese book, uploaded in new folders
    serie = "03. Commentari/Series X/Rossi, P., Vangelo (2001).pdf"
    viet = "04. Commentari - Vangeli/Tiếng Việt/Nguyễn, A., Tin Mừng (2010).pdf"
    make_pdf(root / serie, seed=4)
    make_pdf(root / viet, seed=5)
    refs += [PS.BookRef("serie1", "Serie - Vangeli/Rossi, P., Vangelo (2001).pdf",
                        round((root / serie).stat().st_size / 1e6, 1), None),
             PS.BookRef("viet1", "Tieng Viet/Nguyễn, A., Tin Mừng (2010).pdf",
                        round((root / viet).stat().st_size / 1e6, 1), None)]
    before = fake.count("api")
    m = src.refresh()                                     # listing is fresh: reused, books wait
    assert m["missing"] == ["serie1", "viet1"] and fake.count("api") == before
    src.listing.at -= PS.RELIST_INCOMPLETE + 1            # older than the retry delay
    m = src.refresh()
    assert not m["missing"] and fake.count("api") > before
    assert m["how"]["serie1"] == "name" and m["how"]["viet1"] == "name"
    # a new process reads the same new listing from disk
    src2 = make_source(fake, root, tmp_path, refs=refs)
    before = fake.count("api")
    assert not src2.refresh()["missing"] and fake.count("api") == before


def test_listing_again_that_fails_keeps_the_older_listing(share, tmp_path, monkeypatch):
    fake, root = share
    src = make_source(fake, root, tmp_path)
    src.refresh()
    src._refs = lambda: [ref_for(root, MARK, "mark1"), PS.BookRef("gone", "Tieng Viet/Nope.pdf", 1.0, None)]
    src.listing.at -= PS.RELIST_MISSING + 1
    monkeypatch.setattr(PS.SharePointFolder, "list_tree", lambda *a, **k: (_ for _ in ()).throw(OSError("net down")))
    m = src.refresh()
    assert "mark1" in m["matched"] and m["missing"] == ["gone"]
    n = fake.count("api")
    assert src.refresh()["missing"] == ["gone"] and fake.count("api") == n      # not again at once
