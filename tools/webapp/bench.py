# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""p50 / p90 latency per API call of a running Biblica web server (P8.3a).

    uv run tools/webapp/bench.py [--base http://127.0.0.1:8770] [--repeat 5]

Each search query runs `repeat` times (the first, cold run is reported apart); page images use
a different page each time, so they measure rendering, not the server's cache.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.parse
import urllib.request

SEARCHES = [
    ("ref Mc 4,26-34", {"q": "Mc 4,26-34"}),
    ("greek αυτοματη", {"q": "αυτοματη"}),
    ("italian phrase", {"q": '"regno di Dio"'}),
    ("vietnamese question", {"q": "Chúa Giêsu nói gì về hạt giống tự mọc?"}),
    ("english topic", {"q": "messianic secret"}),
    ("ref + words", {"q": "Mt 2,13 fuga in Egitto"}),
    ("filters it 1990-2020", {"q": "parabola del seme", "lang": "it", "year_from": "1990", "year_to": "2020"}),
    ("genre patristic", {"q": "kingdom of heaven", "genre": "patristic"}),
    ("rg exact", {"q": "secreto mesiánico", "mode": "rg"}),
]


def get(base: str, path: str, params: dict) -> tuple[float, bytes]:
    url = base + path + "?" + urllib.parse.urlencode(params)
    t = time.perf_counter()
    with urllib.request.urlopen(url, timeout=120) as r:
        body = r.read()
    return time.perf_counter() - t, body


def summary(xs: list[float]) -> str:
    xs = sorted(xs)
    p90 = xs[min(len(xs) - 1, int(round(0.9 * (len(xs) - 1))))]
    return f"p50 {statistics.median(xs) * 1000:7.0f} ms  p90 {p90 * 1000:7.0f} ms  n={len(xs)}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8770")
    ap.add_argument("--repeat", type=int, default=5)
    a = ap.parse_args()
    rows: dict[str, list[float]] = {}
    hits = []
    all_search = []
    for name, p in SEARCHES:
        ts = []
        for _ in range(a.repeat):
            dt, body = get(a.base, "/api/search", p)
            ts.append(dt)
        all_search += ts[1:]
        r = json.loads(body)
        hits += r.get("hits") or []
        rows[f"search: {name} ({r.get('n')} hits)"] = ts[1:] or ts
    rows["search: all queries, warm"] = all_search
    pdf_hits = [h for h in hits if h.get("pdf_page") and h.get("book_id")][:12]
    for key, path, mk in [
        ("read", "/api/read", lambda h: {"book": h["book_id"], "pdf": h["pdf_page"], "hl": h["snippet"][:200]}),
        ("cite", "/api/cite", lambda h: {"book": h["book_id"], "printed": h.get("printed_page") or "", "pdf": h["pdf_page"]}),
        ("page.png (uncached, w=1100)", "/api/page.png", lambda h: {"book": h["book_id"], "pdf": h["pdf_page"], "w": 1100}),
    ]:
        rows[key] = [get(a.base, path, mk(h))[0] for h in pdf_hits]
    for key, path, ps in [
        ("passage_map", "/api/passage_map", [{"ref": r} for r in ("Mc 4,26-29", "Mt 2,13-15", "Mk 1:16-20", "Mt 5,3-12", "Mc 8,27-30")]),
        ("bible_text", "/api/bible_text", [{"ref": r} for r in ("Mc 4,26-29", "Mt 2,13-15", "Mk 1:16-20", "Mt 5,3-12", "Mc 8,27-30")]),
    ]:
        rows[key] = [get(a.base, path, p)[0] for p in ps]
    w = max(len(k) for k in rows)
    for k, v in rows.items():
        print(f"{k:<{w}}  {summary(v)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
