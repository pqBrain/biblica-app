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
    for p in sorted(VIZ.glob("xref-*.tsv"), key=lambda p: int(p.stem.split("-")[1])):
        with p.open(encoding="ascii") as f:
            for line in f:
                source, _, targets = line.rstrip("\n").partition("\t")
                a = int(source)
                for cell in targets.split(","):
                    span, votes = cell.split(" ")
                    b, _, c = span.partition("-")
                    src.append(a)
                    rows.append((int(b), int(c or b), int(votes)))
    return src, rows


# verses of the books the cross-reference data lacks, to give them their width on the axis
DEUTERO_VERSES = {"Tob": 244, "Jdt": 339, "1Macc": 924, "2Macc": 555, "Wis": 436, "Sir": 1388, "Bar": 213}
BUCKETS = 600       # places along the axis of the whole-Bible picture


@lru_cache(maxsize=1)
def _sizes() -> dict[tuple[int, int], int]:
    """{(book index from 1, chapter): verses}, the last verse the cross references know of."""
    src, rows = _xrefs()
    out: dict[tuple[int, int], int] = {}
    for k in set(src).union(*((a, b) for a, b, _ in rows)):
        at = (k // 1_000_000, k // 1000 % 1000)
        out[at] = max(out.get(at, 0), k % 1000)
    return out


def _chapters(osis: str, n: int) -> list[int]:
    i = BA.ORDER.index(osis) + 1
    missing = round(DEUTERO_VERSES[osis] / n) if osis in DEUTERO_VERSES else 1
    return [_sizes().get((i, c), missing) for c in range(1, n + 1)]


@lru_cache(maxsize=1)
def xref_map() -> dict:
    """The whole Bible: books [osis, chapters, buckets] in canon order, and arcs as a flat list of
    (source bucket, target bucket, references between them)."""
    listed = books()
    totals = [DEUTERO_VERSES.get(b) or sum(_chapters(b, n)) for b, n in listed]
    out, offsets, start = [], {}, 0
    for (b, n), total in zip(listed, totals):
        width = max(1, round(total / sum(totals) * BUCKETS))
        before, seen = [], 0
        for verses in _chapters(b, n):
            before.append(seen)
            seen += verses
        offsets[BA.ORDER.index(b) + 1] = (start, width, seen, before)
        out.append([b, n, width])
        start += width

    def bucket(k: int) -> int | None:
        at = offsets.get(k // 1_000_000)
        if not at:
            return None
        first, width, total, before = at
        i = before[k // 1000 % 1000 - 1] + max(k % 1000, 1) - 1
        return first + min(width - 1, i * width // total)

    src, rows = _xrefs()
    arcs: dict[tuple[int, int], int] = {}
    for a, (b, _, _) in zip(src, rows):
        i, j = bucket(a), bucket(b)
        if i is not None and j is not None and i != j:
            arcs[i, j] = arcs.get((i, j), 0) + 1
    return {"books": out, "total": len(rows), "arcs": [x for (i, j), n in arcs.items() for x in (i, j, n)]}


def xref_pair(a: str, b: str) -> dict:
    """The references between two books, either way: links [chapter, verse, chapter, verse, votes],
    the first two in book a. A passage as target counts from its first verse."""
    chapters = dict(books())
    if a not in chapters or b not in chapters:
        return {"error": "no such book"}
    ia, ib = BA.ORDER.index(a) + 1, BA.ORDER.index(b) + 1
    src, rows = _xrefs()
    found: dict[tuple[int, int], int] = {}
    for here, there in ((ia, ib), (ib, ia)):
        lo = bisect.bisect_left(src, here * 1_000_000)
        hi = bisect.bisect_left(src, (here + 1) * 1_000_000)
        for i in range(lo, hi):
            t, _, votes = rows[i]
            if t // 1_000_000 != there:
                continue
            x, y = (src[i], t) if here == ia else (t, src[i])
            if a == b and x > y:
                x, y = y, x
            found[x, y] = max(votes, found.get((x, y), 0))
    links = [[x // 1000 % 1000, x % 1000, y // 1000 % 1000, y % 1000, v]
             for (x, y), v in sorted(found.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {"books": [[x, _chapters(x, chapters[x])] for x in (a, b)], "links": links,
            "deutero": [x for x in (a, b) if x in BA.DEUTERO]}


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


def _label(p: dict, first: str) -> str:
    """The Vietnamese name of the UBKT handbook, when the handbook table is there. `first` is the
    first verse that names the place: one source name can be two places (place_names.tsv)."""
    names = _place_names()
    return (names.get(f"{p['en']}@{first}") or names.get(p["en"])
            or N.to_ubkt(p["en"], first.split(".")[0], columns=("english",)) or p["en"])


@lru_cache(maxsize=2)
def _all_places(table: str) -> list[dict]:
    out = [{"en": name, "lon": lon, "lat": lat, "score": score, "type": kind,
            "verses": [_osis(k) for k in verses[:12]], "n": len(verses)}
           for name, lon, lat, score, kind, verses in _places() if name not in GENERIC]
    for p in out:
        p["name"] = _label(p, p["verses"][0])
    return sorted(out, key=lambda p: (-p["n"], p["en"]))


# stops of Paul's journeys that the lookup by their English name misses: the handbook entry and
# that of its region; or, with no entry, a Vietnamese name that is not from the handbook
STOP_NAMES = {"Antioch (Syria)": ("ubkt.0436", "ubkt.5551"), "Antioch (Pisidia)": ("ubkt.0437", "ubkt.4771"),
              "Appii forum": ("ubkt.0466", ""), "Berea": ("ubkt.1024", ""), "Fair Havens": ("", "Bến Đẹp"),
              "Three Taverns": ("", "Ba Quán")}


@lru_cache(maxsize=2)
def _journeys(table: str) -> dict:
    forms = {e.id: e.ubkt for e in N.load().entries}
    out = json.loads((VIZ / "journeys.json").read_text(encoding="utf-8"))
    for j in out["journeys"]:
        for s in j["stops"]:
            entry, extra = STOP_NAMES.get(s["name"], (None, ""))
            if entry is None:
                label = _label({"en": s["name"]}, s["ref"])
            else:
                label = extra if not entry else forms.get(entry, s["name"])
                if entry in forms and extra in forms:
                    label += f" ({forms[extra]})"
            s["en"], s["name"] = s["name"], label
    return out


@lru_cache(maxsize=2)
def _events(table: str) -> list[dict]:
    """The events of data/viz/events.json in the order of events_vi.tsv, with their Vietnamese
    titles; the names of people and places put in handbook form here. A place that the list of
    places knows carries its profile key, "Name@FirstVerse"."""
    titles = dict(line.split("\t") for line in (VIZ / "events_vi.tsv").read_text(encoding="utf-8").splitlines()
                  if not line.startswith("#"))
    known: dict[str, list[list[int]]] = {}
    for name, _, _, _, _, verses in _places():
        if name not in GENERIC:
            known.setdefault(name, []).append(verses)
    out = json.loads((VIZ / "events.json").read_text(encoding="utf-8"))
    listed = {p: [en, vi] for p, en, vi, _ in G.catalogue()}
    for e in out:
        e["vi"] = T._vi(titles[e["id"]])
        e["people"] = [["", "Holy Spirit", "Chúa Thánh Thần"] if x == "holy_spirit_7400" else [x, *names]
                       for x in e["people"] if x == "holy_spirit_7400" or x in listed
                       for names in [listed.get(x, [])]]
        spots, spans = [], [T._span(r) for r in e["refs"]]
        for en, lon, lat in e["places"]:
            found = known.get(en, [])
            # of two places of one name, the one the event's own verses name
            here = next((v for v in found if any(a <= k <= z for k in v for a, z in spans)),
                        found[0] if found else None)
            first = _osis(here[0]) if here else e["refs"][0].split("-")[0]
            spots.append({"en": en, "name": _label({"en": en}, first), "lon": lon, "lat": lat,
                          "key": f"{en}@{first}" if here else ""})
        e["places"] = spots
    return out


def catalogue(kind: str) -> dict:
    """Everything one view can show, for browsing without knowing a passage."""
    if kind == "event":
        return {"events": _events(str(N.table_path() or ""))}
    if kind == "way":
        return _journeys(str(N.table_path() or ""))
    if kind == "map":
        return {"places": _all_places(str(N.table_path() or ""))}
    if kind == "photos":
        return {"photos": json.loads((VIZ / "photos.json").read_text(encoding="utf-8"))}
    if kind == "gen":
        return {"people": G.catalogue()}
    if kind == "tree":
        return G.tree()
    if kind == "time":
        return {"timeline": T.catalogue()}
    if kind == "par":
        return {"parallels": _parallels(), "books": books()}
    if kind == "xref":
        return xref_map()
    return {"error": f"no catalogue {kind}"}


MAX_WITH = 30      # places and people shown beside a profile


def _places_at(keys: set[int]) -> list[list]:
    """[source name, first verse, Vietnamese label, verses shared], the most shared first."""
    out = []
    for name, _, _, _, _, verses in _places():
        n = len(keys.intersection(verses)) if name not in GENERIC else 0
        if n:
            first = _osis(verses[0])
            out.append([name, first, _label({"en": name}, first), n])
    return sorted(out, key=lambda x: (-x[3], x[0]))


def profile(kind: str, key: str) -> dict:
    """Everything the Bible's verses say about where one person or place turns up: the verses,
    and the places and people named in the same verses. `key` is a person id, or a place's
    source name, "@" and its first verse."""
    if kind == "person":
        verses = G.verses_of(key)
        found = {"places": _places_at(set(verses))[:MAX_WITH],
                 "people": [p for p in G.people_at(verses) if p[0] != key][:MAX_WITH]}
    else:
        name, _, first = key.partition("@")
        verses = next((p[5] for p in _places() if p[0] == name and (not first or _osis(p[5][0]) == first)), [])
        found = {"places": [], "people": G.people_at(verses)[:MAX_WITH]}
    return {"verses": [_osis(k) for k in verses], **found}


def namesakes(query: str) -> dict:
    """The people to choose from when a search is only a name that several people bear."""
    return {"namesakes": G.namesakes(query)}


def person(pid: str) -> dict:
    found = G.person(pid)
    return {"genealogy": found, "deutero": False} if found else {"error": f"no person {pid}"}


def catholic_daniel(typed: str, a: tuple[int, int], z: tuple[int, int]) -> tuple | None:
    """A Daniel passage typed the Catholic way ("Đn 3,91") in the originals' numbering: Daniel
    3,24-90 is the Greek song, the Aramaic goes on at 3,91 (our 3,24). None when the whole
    passage is inside the song, which has no visuals. Other spellings are left as they are."""
    if not typed.strip().lower().startswith(("đn", "dn", "đa-ni-en", "đanien")):
        return a, z
    if a[0] == 3 and a[1] >= 24:
        a = (3, 24 if a[1] <= 90 else a[1] - 67)
    if z[0] == 3 and 24 <= z[1] < 999:
        z = (3, 23 if z[1] <= 90 else z[1] - 67)
    return (a, z) if a <= z else None


def places(lo: int, hi: int) -> tuple[list[dict], int]:
    out = []
    for name, lon, lat, score, kind, verses in _places():
        if name in GENERIC:
            continue
        i = bisect.bisect_left(verses, lo)
        hit = verses[i:bisect.bisect_right(verses, hi)]
        if hit:
            out.append((hit, _osis(verses[0]), {"en": name, "lon": lon, "lat": lat, "score": score, "type": kind,
                              "verses": [_osis(k) for k in hit[:12]], "n": len(hit)}))
    out.sort(key=lambda p: (p[0][0], p[2]["en"]))
    shown = []
    for _, first, p in out[:MAX_PLACES]:
        p["name"] = _label(p, first)
        shown.append(p)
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


def _told(lo: int, hi: int) -> dict:
    """The events that share verses with lo..hi, and the journey of Paul with a stop in it."""
    meets = lambda ref: (s := T._span(ref))[0] <= hi and lo <= s[1]
    table = str(N.table_path() or "")
    return {"events": [e["id"] for e in _events(table) if any(map(meets, e["refs"]))],
            "journey": next((j["id"] for j in _journeys(table)["journeys"]
                             if any(meets(s["ref"]) for s in j["stops"])), "")}


def visual(book: str, a: tuple[int, int], z: tuple[int, int]) -> dict:
    """Everything the visuals show for verses a..z (chapter, verse) of one book."""
    if book not in BA.OT + BA.NT:
        return {"error": f"no visuals for {book}"}
    lo, hi = _key(book, *a), _key(book, *z)
    shown, n = places(lo, hi)
    return {"places": shown, "places_total": n, "xrefs": xrefs(lo, hi), "parallels": parallels(book, lo, hi),
            "genealogy": G.genealogy(book, lo, hi), "timeline": T.timeline(book, lo, hi),
            "books": books(), "deutero": book in BA.DEUTERO, **_told(lo, hi)}
