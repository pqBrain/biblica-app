"""The genealogy visual of the Verse workspace: the families of the people a passage names, their
ancestor lines, and Matthew 1 beside Luke 3. Reads data/viz/ (built by
tools/corpus/build_genealogy.py from Theographic Bible metadata, CC BY-SA 4.0,
data/viz/README.md). Standard library only: the web server imports it.

Verses are packed as in tools/visual.py: book index (BA.ORDER, from 1) * 1,000,000 +
chapter * 1000 + verse. Where the sources give two parents, both are returned with their verses.
"""
from __future__ import annotations

import bisect
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import bible_align as BA
import names as N

VIZ = Path(__file__).resolve().parents[1] / "data" / "viz"
MAX_PEOPLE = 80     # people with a family shown for one passage (the first ones named)
MAX_ALONE = 40      # people named without a recorded family
BROTHERS = ("james_719", "joses_1721", "jude_1756", "simon_2747")     # of Jesus (Mt 13,55; Mc 6,3)
JESUS = "jesus_905"


def _rows(pattern: str) -> list[list[str]]:
    return [line.split("\t") for p in sorted(VIZ.glob(pattern)) for line in p.read_text(encoding="utf-8").splitlines()]


def _key(book: str, c: int, v: int) -> int:
    return (BA.ORDER.index(book) + 1) * 1_000_000 + c * 1000 + v


@lru_cache(maxsize=1)
def _data() -> dict:
    people, kids = {}, {}
    for pid, name, gender, father, mother, partners, ref in _rows("genealogy-people-*.tsv"):
        people[pid] = (name, gender, father, mother, partners.split(), ref)
    for pid, p in people.items():
        for parent in (p[2], p[3]):
            if parent:
                kids.setdefault(parent, []).append((pid, ""))
    notes, alt, main = [], {}, {}
    for kind, who, refs, text in _rows("genealogy-notes.tsv"):
        if kind == "note":
            notes.append({"about": who.split(), "refs": refs.split(";"), "text": text})
        elif kind == "alt":
            child, parent = who.split()
            alt.setdefault(child, []).append((parent, refs, text))
            if parent != people[child][2]:
                kids.setdefault(parent, []).append((child, refs))
        else:
            main[who] = refs
    verses = sorted((int(k), v.split()) for k, v in _rows("genealogy-verses-*.tsv"))
    return {"people": people, "kids": kids, "notes": notes, "alt": alt, "main": main,
            "keys": [k for k, _ in verses], "named": [v for _, v in verses], "lines": _rows("genealogy-lines.tsv")}


@lru_cache(maxsize=2)
def _vietnamese(table: str) -> dict[str, str]:
    """{person id: the UBKT handbook's name}, empty without the handbook table (decision 0070)."""
    if not table:
        return {}
    # a few entries read "Người X" (the man X) or "X (con cái)" (sons of X): the person is X
    ubkt = {e.id: re.sub(r"^Người | \(.*\)$", "", e.ubkt) for e in N.load(table).entries}
    return {p: ubkt[e] for p, e, _ in _rows("people_names.tsv") if e in ubkt}


def _named(lo: int, hi: int) -> list[str]:
    """The people of the verses lo..hi, in the order the text first names them."""
    d, out = _data(), {}
    for i in range(bisect.bisect_left(d["keys"], lo), bisect.bisect_right(d["keys"], hi)):
        out.update(dict.fromkeys(d["named"][i]))
    return list(out)


def _family(pid: str) -> dict:
    """fa / mo: [[parent, verses or ""]], sp: partners, ch: [[child, verses when the link is a
    second account]], bro: brothers the texts name without naming their parents."""
    d = _data()
    _, _, father, mother, partners, _ = d["people"][pid]
    fa = [[father, d["main"].get(pid, "")]] if father else []
    fa += [[q, refs] for q, refs, _ in d["alt"].get(pid, []) if q != father]
    out = {"fa": fa, "mo": [[mother, ""]] if mother else [], "sp": partners,
           "ch": [list(c) for c in d["kids"].get(pid, [])]}
    bro = list(BROTHERS) if pid == JESUS else [JESUS] if pid in BROTHERS else []
    if bro:
        out["bro"] = bro
    return out


def genealogy(book: str, lo: int, hi: int) -> dict:
    """The genealogy of the passage lo..hi (packed verses) of one book:

    named   people named there who have a family recorded (at most MAX_PEOPLE of total)
    alone   people named there without one
    people  {id: {en, vi?, g, ref, up?, alt?, stop?, fa?, mo?, sp?, ch?, bro?}} for all of
            these, their relatives and ancestors. up: the father the ancestor line goes on with;
            alt: [[other father, verses]]; stop: two accounts give different lines from here.
    lines   Matthew 1 beside Luke 3 when the passage names someone of them, else None
    notes   where the sources differ, for these people
    """
    if book not in BA.OT + BA.NT:
        return {"named": [], "total": 0, "alone": [], "people": {}, "lines": None, "notes": []}
    here = _named(lo, hi)
    if lo <= _key("Luke", 3, 38) and hi >= _key("Luke", 3, 38):
        here = [p for p in here if p != "god_1324"]
    opened = any(lo <= _key(b, c, z) and hi >= _key(b, c, a)
                 for b, c, a, z in (("Matt", 1, 1, 25), ("Luke", 3, 23, 38)))
    return _build(here, opened)


