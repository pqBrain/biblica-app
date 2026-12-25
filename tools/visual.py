"""The visuals of the Verse workspace: the places of a passage on a map, its cross references and
its Gospel parallels. Reads data/viz/ (built by tools/corpus/build_viz.py from open data,
data/viz/README.md) and data/parallels.csv. Standard library only: the web server imports it.

Verses are packed as book index (BA.ORDER, from 1) * 1,000,000 + chapter * 1000 + verse.
"""
from __future__ import annotations

import bisect
import csv
import json
import re
from functools import lru_cache
from pathlib import Path

import bible_align as BA
import names as N
import viz_genealogy as G
import viz_timeline as T

DATA = Path(__file__).resolve().parents[1] / "data"
VIZ = DATA / "viz"
GOSPELS = ("Matt", "Mark", "Luke", "John")
MAX_XREFS = 300
MAX_PLACES = 80
GENERIC = {"East", "North", "South", "West", "River"}   # a direction or a bare word: nothing to put on a map


def _key(b: str, c: int, v: int) -> int:
    return (BA.ORDER.index(b) + 1) * 1_000_000 + c * 1000 + v


def _osis(k: int) -> str:
    return f"{BA.ORDER[k // 1_000_000 - 1]}.{k // 1000 % 1000}.{k % 1000}"


@lru_cache(maxsize=1)
def _xrefs() -> tuple[list[int], list[tuple[int, int, int]]]:
    """(source verses, [(target first, target last, votes)]), both sorted by source verse."""
    src, rows = [], []
    for p in sorted(VIZ.glob("xref-*.tsv")):
        with p.open(encoding="ascii") as f:
            for line in f:
                a, b, c, v = map(int, line.split("\t"))
                src.append(a)
                rows.append((b, c, v))
    return src, rows


