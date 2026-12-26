import sqlite3

import media
import pytest


def pack(path, version, tile):
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE tiles(z INTEGER, x INTEGER, y INTEGER, data BLOB, PRIMARY KEY(z, x, y));
        CREATE TABLE photos(key TEXT PRIMARY KEY, small BLOB, large BLOB, author TEXT, license TEXT, source TEXT, about TEXT);""")
    db.executemany("INSERT INTO meta VALUES (?,?)", [("version", version), ("zoom", "13")])
    db.execute("INSERT INTO tiles VALUES (4, 9, 6, ?)", (tile,))
    db.execute("INSERT INTO photos VALUES ('Zion@1', x'ffd8', x'ffd9', 'A', 'CC-BY-4.0', 'https://example.org/p', 'a hill')")
    db.commit()
    db.close()


def test_without_a_pack_the_page_is_told_so(monkeypatch, tmp_path):
    for path in ("", str(tmp_path / "none.sqlite")):
        monkeypatch.setenv("BIBLICA_VIZ_MEDIA", path)
        assert media.info() == {"on": False}
        with pytest.raises(FileNotFoundError):
            media.tile({"z": "4", "x": "9", "y": "6"})
    (tmp_path / "junk").write_bytes(b"not a database")
    monkeypatch.setenv("BIBLICA_VIZ_MEDIA", str(tmp_path / "junk"))
    assert media.info() == {"on": False}


def test_the_pack_is_read_and_a_new_file_is_picked_up(monkeypatch, tmp_path):
    path = tmp_path / "pack.sqlite"
    pack(path, "one", b"\xff\xd8first")
    monkeypatch.setenv("BIBLICA_VIZ_MEDIA", str(path))
    assert media.info() == {"on": True, "v": "one", "zoom": 13, "photos": {"Zion@1": ["A", "CC-BY-4.0", "https://example.org/p", "a hill"]}}
    assert media.tile({"z": "4", "x": "9", "y": "6"}) == b"\xff\xd8first"
    assert media.photo({"key": "Zion@1", "size": "large"}) == b"\xff\xd9"
    with pytest.raises(ValueError):
        media.tile({"z": "4; DROP TABLE tiles", "x": "9", "y": "6"})
    with pytest.raises(FileNotFoundError):
        media.tile({"z": "9" * 30, "x": "9", "y": "6"})
    pack(tmp_path / "next.sqlite", "two", b"\xff\xd8second")
    (tmp_path / "next.sqlite").replace(path)
    assert media.info()["v"] == "two"
    assert media.tile({"z": "4", "x": "9", "y": "6"}) == b"\xff\xd8second"