def catalogue() -> list[list]:
    """[id, English name, Vietnamese name or "", first verse] of every person the data names or
    records a family for, the most often named first."""
    d = _data()
    seen: dict[str, int] = {}
    for people in d["named"]:
        for p in people:
            seen[p] = seen.get(p, 0) + 1
    vi = _vietnamese(str(N.table_path() or ""))
    ids = [p for p in d["people"] if p != "god_1324" and (p in seen or any(_family(p).values()))]
    ids.sort(key=lambda p: (-seen.get(p, 0), d["people"][p][0]))
    return [[p, d["people"][p][0], vi.get(p, ""), d["people"][p][5]] for p in ids]


@lru_cache(maxsize=1)
def _named_at() -> dict[str, list[int]]:
    """{person id: the verses that name them, in order}."""
    d, out = _data(), {}
    for k, people in zip(d["keys"], d["named"]):
        for p in people:
            out.setdefault(p, []).append(k)
    return out


def verses_of(pid: str) -> list[int]:
    return _named_at().get(pid, [])


def people_at(keys: list[int]) -> list[list]:
    """[id, English name, Vietnamese name or "", verses shared] of the people named in any of
    these verses, the most shared first."""
    d, found = _data(), {}
    for k in keys:
        i = bisect.bisect_left(d["keys"], k)
        if i < len(d["keys"]) and d["keys"][i] == k:
            for p in d["named"][i]:
                found[p] = found.get(p, 0) + 1
    found.pop("god_1324", None)
    vi = _vietnamese(str(N.table_path() or ""))
    return [[p, d["people"][p][0], vi.get(p, ""), n]
            for p, n in sorted(found.items(), key=lambda x: (-x[1], d["people"][x[0]][0]))]


def labels(pids: list[str]) -> list[list]:
    """[id, English name, Vietnamese name or ""] of the people the data knows, as asked."""
    d, vi = _data()["people"], _vietnamese(str(N.table_path() or ""))
    return [[p, d[p][0], vi.get(p, "")] for p in pids if p in d and p != "god_1324"]


def _fold(s: str) -> str:
    """A name without accents, hyphens or spaces, for matching what a reader types."""
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    return "".join(c for c in s if c.isalnum())


@lru_cache(maxsize=2)
def _namesakes(table: str) -> dict[str, list[str]]:
    """{name as written: the people who bear it}, only names of two or more people the text names.
    Under the handbook's name, which can merge two English ones (Judah and Judas are both
    "Giuđa"), and under the English name."""
    d, vi, at = _data(), _vietnamese(table), _named_at()
    out: dict[str, list[str]] = {}
    for pid, p in d["people"].items():
        # descriptions ("man of understanding", "Wife of Simon") are not names
        if pid != "god_1324" and pid in at and p[0][0].isupper() and " of " not in p[0]:
            # the English name may carry a by-name ("John the Baptist", "Judas Iscariot"): the first word too
            for name in dict.fromkeys((vi.get(pid) or p[0], p[0], p[0].split()[0])):
                out.setdefault(name, []).append(pid)
    return {n: sorted(ids, key=lambda i: (-len(at[i]), i)) for n, ids in out.items() if len(ids) > 1}


@lru_cache(maxsize=2)
def _folded(table: str) -> dict[str, str]:
    return {_fold(n): n for n in _namesakes(table)}


def _who(pid: str, vi: dict[str, str]) -> dict:
    """What tells one person from a namesake: parents, first verse, how often named."""
    d, at = _data()["people"], _named_at()
    name, gender, father, mother, _, ref = d[pid]
    out = {"id": pid, "en": name, "vi": vi.get(pid, ""), "gender": gender, "first": ref, "n": len(at.get(pid, []))}
    for k, parent in (("father", father), ("mother", mother)):
        if parent in d:
            out[k] = {"en": d[parent][0], "vi": vi.get(parent, "")}
    if pid == JESUS:
        # as Mt 1,16 has it: born of Mary, so only his mother is named
        out.pop("father", None)
        if out.get("mother", {}).get("vi"):
            out["mother"]["vi"] = "Đức " + out["mother"]["vi"]
    return out


TITLES = ("đức", "ông", "bà", "thánh", "vua", "anh", "cô", "ngôn sứ", "tổ phụ", "saint", "st", "st.", "king")


def namesakes(query: str) -> list[dict]:
    """The people who bear the name `query` is (a title before it is left out), the most often
    named first; empty when it is not a name two or more people share."""
    words = query.strip()
    for t in TITLES:
        if words.lower().startswith(t + " "):
            words = words[len(t):].strip()
            break
    table = str(N.table_path() or "")
    name = _folded(table).get(_fold(words))
    vi = _vietnamese(table)
    return [_who(p, vi) for p in _namesakes(table)[name]] if name else []


