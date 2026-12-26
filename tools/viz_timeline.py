"""The timeline of the Verse workspace's Visuals: the time a passage tells, the dated events near
it, and, kept apart, the usual estimate of when its book was written. Reads the hand-made tables
data/viz/timeline-*.tsv (sources and rules: data/viz/README.md). Standard library only.

Years are signed: -587 is 587 BCE, 30 is 30 CE; there is no year 0. A passage without a datable
time has no start and no end, and says why in its note. Notes and titles may hold two marks:
  {Name} or {Name@Book}   a proper name, put in its handbook (UBKT) form here, at run time: the
                          handbook's names are never written into the public data (decision 0070)
  [Book.c.v]              a reference, which the page shows as a link
"""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

import bible_align as BA
import names as N

VIZ = Path(__file__).resolve().parents[1] / "data" / "viz"
KINDS = ("told", "story", "oracle", "poem", "letter", "vision", "none")
ZONES = ("primeval", "ancestors", "exodus")
FORMS = ("exact", "about", "or", "after", "before", "cent")
AROUND = 8         # events shown around the passage that are not linked to it
NEAR = 60          # at most this many years away
MAX_LINKED = 25
MAX_PASSAGES = 12
# names the handbook spells otherwise in its English column
HANDBOOK = {"Nineveh": "Niniveh", "Nebuchadnezzar": "Nebuchadnzzar", "Judea": "Judaea", "Macedonia": "Macedon",
            "Maccabees": "Maccabaeus", "Chaldeans": "Chaldaeans", "Augustus": "Auguste", "Hebrew": "Hébreu",
            "Beth-zechariah": "Beth-Zachariah",
            "Neco": "Necho", "Elizabeth": "Elisabeth", "Cana": "Cana in Gallilee", "Bethsaida": "Bethsaidai",
            "Gadarenes": "Gadara", "Sapphira": "Saphira", "Antioch": "Antioche", "Berea": "Beroea",
            "Ammon": "Ammonites", "Philistine": "Philistinen"}
NAME = re.compile(r"\{([^{}@]+)(?:@(\w+))?\}")


def _key(osis: str, last: bool = False) -> int:
    """Gen.1.1 as visual._key packs it; a chapter alone runs from verse 0 to 999."""
    b, c, *v = osis.split(".")
    return (BA.ORDER.index(b) + 1) * 1_000_000 + int(c) * 1000 + (int(v[0]) if v else 999 if last else 0)


def _span(ref: str) -> tuple[int, int]:
    a, _, z = ref.partition("-")
    return _key(a), _key(z or a, True)


def _spans(refs: str) -> list[tuple[int, int]]:
    return [_span(r) for r in refs.split(";") if r]


def _table(name: str) -> list[dict]:
    with (VIZ / f"timeline-{name}.tsv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def _year(s: str) -> int | None:
    return int(s) if s else None


@lru_cache(maxsize=1)
def tables() -> dict:
    ev, pa, wr = _table("events"), _table("passages"), _table("written")
    for r in ev:
        r["_refs"], r["_see"] = _spans(r["refs"]), _spans(r["see"])
    for r in pa + wr:
        r["_lo"], r["_hi"] = _key(r["from"]), _key(r["to"], True)
    for r in ev + pa + wr:
        r["start"], r["end"] = _year(r["start"]), _year(r["end"])
    return {"periods": _table("periods"), "events": ev, "passages": pa, "written": wr,
            "sources": {r["id"]: r for r in _table("sources")}}


def _vi(s: str) -> str:
    """Vietnamese text with its names in the handbook's form; the English name without the handbook.
    Only a name's own @Book picks between persons of one name: the event's book is no safe guide."""
    return NAME.sub(lambda m: N.to_ubkt(HANDBOOK.get(m[1], m[1]), m[2] or None, columns=("english",)) or m[1], s)


def _text(r: dict) -> dict:
    out = {}
    for k in ("title", "note"):
        if r.get(f"{k}_en"):
            out[k] = r[f"{k}_en"]
            out[f"{k}_vi"] = _vi(r[f"{k}_vi"])
    return out


def _when(r: dict) -> dict:
    return {"start": r["start"], "end": r["end"], "form": r["form"]} if r["start"] is not None else {}


def _src(r: dict) -> list[str]:
    return [s for s in r["src"].split(";") if s]


def _hits(spans: list[tuple[int, int]], lo: int, hi: int) -> bool:
    return any(a <= hi and lo <= z for a, z in spans)


def _event(r: dict, link: str) -> dict:
    refs = [x for x in (r["refs"] or r["see"]).split(";") if x]
    return {"id": r["id"], **_when(r), **_text(r), "refs": refs[:4], "told": bool(r["refs"]),
            "link": link, "src": _src(r)}


def timeline(book: str, lo: int, hi: int) -> dict:
    """What the timeline shows for the verses lo..hi (packed as visual._key) of one book:
    passages: the time each part of the passage tells (none when it cannot be dated);
    events: `link` is "told" (the passage tells it), "see" (it bears on it) or "" (only nearby);
    written: the usual estimate of the writing; sources: those the rows above name."""
    t = tables()
    parts = [r for r in t["passages"] if r["_lo"] <= hi and lo <= r["_hi"]]
    passages = [{"from": r["from"], "to": r["to"], "kind": r["kind"], "zone": r["zone"], **_when(r),
                 **_text(r), "src": _src(r)} for r in parts]
    dated = [r for r in parts if r["start"] is not None]
    linked, rest = [], []
    for r in t["events"]:
        link = "told" if _hits(r["_refs"], lo, hi) else "see" if _hits(r["_see"], lo, hi) else ""
        (linked if link else rest).append((r, link))
    near = []
    if dated:
        a, z = min(r["start"] for r in dated), max(r["end"] for r in dated)
        near = [(max(r["start"] - z, a - r["end"], 0), abs(r["start"] + r["end"] - a - z), i)
                for i, (r, _) in enumerate(rest)]
        near = [rest[i] for d, _, i in sorted(near)[:AROUND] if d <= NEAR]
    shown = sorted(linked[:MAX_LINKED] + near, key=lambda e: (e[0]["start"], e[0]["end"]))
    events = [_event(r, link) for r, link in shown]
    written = [{"from": r["from"], "to": r["to"], **_when(r), **_text(r), "src": _src(r)}
               for r in t["written"] if r["_lo"] <= hi and lo <= r["_hi"]]
    used = dict.fromkeys(s for row in passages + events + written for s in row["src"])
    return {"periods": [{"id": p["id"], "start": int(p["start"]), "end": int(p["end"]), "ref": p["ref"],
                         **_text(p)} for p in t["periods"]],
            "passages": passages[:MAX_PASSAGES], "passages_total": len(passages),
            "events": events, "events_total": len(linked) + len(near), "written": written,
            "sources": {s: {"label": t["sources"][s]["label"], "url": t["sources"][s]["url"]} for s in used}}


def catalogue() -> dict:
    """Every period and dated event, shaped as timeline()'s answer with no passage."""
    t = tables()
    rows = sorted((r for r in t["events"] if r["start"] is not None), key=lambda r: (r["start"], r["end"]))
    events = [_event(r, "") for r in rows]
    used = dict.fromkeys(s for e in events for s in e["src"])
    return {"periods": [{"id": p["id"], "start": int(p["start"]), "end": int(p["end"]), "ref": p["ref"],
                         **_text(p)} for p in t["periods"]],
            "passages": [], "passages_total": 0, "events": events, "events_total": len(events), "written": [],
            "sources": {s: {"label": t["sources"][s]["label"], "url": t["sources"][s]["url"]} for s in used}}
