# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "citeproc-py>=0.6", "citeproc-py-styles>=0.1", "pybtex>=0.24", "jsonschema>=4"]
# ///
"""Tests for tools/cite.py. Run: uv run tools/test_cite.py  (or pytest tools/test_cite.py)

The Chicago and Biblicum cases (P8.7) are hand-written golden examples of the two styles the owner chose
(Chicago by default, the Pontifical Biblical Institute's rules as option 2), typed from the
rules in decision 0071, not produced by the code. The 20 SBL cases (the hidden third style) are
hand-written SBL Handbook (2nd ed.) examples: the expected strings were typed
by hand from the Handbook's patterns, not produced by the code. Fixtures are fake catalog rows
(no book text). The last tests use the real catalog and are skipped when it is missing.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cite  # noqa: E402
from cite import Edition, Person as P  # noqa: E402


def E(**kw):
    kw.setdefault("edition_id", "e_test")
    kw.setdefault("lang", "en")
    return Edition(**kw)


# (edition, page, full note, short note, bibliography)
CASES = {
    "monograph": (
        E(title="Invitation to Kestrel", year=1978, publisher="Lantern Books", place="Garden Vale, NY",
          people=[P("Varnholt", "Paul J")]),
        "61",
        "Paul J. Varnholt, *Invitation to Kestrel* (Garden Vale, NY: Lantern Books, 1978), 61.",
        "Varnholt, *Invitation to Kestrel*, 61.",
        "Varnholt, Paul J. *Invitation to Kestrel*. Garden Vale, NY: Lantern Books, 1978."),
    "subtitle": (
        E(title="Mark", subtitle="A Commentary", year=2007, publisher="Larkspur", place="Eastbrook",
          people=[P("Quillan", "Adela Yarbro")]),
        "12–14",
        "Adela Yarbro Quillan, *Mark: A Commentary* (Eastbrook: Larkspur, 2007), 12–14.",
        "Quillan, *Mark*, 12–14.",
        "Quillan, Adela Yarbro. *Mark: A Commentary*. Eastbrook: Larkspur, 2007."),
    "range with hyphen": (
        E(title="Mark", year=2007, publisher="Larkspur", place="Eastbrook",
          people=[P("Quillan", "Adela Yarbro")]),
        "12-14",
        "Adela Yarbro Quillan, *Mark* (Eastbrook: Larkspur, 2007), 12–14.",
        "Quillan, *Mark*, 12–14.",
        "Quillan, Adela Yarbro. *Mark*. Eastbrook: Larkspur, 2007."),
    "series AB": (
        E(title="Mark 1-8", year=2000, publisher="Harrow House", place="Westport", series="Anchor Bible",
          series_number="27", people=[P("Tessaro", "Joel")]),
        "30",
        "Joel Tessaro, *Mark 1-8*, AB 27 (Westport: Harrow House, 2000), 30.",
        "Tessaro, *Mark 1-8*, 30.",
        "Tessaro, Joel. *Mark 1-8*. AB 27. Westport: Harrow House, 2000."),
    "series WBC with range and letter": (
        E(title="Mark", covers_range="8,27-16,20", year=2001, publisher="Nolan Press",
          place="Ashford", series="Word Biblical Commentary", series_number="34b",
          people=[P("Brindle", "Craig A.")]),
        "5",
        "Craig A. Brindle, *Mark 8:27–16:20*, WBC 34B (Ashford: Nolan Press, 2001), 5.",
        "Brindle, *Mark 8:27–16:20*, 5.",
        "Brindle, Craig A. *Mark 8:27–16:20*. WBC 34B. Ashford: Nolan Press, 2001."),
    "two authors, Sacra Pagina": (
        E(title="The Gospel of Mark", year=2002, publisher="Chapel Press", place="Millbrook, MN",
          series="Sacra Pagina", series_number="2",
          people=[P("Oakhurst", "John R"), P("Pellgrave", "D. J.")]),
        "88",
        "John R. Oakhurst and D. J. Pellgrave, *The Gospel of Mark*, SP 2 "
        "(Millbrook, MN: Chapel Press, 2002), 88.",
        "Oakhurst and Pellgrave, *The Gospel of Mark*, 88.",
        "Oakhurst, John R., and D. J. Pellgrave. *The Gospel of Mark*. SP 2. "
        "Millbrook, MN: Chapel Press, 2002."),
    "three authors": (
        E(title="Approaching the New Testament", year=2001, publisher="Hearth", place="Clearwater",
          people=[P("Hollis", "Joel B."), P("McTavish", "Scot"), P("Wrexham", "I. Howard")]),
        "7",
        "Joel B. Hollis, Scot McTavish, and I. Howard Wrexham, *Approaching the New Testament* "
        "(Clearwater: Hearth, 2001), 7.",
        "Hollis, McTavish, and Wrexham, *Approaching the New Testament*, 7.",
        "Hollis, Joel B., Scot McTavish, and I. Howard Wrexham. *Approaching the New Testament*. "
        "Clearwater: Hearth, 2001."),
    "four authors: et al. in notes": (
        E(title="A Long Book", year=2000, publisher="P", place="X",
          people=[P("A", "Al"), P("B", "Bo"), P("C", "Cy"), P("D", "Di")]),
        "1",
        "Al A et al., *A Long Book* (X: P, 2000), 1.",
        "A et al., *A Long Book*, 1.",
        "A, Al, Bo B, Cy C, and Di D. *A Long Book*. X: P, 2000."),
    "edition number": (
        E(title="The Gospel according to Mark", edition=2, year=1989, publisher="Pellham",
          place="Clearwater", people=[P("Ostby", "C. E. B.")]),
        "3",
        "C. E. B. Ostby, *The Gospel According to Mark*, 2nd ed. (Clearwater: Pellham, 1989), 3.",
        "Ostby, *The Gospel According to Mark*, 3.",
        "Ostby, C. E. B. *The Gospel According to Mark*. 2nd ed. Clearwater: Pellham, 1989."),
    "third edition and headline case": (
        E(title="The gospel of Mark", edition=3, year=2017, publisher="P", place="Q",
          people=[P("Dunmore", "William L")]),
        "9",
        "William L. Dunmore, *The Gospel of Mark*, 3rd ed. (Q: P, 2017), 9.",
        "Dunmore, *The Gospel of Mark*, 9.",
        "Dunmore, William L. *The Gospel of Mark*. 3rd ed. Q: P, 2017."),
    "multi-volume, one volume": (
        E(title="The Gospel of Matthew", volume="2", year=1988, publisher="Larkspur",
          place="Kirkhaven", people=[P("Faraday", "W. D."), P("Kettering", "Dale C.")]),
        "61",
        "W. D. Faraday and Dale C. Kettering, *The Gospel of Matthew*, vol. 2 (Kirkhaven: Larkspur, 1988), 61.",
        "Faraday and Kettering, *The Gospel of Matthew*, 2:61.",
        "Faraday, W. D., and Dale C. Kettering. *The Gospel of Matthew*. Vol. 2. Kirkhaven: Larkspur, 1988."),
    "volume without page": (
        E(title="Vangelo di Marco", volume="1", lang="it", year=2018, publisher="Sorgente",
          place="Lucca", people=[P("Valtorta", "Rudolf")]),
        None,
        "Rudolf Valtorta, *Vangelo di Marco*, vol. 1 (Lucca: Sorgente, 2018).",
        "Valtorta, *Vangelo di Marco*.",
        "Valtorta, Rudolf. *Vangelo di Marco*. Vol. 1. Lucca: Sorgente, 2018."),
    "two editors": (
        E(title="Hellenistic Parallels", year=1995, publisher="Abbotsford", place="Ashford, TN",
          people=[P("Ashdown", "M. Eugene", "editor"), P("Lerche", "K.", "editor")]),
        "5",
        "M. Eugene Ashdown and K. Lerche, eds., *Hellenistic Parallels* (Ashford, TN: Abbotsford, 1995), 5.",
        "Ashdown and Lerche, *Hellenistic Parallels*, 5.",
        "Ashdown, M. Eugene, and K. Lerche, eds. *Hellenistic Parallels*. Ashford, TN: Abbotsford, 1995."),
    "one editor": (
        E(title="Anthology", year=1900, publisher="P", place="X",
          people=[P("Gorham", "Philip", "editor")]),
        "2",
        "Philip Gorham, ed., *Anthology* (X: P, 1900), 2.",
        "Gorham, *Anthology*, 2.",
        "Gorham, Philip, ed. *Anthology*. X: P, 1900."),
    "translation": (
        E(title="Homilies on Luke", year=1996, publisher="Northgate University Press",
          place="Bayside, DC",
          people=[P("Hesychion", ""), P("Marlowe", "Joseph T.", "translator")]),
        "14",
        "Hesychion, *Homilies on Luke*, trans. Joseph T. Marlowe (Bayside, DC: Northgate University "
        "Press, 1996), 14.",
        "Hesychion, *Homilies on Luke*, 14.",
        "Hesychion. *Homilies on Luke*. Translated by Joseph T. Marlowe. Bayside, DC: Northgate "
        "University Press, 1996."),
    "translation, edition and series": (
        E(title="Theology of the New Testament", edition=2, year=1955, publisher="Fenwick",
          place="Westport", series="New Testament Library", series_number="3",
          people=[P("Sternfeld", "Rudolf"), P("Calloway", "Kendrick", "translator")]),
        "9",
        "Rudolf Sternfeld, *Theology of the New Testament*, trans. Kendrick Calloway, 2nd ed., NTL 3 "
        "(Westport: Fenwick, 1955), 9.",
        "Sternfeld, *Theology of the New Testament*, 9.",
        "Sternfeld, Rudolf. *Theology of the New Testament*. Translated by Kendrick Calloway. 2nd ed. "
        "NTL 3. Westport: Fenwick, 1955."),
    "author and editor": (
        E(title="Collected Essays", year=1990, publisher="P", place="X",
          people=[P("Ruckert", "Ernst"), P("Hesse", "Hans", "editor")]),
        "8",
        "Ernst Ruckert, *Collected Essays*, ed. Hans Hesse (X: P, 1990), 8.",
        "Ruckert, *Collected Essays*, 8.",
        "Ruckert, Ernst. *Collected Essays*. Edited by Hans Hesse. X: P, 1990."),
    "suffix and particle": (
        E(title="Mark", year=1999, publisher="P", place="X",
          people=[P("Prentiss", "O. W. Jr."), P("van Ommeren", "B.")]),
        "4",
        "O. W. Prentiss Jr. and B. van Ommeren, *Mark* (X: P, 1999), 4.",
        "Prentiss and van Ommeren, *Mark*, 4.",
        "Prentiss, O. W., Jr., and B. van Ommeren. *Mark*. X: P, 1999."),
    "contribution in a host": (
        E(title="Mark", year=1969, kind="contribution", publisher="Harbour", place="Ashford",
          host="Prentiss, C. J., The Harbour Bible Commentary. Vol. 8. General articles, Matthew, Mark",
          people=[P("Blackwood", "H. E.")]),
        "300",
        "H. E. Blackwood, “Mark,” in *The Harbour Bible Commentary*, ed. C. J. Prentiss "
        "(Ashford: Harbour, 1969), 300.",
        "Blackwood, “Mark,” 300.",
        "Blackwood, H. E. “Mark.” In *The Harbour Bible Commentary*. Edited by C. J. Prentiss. "
        "Ashford: Harbour, 1969."),
    "missing publisher and place are marked": (
        E(title="The Making of Mark", year=1985, people=[P("Weatherby", "Werner H.")]),
        "2",
        "Werner H. Weatherby, *The Making of Mark* ([place missing]: [publisher missing], 1985), 2.",
        "Weatherby, *The Making of Mark*, 2.",
        "Weatherby, Werner H. *The Making of Mark*. [place missing]: [publisher missing], 1985."),
    "missing year and author": (
        E(title="Untitled Notes", publisher="P", place="X"),
        "1",
        "[author missing], *Untitled Notes* (X: P, n.d.), 1.",
        "[author missing], *Untitled Notes*, 1.",
        "[author missing]. *Untitled Notes*. X: P, n.d."),
    "italian title keeps casing": (
        E(title="Il Vangelo di Marco", subtitle="Figure di salvezza", lang="it", edition=2,
          year=1995, publisher="Fontanella", place="Lucca", people=[P("Ferrandi", "Joachim")]),
        "10",
        "Joachim Ferrandi, *Il Vangelo di Marco: Figure di salvezza*, 2nd ed. (Lucca: Fontanella, 1995), 10.",
        "Ferrandi, *Il Vangelo di Marco*, 10.",
        "Ferrandi, Joachim. *Il Vangelo di Marco: Figure di salvezza*. 2nd ed. Lucca: Fontanella, 1995."),
}



# ----------------------------------------------------------------------------- P8.7 styles

BOOK = E(title="Mark 1-8", year=2000, publisher="Harrow House", place="Westport",
         series="Anchor Bible", series_number="27", people=[P("Tessaro", "Joel")])
MONO = CASES["monograph"][0]
WBC = CASES["series WBC with range and letter"][0]
TWO = CASES["two authors, Sacra Pagina"][0]
THREE = CASES["three authors"][0]
SEVEN = E(title="A Long Book", year=2000, publisher="P", place="X",
          people=[P(n, "Al") for n in ("Aa", "Bb", "Cc", "Dd", "Ee", "Ff", "Gg")])
VOL = E(title="The Gospel of Matthew", volume="2", edition=2, year=1991, publisher="Kirkhaven Press",
        place="Kirkhaven", series="International Critical Commentary",
        people=[P("Faraday", "W. D."), P("Kettering", "Dale C.")])
CHAPTER = CASES["contribution in a host"][0]
TRANS = CASES["translation, edition and series"][0]
NOPUB = CASES["missing publisher and place are marked"][0]
NOYEAR = CASES["missing year and author"][0]
EDITED = CASES["two editors"][0]
ITALIAN = CASES["italian title keeps casing"][0]

# (edition, page, full note, short note, bibliography)
CHICAGO = {
    "book": (MONO, "61",
             "Paul J. Varnholt, *Invitation to Kestrel* (Garden Vale, NY: Lantern Books, 1978), 61.",
             "Varnholt, *Invitation to Kestrel*, 61.",
             "Varnholt, Paul J. *Invitation to Kestrel*. Garden Vale, NY: Lantern Books, 1978."),
    "commentary in a series (written out), range in the title": (
        BOOK, "30",
        "Joel Tessaro, *Mark 1–8*, Anchor Bible 27 (Westport: Harrow House, 2000), 30.",
        "Tessaro, *Mark 1–8*, 30.",
        "Tessaro, Joel. *Mark 1–8*. Anchor Bible 27. Westport: Harrow House, 2000."),
    "WBC volume with covered range": (
        WBC, "5",
        "Craig A. Brindle, *Mark 8:27–16:20*, Word Biblical Commentary 34B (Ashford: Nolan Press, 2001), 5.",
        "Brindle, *Mark 8:27–16:20*, 5.",
        "Brindle, Craig A. *Mark 8:27–16:20*. Word Biblical Commentary 34B. Ashford: Nolan Press, 2001."),
    "two authors": (
        TWO, "88",
        "John R. Oakhurst and D. J. Pellgrave, *The Gospel of Mark*, Sacra Pagina 2 "
        "(Millbrook, MN: Chapel Press, 2002), 88.",
        "Oakhurst and Pellgrave, *The Gospel of Mark*, 88.",
        "Oakhurst, John R., and D. J. Pellgrave. *The Gospel of Mark*. Sacra Pagina 2. "
        "Millbrook, MN: Chapel Press, 2002."),
    "three authors: et al. in notes, all in the bibliography": (
        THREE, "7",
        "Joel B. Hollis et al., *Approaching the New Testament* (Clearwater: Hearth, 2001), 7.",
        "Hollis et al., *Approaching the New Testament*, 7.",
        "Hollis, Joel B., Scot McTavish, and I. Howard Wrexham. *Approaching the New Testament*. "
        "Clearwater: Hearth, 2001."),
    "seven authors: three and et al. in the bibliography": (
        SEVEN, "1",
        "Al Aa et al., *A Long Book* (X: P, 2000), 1.",
        "Aa et al., *A Long Book*, 1.",
        "Aa, Al, Al Bb, Al Cc, et al. *A Long Book*. X: P, 2000."),
    "one volume of a multivolume commentary, edition, series": (
        VOL, "61-63",
        "W. D. Faraday and Dale C. Kettering, *The Gospel of Matthew*, 2nd ed., vol. 2, "
        "International Critical Commentary (Kirkhaven: Kirkhaven Press, 1991), 61–63.",
        "Faraday and Kettering, *The Gospel of Matthew*, 2:61–63.",
        "Faraday, W. D., and Dale C. Kettering. *The Gospel of Matthew*. 2nd ed. Vol. 2. "
        "International Critical Commentary. Kirkhaven: Kirkhaven Press, 1991."),
    "chapter in an edited volume": (
        CHAPTER, "300",
        "H. E. Blackwood, “Mark,” in *The Harbour Bible Commentary*, ed. C. J. Prentiss "
        "(Ashford: Harbour, 1969), 300.",
        "Blackwood, “Mark,” 300.",
        "Blackwood, H. E. “Mark.” In *The Harbour Bible Commentary*, edited by C. J. Prentiss. "
        "Ashford: Harbour, 1969."),
    "translation, edition and series": (
        TRANS, "9",
        "Rudolf Sternfeld, *Theology of the New Testament*, trans. Kendrick Calloway, 2nd ed., "
        "New Testament Library 3 (Westport: Fenwick, 1955), 9.",
        "Sternfeld, *Theology of the New Testament*, 9.",
        "Sternfeld, Rudolf. *Theology of the New Testament*. Translated by Kendrick Calloway. 2nd ed. "
        "New Testament Library 3. Westport: Fenwick, 1955."),
    "edited volume": (
        EDITED, "5",
        "M. Eugene Ashdown and K. Lerche, eds., *Hellenistic Parallels* (Ashford, TN: Abbotsford, 1995), 5.",
        "Ashdown and Lerche, *Hellenistic Parallels*, 5.",
        "Ashdown, M. Eugene, and K. Lerche, eds. *Hellenistic Parallels*. Ashford, TN: Abbotsford, 1995."),
    "missing publisher and place: left out": (
        NOPUB, "2",
        "Werner H. Weatherby, *The Making of Mark* (1985), 2.",
        "Weatherby, *The Making of Mark*, 2.",
        "Weatherby, Werner H. *The Making of Mark*. 1985."),
    "missing year and author": (
        NOYEAR, "1",
        "*Untitled Notes* (X: P, n.d.), 1.",
        "*Untitled Notes*, 1.",
        "*Untitled Notes*. X: P, n.d."),
    "Italian title keeps its casing": (
        ITALIAN, "10",
        "Joachim Ferrandi, *Il Vangelo di Marco: Figure di salvezza*, 2nd ed. (Lucca: Fontanella, 1995), 10.",
        "Ferrandi, *Il Vangelo di Marco*, 10.",
        "Ferrandi, Joachim. *Il Vangelo di Marco: Figure di salvezza*. 2nd ed. Lucca: Fontanella, 1995."),
}

PBI_CASES = {
    "book": (MONO, "61",
             "P.J. VARNHOLT, *Invitation to Kestrel* (Garden Vale, NY 1978) 61.",
             "VARNHOLT, *Invitation to Kestrel*, 61.",
             "VARNHOLT, P.J., *Invitation to Kestrel* (Garden Vale, NY 1978)."),
    "commentary in a series (abbreviated), no publisher": (
        BOOK, "30",
        "J. TESSARO, *Mark 1–8* (AB 27; Westport 2000) 30.",
        "TESSARO, *Mark 1–8*, 30.",
        "TESSARO, J., *Mark 1–8* (AB 27; Westport 2000)."),
    "WBC volume with covered range": (
        WBC, "5",
        "C.A. BRINDLE, *Mark 8,27–16,20* (WBC 34B; Ashford 2001) 5.",
        "BRINDLE, *Mark 8,27–16,20*, 5.",
        "BRINDLE, C.A., *Mark 8,27–16,20* (WBC 34B; Ashford 2001)."),
    "two authors joined by an en dash": (
        TWO, "88",
        "J.R. OAKHURST – D.J. PELLGRAVE, *The Gospel of Mark* (SP 2; Millbrook, MN 2002) 88.",
        "OAKHURST – PELLGRAVE, *The Gospel of Mark*, 88.",
        "OAKHURST, J.R. – D.J. PELLGRAVE, *The Gospel of Mark* (SP 2; Millbrook, MN 2002)."),
    "three authors": (
        THREE, "7",
        "J.B. HOLLIS – S. MCTAVISH – I.H. WREXHAM, *Approaching the New Testament* (Clearwater 2001) 7.",
        "HOLLIS – MCTAVISH – WREXHAM, *Approaching the New Testament*, 7.",
        "HOLLIS, J.B. – S. MCTAVISH – I.H. WREXHAM, *Approaching the New Testament* (Clearwater 2001)."),
    "seven authors: et al.": (
        SEVEN, "1",
        "A. AA et al., *A Long Book* (X 2000) 1.",
        "AA et al., *A Long Book*, 1.",
        "AA, A. et al., *A Long Book* (X 2000)."),
    "volume as a Roman numeral, edition as a superscript, page range with a hyphen": (
        VOL, "61–63",
        "W.D. FARADAY – D.C. KETTERING, *The Gospel of Matthew* (ICC; Kirkhaven ²1991) II, 61-63.",
        "FARADAY – KETTERING, *The Gospel of Matthew*, II, 61-63.",
        "FARADAY, W.D. – D.C. KETTERING, *The Gospel of Matthew* (ICC; Kirkhaven ²1991) II."),
    "chapter in an edited volume": (
        CHAPTER, "300",
        "H.E. BLACKWOOD, “Mark”, *The Harbour Bible Commentary* (ed. C.J. PRENTISS) (Ashford 1969) 300.",
        "BLACKWOOD, “Mark”, 300.",
        "BLACKWOOD, H.E., “Mark”, *The Harbour Bible Commentary* (ed. C.J. PRENTISS) (Ashford 1969)."),
    "translation, edition and series": (
        TRANS, "9",
        "R. STERNFELD, *Theology of the New Testament* (trans. K. CALLOWAY) (NTL 3; Westport ²1955) 9.",
        "STERNFELD, *Theology of the New Testament*, 9.",
        "STERNFELD, R., *Theology of the New Testament* (trans. K. CALLOWAY) (NTL 3; Westport ²1955)."),
    "edited volume": (
        EDITED, "5",
        "M.E. ASHDOWN – K. LERCHE (eds.), *Hellenistic Parallels* (Ashford, TN 1995) 5.",
        "ASHDOWN – LERCHE, *Hellenistic Parallels*, 5.",
        "ASHDOWN, M.E. – K. LERCHE (eds.), *Hellenistic Parallels* (Ashford, TN 1995)."),
    "missing place: year only": (
        NOPUB, "2",
        "W.H. WEATHERBY, *The Making of Mark* (1985) 2.",
        "WEATHERBY, *The Making of Mark*, 2.",
        "WEATHERBY, W.H., *The Making of Mark* (1985)."),
    "missing year and author": (
        NOYEAR, "1",
        "*Untitled Notes* (X n.d.) 1.",
        "*Untitled Notes*, 1.",
        "*Untitled Notes* (X n.d.)."),
    "Italian title, subtitle in roman": (
        ITALIAN, "10",
        "J. FERRANDI, *Il Vangelo di Marco*. Figure di salvezza (Lucca ²1995) 10.",
        "FERRANDI, *Il Vangelo di Marco*, 10.",
        "FERRANDI, J., *Il Vangelo di Marco*. Figure di salvezza (Lucca ²1995)."),
}


@pytest.mark.parametrize("style,cases", [("chicago", CHICAGO), ("biblicum", PBI_CASES)])
def test_style_golden(style, cases):
    bad = []
    for name, (ed, page, full, short, bib) in cases.items():
        got = cite.cite(ed, page, style=style)
        for label, want, have in (("full", full, got.full_note), ("short", short, got.short_note),
                                  ("bib", bib, got.bibliography)):
            if want != have:
                bad.append(f"{name} [{label}]\n  want {want}\n  got  {have}")
    assert not bad, "\n" + "\n".join(bad)


def test_default_style_is_chicago():
    assert cite.DEFAULT_STYLE == "chicago"
    assert cite.cite(BOOK, "30") == cite.cite(BOOK, "30", style="chicago")
    assert cite.norm_style(None) == cite.norm_style("") == "chicago"
    assert cite.norm_style("PBI") == cite.norm_style("Biblica") == "biblicum"
    with pytest.raises(ValueError):
        cite.norm_style("apa")


def test_missing_fields_listed_not_invented():
    for st in ("chicago", "biblicum"):
        got = cite.cite(NOPUB, "2", style=st)
        assert got.missing == ["place", "publisher"]
        assert "missing" not in got.full_note and "missing" not in got.bibliography
    assert sorted(cite.cite(NOYEAR, "1", style="chicago").missing) == ["author", "year"]


def test_biblicum_small_caps_markup():
    html = cite.cite(BOOK, "30", "html", "biblicum").full_note
    assert html == ('J. <span style="font-variant:small-caps">Tessaro</span>, <i>Mark 1–8</i> '
                    "(AB 27; Westport 2000) 30.")
    plain = cite.cite(BOOK, "30", "plain", "biblicum").full_note
    assert plain == "J. TESSARO, Mark 1–8 (AB 27; Westport 2000) 30."


def test_initials():
    assert cite.initials("Paul J.") == "P.J."
    assert cite.initials("Jean-Paul") == "J.-P."
    assert cite.initials("C. E. B.") == "C.E.B."
    assert cite.initials("O. W. Jr.") == "O.W."
    assert cite.pbi_name(P("Prentiss", "O. W. Jr.")) == "O.W. <sc>Prentiss</sc> Jr."


@pytest.mark.parametrize("text,chicago,biblicum", [
    ("Mk 1,16-20", "Mark 1:16–20", "Mk 1,16-20"),
    ("Mark 1:16", "Mark 1:16", "Mk 1,16"),
    ("Mc 1,16-2,12", "Mark 1:16–2:12", "Mk 1,16 – 2,12"),
    ("Mt 5,3; 6,9-13", "Matt. 5:3; 6:9–13", "Mt 5,3; 6,9-13"),
    ("Mt 5:3; Lc 7,46", "Matt. 5:3; Luke 7:46", "Mt 5,3; Lk 7,46"),
    ("Gen 2-3", "Gen. 2–3", "Gen 2–3"),
    ("1 Cor 13,4", "1 Cor. 13:4", "1 Cor 13,4"),
    ("Gv 3,16", "John 3:16", "Jn 3,16"),
    ("Mk 4,26ff", "Mark 4:26ff.", "Mk 4,26ff."),
    ("no reference here", "no reference here", "no reference here"),
])
def test_bible_refs(text, chicago, biblicum):
    assert cite.format_ref(text, "chicago") == chicago
    assert cite.format_ref(text, "biblicum") == biblicum
    assert cite.format_ref(text) == chicago


def test_every_osis_book_has_both_forms():
    import bibleref
    books = {b for b in bibleref._load_versification()}
    assert books <= set(cite.BOOKS), sorted(books - set(cite.BOOKS))


def test_twenty_books():
    assert len(CASES) >= 20
    bad = []
    for name, (ed, page, full, short, bib) in CASES.items():
        got = cite.cite(ed, page, style="sbl")
        for label, want, have in (("full", full, got.full_note), ("short", short, got.short_note),
                                  ("bib", bib, got.bibliography)):
            if want != have:
                bad.append(f"{name} [{label}]\n  want {want}\n  got  {have}")
    assert not bad, "\n" + "\n".join(bad)


def test_missing_list():
    got = cite.cite(CASES["missing publisher and place are marked"][0], "2", style="sbl")
    assert got.missing == ["place", "publisher"]
    assert cite.cite(CASES["monograph"][0], "1", style="sbl").missing == []


def test_markup():
    ed = CASES["monograph"][0]
    assert "<i>Invitation to Kestrel</i>" in cite.cite(ed, 1, "html").full_note
    assert "*" not in cite.cite(ed, 1, "plain").full_note


def test_csl_and_bibtex_fields():
    ed = CASES["series WBC with range and letter"][0]
    c = cite.csl_entry(ed)
    assert c["collection-title"] == "Word Biblical Commentary"
    assert c["collection-number"] == "34B"
    assert c["issued"] == {"date-parts": [[2001]]}
    bare = cite.csl_entry(CASES["missing publisher and place are marked"][0])
    assert "publisher" not in bare and "publisher-place" not in bare  # not invented
    assert "Missing in catalog: publisher, place" == bare["note"]
    b = cite.bib_entry(ed, "evans2001mark")
    assert "series = {Word Biblical Commentary}" in b and "number = {34B}" in b
    bare = cite.bib_entry(CASES["missing publisher and place are marked"][0], "k")
    assert "publisher =" not in bare and "location =" not in bare and "annote" in bare
    t = cite.csl_entry(CASES["translation"][0])
    assert t["translator"] == [{"given": "Joseph T.", "family": "Marlowe"}]
    assert t["author"] == [{"literal": "Hesychion"}]
    assert cite.csl_name(P("van Ommeren", "B."))["non-dropping-particle"] == "van"


def test_bibtex_escape_and_keys():
    ed = E(edition_id="e1", title="Law & Order", year=2000, people=[P("Smith", "A")])
    assert r"Law \& Order" in cite.bib_entry(ed, "k")
    eds = [E(edition_id="a", title="Mark", year=2000, people=[P("Smith", "A")]),
           E(edition_id="b", title="Mark", year=2000, people=[P("Smith", "B")])]
    keys = cite.cite_keys(eds)
    assert len(set(keys.values())) == 2


def test_reads_enriched_values_at_run_time(tmp_path):
    """A catalog row that gains a publisher later renders it with no code change."""
    import sqlite3
    db = tmp_path / "c.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
    CREATE TABLE people (person_id, display, family, given);
    CREATE TABLE works (work_id, kind);
    CREATE TABLE series (series_id, name);
    CREATE TABLE editions (edition_id, work_id, title, subtitle, year, original_year, edition,
        volume, covers_range, lang, publisher, place, series_id, series_number, host, isbn);
    CREATE TABLE edition_people (edition_id, person_id, role, ord);
    INSERT INTO people VALUES ('p1','Paul J Varnholt','Varnholt','Paul J');
    INSERT INTO works VALUES ('w1','book');
    INSERT INTO editions (edition_id, work_id, title, year, lang) VALUES ('e1','w1','Invitation to Kestrel',1978,'en');
    INSERT INTO edition_people VALUES ('e1','p1','author',0);
    """)
    con.commit()
    before = cite.cite(cite.load_editions(db)[0], 1)
    assert before.full_note == "Paul J. Varnholt, *Invitation to Kestrel* (1978), 1."
    assert before.missing == ["place", "publisher"]
    con.execute("UPDATE editions SET publisher='Lantern Books', place='Garden Vale, NY'")
    con.commit()
    after = cite.cite(cite.load_editions(db)[0], 1)
    assert after.full_note == "Paul J. Varnholt, *Invitation to Kestrel* (Garden Vale, NY: Lantern Books, 1978), 1."
    assert cite.cite(cite.load_editions(db)[0], 1, style="biblicum").full_note == \
        "P.J. VARNHOLT, *Invitation to Kestrel* (Garden Vale, NY 1978) 1."
    con.close()


REAL = cite.find_db()


@pytest.mark.data
@pytest.mark.skipif(not REAL.exists(), reason="no build/catalog.sqlite")
def test_real_catalog_renders_and_validates(tmp_path):
    eds = cite.load_editions(REAL)
    assert len(eds) > 100
    for e in eds:
        for st in cite.STYLES:
            c = cite.cite(e, "1", style=st)
            assert c.full_note and c.short_note and c.bibliography, (e.edition_id, st)
            assert "None" not in c.full_note + c.bibliography, (e.edition_id, st)
            assert "<sc>" not in c.full_note and "()" not in c.full_note, (e.edition_id, st)
    stats = cite.export(REAL, tmp_path)
    assert stats["editions"] == len(eds)
    assert len(json.loads((tmp_path / "catalog.csl.json").read_text())) == len(eds)
    probs = [p for p in cite.check(tmp_path)]
    assert not probs, probs[:5]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