def tree() -> dict:
    """The one tree from Adam to Jesus:

    spine   trunk (Adam to David), matthew and luke (the two lines from David on), end (Joseph,
            Jesus): [id, verse that lists them in Matthew, in Luke, mother the genealogy names]
    same    [[index in matthew, index in luke]] of the men both lines name under two spellings
    kids    {id: [children off the spine]} of the spine and, on down, of their descendants
    people  {id: [English name, Vietnamese name or "", gender, first verse]} of all of them
    """
    d = _data()
    spine: dict[str, list] = {"trunk": [], "matthew": [], "luke": [], "end": []}
    same: list[list[int]] = []
    forked = False
    for kind, matt, mref, mother, luke, lref in d["lines"]:
        if kind in ("differ", "name"):
            forked = True
            if kind == "name":
                same.append([len(spine["matthew"]), len(spine["luke"])])
            if matt:
                spine["matthew"].append([matt, mref, "", mother])
            if luke:
                spine["luke"].append([luke, "", lref, ""])
        elif luke and luke != "god_1324":
            spine["end" if forked else "trunk"].append([luke, mref, lref, mother])
    on = {row[0] for part in spine.values() for row in part}
    father_of = {p: x[2] for p, x in d["people"].items()}
    kids: dict[str, list[str]] = {}
    todo, seen = [row[0] for part in spine.values() for row in part], set(on)
    while todo:
        p = todo.pop(0)
        # a child hangs under the father, or under the mother when no father is recorded
        own = [c for c, _ in d["kids"].get(p, []) if c not in seen and (father_of[c] in (p, "") or father_of[c] not in d["people"])]
        if own:
            kids[p] = own
            seen.update(own)
            todo.extend(own)
    vi = _vietnamese(str(N.table_path() or ""))
    shown = seen | {row[3] for part in spine.values() for row in part if row[3]}
    people = {p: [d["people"][p][0], vi.get(p, ""), d["people"][p][1], d["people"][p][5]]
              for p in shown if p in d["people"]}
    return {"spine": spine, "same": same, "kids": kids, "people": people}


def person(pid: str) -> dict | None:
    """The genealogy of one person of the catalogue, shaped as genealogy()'s answer."""
    d = _data()
    return _build([pid], False) if pid in d["people"] else None


def _build(here: list[str], opened: bool) -> dict:
    d = _data()
    families = {p: _family(p) for p in here}
    named = [p for p in here if any(families[p].values())]
    alone = [p for p in here if not any(families[p].values())]
    total, named = len(named), named[:MAX_PEOPLE]

    want = dict.fromkeys(named + alone[:MAX_ALONE])
    for p in named:
        f = families[p]
        want.update(dict.fromkeys([q for k in ("fa", "mo", "ch") for q, _ in f[k]] + f["sp"] + f.get("bro", [])))

    lines, in_lines = None, set()
    all_lines = {r[i] for r in d["lines"] for i in (1, 4) if r[i]}
    if opened or (set(here) & all_lines) - {"god_1324"}:
        lines = {"rows": d["lines"], "open": opened}
        in_lines = {r[i] for r in d["lines"] for i in (1, 3, 4) if r[i]}
        want.update(dict.fromkeys(sorted(in_lines)))

    vi = _vietnamese(str(N.table_path() or ""))
    people: dict[str, dict] = {}

    def add(pid: str) -> None:
        name, gender, father, _, _, ref = d["people"][pid]
        x = people[pid] = {"en": name, "g": gender, "ref": ref}
        if pid in vi:
            x["vi"] = vi[pid]
        alts = d["alt"].get(pid, [])
        stop = any(kind == "stop" for _, _, kind in alts)
        differs = [[q, refs] for q, refs, kind in alts if kind != "gap"]
        if differs:
            x["alt"] = differs
        if stop:
            x["stop"] = True
            x["main"] = d["main"].get(pid, "")
        if father:
            x["up"] = father

    for p in want:
        add(p)
    # the ancestor line of every person the passage names, and the parents a fork points at
    todo, seen = list(named), set()
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        if p not in people:
            add(p)
        x = people[p]
        for q in [q for q, _ in x.get("alt", [])] + ([x["up"]] if "up" in x else []):
            if q not in people:
                add(q)
            if not x.get("stop"):
                todo.append(q)
    for x in list(people.values()):     # names of the second parents of people only shown
        for q in [q for q, _ in x.get("alt", [])] + ([x["up"]] if x.get("stop") else []):
            if q not in people:
                add(q)
    for p in named:
        people[p].update({k: v for k, v in families[p].items() if v})

    about = set(here) | (in_lines if opened else set())
    return {"named": named, "total": total, "alone": alone[:MAX_ALONE], "people": people, "lines": lines,
            "notes": [n for n in d["notes"] if about & set(n["about"])]}
