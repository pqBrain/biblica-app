# Data of the Verse workspace visuals

Built by `tools/corpus/build_viz.py` from open data (downloaded 2026-12-25) and read by
`tools/visual.py`. Nothing here comes from viz.bible's own pictures, which are all rights
reserved or belong to their authors (decision 0166).

| File | From | Licence |
|---|---|---|
| `xref-1.tsv` to `xref-6.tsv` | [OpenBible.info cross references](https://www.openbible.info/labs/cross-references/) (from the Treasury of Scripture Knowledge, with readers' votes); every row with a positive vote, one line per source verse, verse numbers moved to the originals' with `data/versification_maps.json`. 66-book canon: none from or to the deuterocanonical books (decision 0183) | CC BY 4.0, credit OpenBible.info |
| `places.json` | [openbibleinfo/Bible-Geocoding-Data](https://github.com/openbibleinfo/Bible-Geocoding-Data): each ancient place, the modern site with the highest score (of 1,000), its verses. No deuterocanonical books | CC BY 4.0, credit OpenBible.info |
| `map.json` | [Natural Earth](https://www.naturalearthdata.com/) 1:10m land, lakes and a few rivers, clipped to Rome–Persia and simplified | public domain |
| `events.json`, `events_vi.tsv` | The events of the Visuals page: verses, people and places from [Theographic](https://github.com/robertrouse/theographic-bible-metadata) `json/` (downloaded 2026-12-26; `tools/corpus/build_events.py`), without its dates and without its "Lifetime of" entries. `events_vi.tsv` picks the events, their order and part, and holds the Vietnamese titles (AI draft, not reviewed; names in {braces}) | CC BY-SA 4.0 (the derived file too) |
| `journeys.json` | Paul's journeys: stops and routes from [Theographic](https://github.com/robertrouse/theographic-bible-metadata) `geo/pauls_journeys_all.geojson` (downloaded 2026-12-26), stops put in the order of their verses in Acts (`tools/corpus/build_journeys.py`). The routes between towns are reconstructions | CC BY-SA 4.0 (the derived file too) |
| `place_names.tsv` | For `places.json`: the source names whose spelling the UBKT handbook lookup misses (`Judea` / `Judaea`), with a Vietnamese generic word (Núi, Thung lũng…) where the source has one, and the id of the handbook entry that has the name (`a`: its second form). The names themselves are not here: the handbook table is not public (decision 0070). Matched by Claude; names not in the handbook stay as the source writes them | CC0 |
| `parallels_vi.tsv` | Vietnamese titles of `data/parallels.csv`, written by Claude; not yet checked by the owner | CC0 |
| `genealogy-people-*.tsv`, `genealogy-verses-*.tsv` | [Theographic Bible Metadata](https://github.com/robertrouse/theographic-bible-metadata) by Robert Rouse (`json/people.json`, `json/verses.json`): people, parents, partners, the verses that name them; changed as below. No deuterocanonical books | CC BY-SA 4.0 (the derived files too) |
| `genealogy-lines.tsv`, `genealogy-notes.tsv` | Matthew 1 beside Luke 3 and the places where the sources differ, written by Claude over Theographic's person ids; not yet checked by the owner | CC BY-SA 4.0 |
| `people_names.tsv` | Theographic person id → entry id of the UBKT names handbook, matched by English name and shared references. No handbook name is in it: the name is read at run time from `data/names/ubkt-2025.tsv`, else the English one shows (decision 0070) | CC BY-SA 4.0 |
| `timeline-periods.tsv`, `timeline-events.tsv`, `timeline-passages.tsv`, `timeline-written.tsv` | The timeline: periods, dated events, the time each passage of the 73 books tells, and the usual estimate of its writing; compiled by Claude from the pages in `timeline-sources.tsv`, in its own words; not yet checked by the owner | CC0 (facts; no text copied) |
| `timeline-sources.tsv` | The page behind each date, and the day it was read | CC0 |

The genealogy files are built by `tools/corpus/build_genealogy.py` (downloaded 2026-12-25) and read by
`tools/viz_genealogy.py`. Theographic's licence is CC BY-SA 4.0 (its `LICENSE` and README, checked
2026-12-25); it asks to credit its sources too: for people and relationships STEPBible TIPNR
(CC BY 4.0), Marshall Genealogy and Complete Bible Genealogy
([bibliography](https://github.com/robertrouse/theographic-bible-metadata/blob/master/docs/data-source-bibliography.md)).
Changes made here: verse numbers moved to the originals'; Heli is not drawn as Mary's father and no
parents are drawn for James, Joses, Jude and Simon (the texts do not say either); Eve is not drawn as a
child in a family tree; Jesus is not listed as named in Old Testament verses, nor God and the Holy
Spirit as people of a passage; second parents from another account are added (`genealogy-notes.tsv`);
birth years, dictionary texts and the other fields are left out. Coverage at this build: 3,068 people,
2,031 of them with family data; a handbook name for 2,700 of the 3,067 human ones (88%). 45 rows of `people_names.tsv` were
corrected or added by hand on 2026-12-25 after a check against the handbook's references: a rebuild overwrites them.

The cross references are plain text in parts under 1 MB, sorted by source verse, so that the release scan can read them
(a compressed file cannot be checked, and its bytes once looked like an e-mail address).

`map.json` shows today's coastlines, and lakes such as the Dead Sea in their present shape.

Satellite tiles and photos of places are not here: `tools/corpus/build_media.py` puts them in one SQLite file
(decision 0187) that the app reads from the path in `BIBLICA_VIZ_MEDIA`. Sources: NASA Blue Marble through GIBS
(public domain); Copernicus Sentinel-2 L2A from the public AWS archive (free to use, credit "Copernicus Sentinel
data"), with the scenes used listed in `media_scenes.json`; photos from Wikimedia Commons as named by
OpenBible.info, each with its author and licence in the file.

The timeline tables (`timeline-*.tsv`) are written by hand and read by `tools/viz_timeline.py`; `tools/test_viz_timeline.py`
checks that every chapter of the 73 books has one row and every date a source. Rules: years are signed (-587 is
587 BCE; there is no year 0); `form` says how to read them (`exact`, `about`, `or`, `after`, `before`, `cent`); a row
without years cannot be dated and says why; the time told and the time of writing are never mixed. Nothing before the
judges gets a year. Theographic's dates are not used (they follow Ussher). Names in the Vietnamese columns stand in
English braces (`{Hezekiah}`, `{Simon@Sir}`) and get their handbook form at run time (decision 0070); `[Isa.6.1]` is a
reference shown as a link. Most dates come from Wikipedia pages (60 of the 77 sources), the others from the USCCB
book introductions and the Babylonian chronicles at Livius.org: check a date in the literature before citing it.
