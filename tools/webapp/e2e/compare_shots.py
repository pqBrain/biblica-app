# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10"]
# ///
"""Compare two runs of the e2e screenshots (P8.3j): the share of pixels that differ per shot.

    uv run tools/webapp/e2e/compare_shots.py build/e2e/before build/e2e/after [--out build/e2e/diff]

A pixel differs when any channel differs by more than 16 (antialiasing noise stays under that).
Writes a diff image per shot that differs (changed pixels in red over a faded copy of the shot).
Exit code 1 when a shot differs by more than --max (default 0.5 %) or is missing on one side.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageChops


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--max", type=float, default=0.5, help="percent of pixels allowed to differ")
    args = ap.parse_args()
    names = sorted({p.name for p in args.a.glob("*.png")} | {p.name for p in args.b.glob("*.png")})
    bad = 0
    for n in names:
        pa, pb = args.a / n, args.b / n
        if not pa.exists() or not pb.exists():
            print(f"{n:28} missing in {'a' if not pa.exists() else 'b'}")
            bad += 1
            continue
        A, B = Image.open(pa).convert("RGB"), Image.open(pb).convert("RGB")
        if A.size != B.size:
            print(f"{n:28} size {A.size} vs {B.size}")
            bad += 1
            continue
        d = ImageChops.difference(A, B).convert("L").point(lambda v: 255 if v > 16 else 0)
        pct = 100 * d.histogram()[255] / (A.size[0] * A.size[1])
        flag = "DIFF" if pct > args.max else "ok"
        print(f"{n:28} {pct:6.2f} %  {flag}")
        if pct > args.max:
            bad += 1
        if pct > 0 and args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            red = Image.new("RGB", A.size, (220, 0, 0))
            Image.composite(red, Image.blend(B, Image.new("RGB", A.size, "white"), 0.6), d).save(args.out / n)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
