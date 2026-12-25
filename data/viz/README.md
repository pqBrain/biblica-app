# Data of the Verse workspace visuals

Built by `tools/corpus/build_viz.py` from open data (downloaded 2026-12-25) and read by
`tools/visual.py`. Nothing here comes from viz.bible's own pictures, which are all rights
reserved or belong to their authors (decision 0166).

| File | From | Licence |
|---|---|---|
| `xref-1.tsv` to `xref-4.tsv` | [OpenBible.info cross references](https://www.openbible.info/labs/cross-references/) (from the Treasury of Scripture Knowledge, with readers' votes); rows with 5 votes or more, verse numbers moved to the originals' with `data/versification_maps.json`. 66-book canon: none from or to the deuterocanonical books | CC BY 4.0, credit OpenBible.info |
| `places.json` | [openbibleinfo/Bible-Geocoding-Data](https://github.com/openbibleinfo/Bible-Geocoding-Data): each ancient place, the modern site with the highest score (of 1,000), its verses. No deuterocanonical books | CC BY 4.0, credit OpenBible.info |
| `map.json` | [Natural Earth](https://www.naturalearthdata.com/) 1:10m land, lakes and a few rivers, clipped to Rome–Persia and simplified | public domain |
| `place_names.tsv` | For `places.json`: the source names whose spelling the UBKT handbook lookup misses (`Judea` / `Judaea`), with a Vietnamese generic word (Núi, Thung lũng…) where the source has one, and the id of the handbook entry that has the name (`a`: its second form). The names themselves are not here: the handbook table is not public (decision 0070). Matched by Claude; names not in the handbook stay as the source writes them | CC0 |
| `parallels_vi.tsv` | Vietnamese titles of `data/parallels.csv`, written by Claude; not yet checked by the owner | CC0 |

The cross references are plain text in parts under 1 MB, sorted by source verse, so that the release scan can read them
(a compressed file cannot be checked, and its bytes once looked like an e-mail address).

`map.json` shows today's coastlines, and lakes such as the Dead Sea in their present shape.
