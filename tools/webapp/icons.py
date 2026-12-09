# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.49"]
# ///
"""The Biblica app icon (P8.24): writes the SVG masters and every PNG size the PWA, iOS and the
browser tab need into tools/webapp/static/icons/. The PNGs are committed; run this only after
changing the drawing.

    uv run tools/webapp/icons.py

Drawing (the owner's pick, 2026-12-09: draft C2 of a second round): a Greek small beta (β) in
page white on the accent navy gradient (#2C4A8C, app.css --acc), its descender in gold. The glyph
is the β of Gentium Book Plus Bold Italic (SIL Open Font License 1.1, which allows using its
outlines in a logo), stored below as a path, so no font is needed to draw it. It sits inside the
maskable safe zone (a circle of radius 40% around the centre), so one drawing serves the rounded
icon, the full-bleed maskable icon and the iOS home-screen icon (iOS rounds the corners itself).
The offline page in static/sw.js carries a copy of icon.svg: update it after a new drawing.
"""
from pathlib import Path

OUT = Path(__file__).resolve().parent / "static" / "icons"
TOP, BOTTOM, GOLD, PAGE = "#34559C", "#1D3366", "#D4A64A", "#FAFAF8"

# U+03B2 in GentiumBookPlus-BoldItalic.ttf (fontTools SVGPathPen, font units, y up)
BETA = "M1010 379Q998 323 961.5 251.0Q925 179 864.5 112.5Q804 46 718.0 2.5Q632 -41 521 -41Q480 -41 429.0 -13.5Q378 14 331.5 58.5Q285 103 254.5 154.0Q224 205 224 252Q224 260 224.5 268.0Q225 276 228 283L281 429Q283 392 304.5 337.5Q326 283 361.5 229.5Q397 176 440.5 140.0Q484 104 529 104Q620 104 679.5 172.0Q739 240 759 334Q773 397 771.5 463.5Q770 530 749.0 586.5Q728 643 684.0 678.0Q640 713 569 713Q544 713 507.0 707.0Q470 701 444 695L448 803Q531 821 591.5 877.0Q652 933 688.0 1006.5Q724 1080 735 1149Q742 1196 740.0 1244.0Q738 1292 714.0 1324.0Q690 1356 631 1356Q578 1356 535.0 1279.5Q492 1203 459.0 1069.0Q426 935 401 762Q356 441 328.5 230.5Q301 20 289.0 -107.5Q277 -235 277 -307Q277 -387 290 -427Q274 -432 236.5 -441.5Q199 -451 154.5 -462.5Q110 -474 74.0 -484.0Q38 -494 25 -500L-18 -461Q-9 -387 12.5 -231.0Q34 -75 64.5 148.5Q95 372 132 647Q148 765 176.0 888.5Q204 1012 249.5 1125.0Q295 1238 361.5 1327.0Q428 1416 520.5 1468.0Q613 1520 736 1520Q858 1520 934.0 1444.0Q1010 1368 999 1240Q984 1120 922.5 1012.0Q861 904 742 819Q863 817 929.5 749.5Q996 682 1014.5 582.0Q1033 482 1010 379Z"
BETA_BOUNDS = (-18, -500, 1022.75, 1520)        # x0, y0, x1, y1
HEIGHT = 340                                     # px of 512


def drawing() -> str:
    x0, y0, x1, y1 = BETA_BOUNDS
    k = HEIGHT / (y1 - y0)
    tx, ty = 256 - (x0 + x1) / 2 * k, 256 + (y0 + y1) / 2 * k     # ty is the baseline
    cut = ty + 6                                                  # gold below the bowl's foot
    glyph = f'<path d="{BETA}" transform="translate({tx:.1f} {ty:.1f}) scale({k:.5f} {-k:.5f})"'
    return (f'<clipPath id="up"><rect width="512" height="{cut:.1f}"/></clipPath>'
            f'<clipPath id="dn"><rect y="{cut:.1f}" width="512" height="{512 - cut:.1f}"/></clipPath>'
            f'<g clip-path="url(#up)">{glyph} fill="{PAGE}"/></g>'
            f'<g clip-path="url(#dn)">{glyph} fill="{GOLD}"/></g>')


def svg(rounded: bool) -> str:
    rx = ' rx="112"' if rounded else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
            f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{TOP}"/>'
            f'<stop offset="1" stop-color="{BOTTOM}"/></linearGradient></defs>'
            f'<rect width="512" height="512"{rx} fill="url(#g)"/>{drawing()}</svg>\n')


# file name -> (svg master, pixel size); size 0 means the SVG itself
FILES = {
    "icon.svg": (svg(True), 0),
    "favicon.svg": (svg(True), 0),
    "icon-192.png": (svg(True), 192),
    "icon-512.png": (svg(True), 512),
    "maskable-192.png": (svg(False), 192),
    "maskable-512.png": (svg(False), 512),
    "apple-touch-icon.png": (svg(False), 180),         # iOS rounds it; a transparent corner shows black
    "favicon-32.png": (svg(True), 32),
}


def main() -> None:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        for name, (master, size) in FILES.items():
            if not size:
                (OUT / name).write_text(master, encoding="utf-8")
                continue
            pg = b.new_page(viewport={"width": size, "height": size})
            sized = master.replace("<svg ", f'<svg width="{size}" height="{size}" style="display:block" ', 1)
            pg.set_content(f'<body style="margin:0;background:transparent">{sized}')
            pg.screenshot(path=str(OUT / name), omit_background=True)
            pg.close()
        b.close()
    for f in sorted(OUT.iterdir()):
        print(f.name, f.stat().st_size)


if __name__ == "__main__":
    main()