@lru_cache(maxsize=1)
def _places() -> list:
    return json.loads((VIZ / "places.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _place_names() -> dict[str, str]:
    """Source name -> Vietnamese label, for the names whose spelling the handbook lookup misses.
    place_names.tsv: source, Vietnamese generic word or nothing, handbook entry ids joined by "+"
    ("a" after an id: its second form). The names themselves stay in the handbook table, which is
    not public (decision 0070); without it this is empty and the map shows the source's names."""
    forms = {}
    for e in N.load().entries:
        forms[e.id], forms[e.id + "a"] = e.ubkt, e.ubkt_alt
    out = {}
    for line in (VIZ / "place_names.tsv").read_text(encoding="utf-8").splitlines():
        en, generic, ids = line.split("\t")
        words = [(forms.get(i) or "").split(" (")[0] for i in ids.split("+")]
        if all(words):
            out[en] = " ".join(filter(None, [generic, *words]))
    return out


@lru_cache(maxsize=1)
def books() -> list[list]:
    """[osis, chapters] of the 73 books of the Catholic canon, in its order."""
    n: dict[str, int] = {}
    with (DATA / "bible_versification.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            n[r["book"]] = max(n.get(r["book"], 0), int(r["chapter"]))
    return [[b, n[b]] for b in BA.OT + BA.NT]


def map_data() -> dict:
    return json.loads((VIZ / "map.json").read_text(encoding="utf-8"))


def _label(p: dict) -> str:
    """The Vietnamese name of the UBKT handbook, when the handbook table is there."""
    return (_place_names().get(p["en"])
            or N.to_ubkt(p["en"], p["verses"][0].split(".")[0], columns=("english",)) or p["en"])


@lru_cache(maxsize=2)
def _all_places(table: str) -> list[dict]:
    out = [{"en": name, "lon": lon, "lat": lat, "score": score, "type": kind,
            "verses": [_osis(k) for k in verses[:12]], "n": len(verses)}
           for name, lon, lat, score, kind, verses in _places() if name not in GENERIC]
    for p in out:
        p["name"] = _label(p)
    return sorted(out, key=lambda p: (-p["n"], p["en"]))


def catalogue(kind: str) -> dict:
    """Everything one view can show, for browsing without knowing a passage."""
    if kind == "map":
        return {"places": _all_places(str(N.table_path() or ""))}
    if kind == "gen":
        return {"people": G.catalogue()}
    if kind == "time":
        return {"timeline": T.catalogue()}
    if kind == "par":
        return {"parallels": _parallels(), "books": books()}
    if kind == "xref":
        return {"books": [b for b in books() if b[0] not in BA.DEUTERO]}
    return {"error": f"no catalogue {kind}"}


def person(pid: str) -> dict:
    found = G.person(pid)
    return {"genealogy": found, "deutero": False} if found else {"error": f"no person {pid}"}


def places(lo: int, hi: int) -> tuple[list[dict], int]:
    out = []
    for name, lon, lat, score, kind, verses in _places():
        if name in GENERIC:
            continue
        i = bisect.bisect_left(verses, lo)
        hit = verses[i:bisect.bisect_right(verses, hi)]
        if hit:
            out.append((hit, {"en": name, "lon": lon, "lat": lat, "score": score, "type": kind,
                              "verses": [_osis(k) for k in hit[:12]], "n": len(hit)}))
    out.sort(key=lambda p: (p[0][0], p[1]["en"]))
    shown = [p for _, p in out[:MAX_PLACES]]
    for p in shown:
        p["name"] = _label(p)
    return shown, len(out)


def xrefs(lo: int, hi: int) -> dict:
    """The targets of the passage's verses, votes summed per target, best first; targets inside
    the passage itself are left out."""
    src, rows = _xrefs()
    votes: dict[tuple[int, int], list] = {}
    for i in range(bisect.bisect_left(src, lo), bisect.bisect_right(src, hi)):
        a, b, v = rows[i]
        if lo <= a and b <= hi:
            continue
        t = votes.setdefault((a, b), [0, src[i]])
        t[0] += v
    top = sorted(votes.items(), key=lambda kv: (-kv[1][0], kv[0]))
    items = []
    for (a, b), (v, frm) in top[:MAX_XREFS]:
        to = _osis(a) + (f"-{_osis(b)}" if b != a else "")
        items.append({"to": to, "from": _osis(frm), "votes": v})
    return {"total": len(top), "items": items}


def _span(part: str) -> tuple[int, int] | None:
    ends = []
    for x in part.split("-"):
        m = re.fullmatch(r"(\w+)\.(\d+)\.(\d+)", x.strip())
        if not m:
            return None
        ends.append(_key(m[1], int(m[2]), int(m[3])))
    return ends[0], ends[-1]


@lru_cache(maxsize=1)
def _parallels() -> list[dict]:
    vi = dict(line.split("\t") for line in (VIZ / "parallels_vi.tsv").read_text(encoding="utf-8").splitlines())
    with (DATA / "parallels.csv").open(encoding="utf-8", newline="") as f:
        return [{"id": r["id"], "title": r["title"], "title_vi": vi.get(r["id"], r["title"]),
                 **{g: [p for p in (r[g] or "").split(";") if p] for g in GOSPELS}}
                for r in csv.DictReader(f)]


def parallels(book: str, lo: int, hi: int) -> list[dict]:
    if book not in GOSPELS:
        return []
    return [r for r in _parallels()
            if any((s := _span(p)) and s[0] <= hi and lo <= s[1] for p in r[book])]


def visual(book: str, a: tuple[int, int], z: tuple[int, int]) -> dict:
    """Everything the visuals show for verses a..z (chapter, verse) of one book."""
    if book not in BA.OT + BA.NT:
        return {"error": f"no visuals for {book}"}
    lo, hi = _key(book, *a), _key(book, *z)
    shown, n = places(lo, hi)
    return {"places": shown, "places_total": n, "xrefs": xrefs(lo, hi), "parallels": parallels(book, lo, hi),
            "genealogy": G.genealogy(book, lo, hi), "timeline": T.timeline(book, lo, hi),
            "books": books(), "deutero": book in BA.DEUTERO}
