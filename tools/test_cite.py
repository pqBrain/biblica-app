# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest>=8", "citeproc-py>=0.6", "citeproc-py-styles>=0.1", "pybtex>=0.24", "jsonschema>=4"]
# ///
"""Tests for tools/cite.py. Run: uv run tools/test_cite.py  (or pytest tools/test_cite.py)

The 20 cases are hand-written SBL Handbook (2nd ed.) examples: the expected strings were typed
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
        E(title="Invitation to Mark", year=1978, publisher="Image Books", place="Garden City, NY",
          people=[P("Achtemeier", "Paul J")]),
        "61",
        "Paul J. Achtemeier, *Invitation to Mark* (Garden City, NY: Image Books, 1978), 61.",
        "Achtemeier, *Invitation to Mark*, 61.",
        "Achtemeier, Paul J. *Invitation to Mark*. Garden City, NY: Image Books, 1978."),
    "subtitle": (
        E(title="Mark", subtitle="A Commentary", year=2007, publisher="Fortress", place="Minneapolis",
          people=[P("Collins", "Adela Yarbro")]),
        "12–14",
        "Adela Yarbro Collins, *Mark: A Commentary* (Minneapolis: Fortress, 2007), 12–14.",
        "Collins, *Mark*, 12–14.",
        "Collins, Adela Yarbro. *Mark: A Commentary*. Minneapolis: Fortress, 2007."),
    "range with hyphen": (
        E(title="Mark", year=2007, publisher="Fortress", place="Minneapolis",
          people=[P("Collins", "Adela Yarbro")]),
        "12-14",
        "Adela Yarbro Collins, *Mark* (Minneapolis: Fortress, 2007), 12–14.",
        "Collins, *Mark*, 12–14.",
        "Collins, Adela Yarbro. *Mark*. Minneapolis: Fortress, 2007."),
    "series AB": (
        E(title="Mark 1-8", year=2000, publisher="Doubleday", place="New York", series="Anchor Bible",
          series_number="27", people=[P("Marcus", "Joel")]),
        "30",
        "Joel Marcus, *Mark 1-8*, AB 27 (New York: Doubleday, 2000), 30.",
        "Marcus, *Mark 1-8*, 30.",
        "Marcus, Joel. *Mark 1-8*. AB 27. New York: Doubleday, 2000."),
    "series WBC with range and letter": (
        E(title="Mark", covers_range="8,27-16,20", year=2001, publisher="Thomas Nelson",
          place="Nashville", series="Word Biblical Commentary", series_number="34b",
          people=[P("Evans", "Craig A.")]),
        "5",
        "Craig A. Evans, *Mark 8:27–16:20*, WBC 34B (Nashville: Thomas Nelson, 2001), 5.",
        "Evans, *Mark 8:27–16:20*, 5.",
        "Evans, Craig A. *Mark 8:27–16:20*. WBC 34B. Nashville: Thomas Nelson, 2001."),
    "two authors, Sacra Pagina": (
        E(title="The Gospel of Mark", year=2002, publisher="Liturgical Press", place="Collegeville, MN",
          series="Sacra Pagina", series_number="2",
          people=[P("Donahue", "John R"), P("Harrington", "D. J.")]),
        "88",
        "John R. Donahue and D. J. Harrington, *The Gospel of Mark*, SP 2 "
        "(Collegeville, MN: Liturgical Press, 2002), 88.",
        "Donahue and Harrington, *The Gospel of Mark*, 88.",
        "Donahue, John R., and D. J. Harrington. *The Gospel of Mark*. SP 2. "
        "Collegeville, MN: Liturgical Press, 2002."),
    "three authors": (
        E(title="Introducing the New Testament", year=2001, publisher="Baker", place="Grand Rapids",
          people=[P("Green", "Joel B."), P("McKnight", "Scot"), P("Marshall", "I. Howard")]),
        "7",
        "Joel B. Green, Scot McKnight, and I. Howard Marshall, *Introducing the New Testament* "
        "(Grand Rapids: Baker, 2001), 7.",
        "Green, McKnight, and Marshall, *Introducing the New Testament*, 7.",
        "Green, Joel B., Scot McKnight, and I. Howard Marshall. *Introducing the New Testament*. "
        "Grand Rapids: Baker, 2001."),
    "four authors: et al. in notes": (
        E(title="A Long Book", year=2000, publisher="P", place="X",
          people=[P("A", "Al"), P("B", "Bo"), P("C", "Cy"), P("D", "Di")]),
        "1",
        "Al A et al., *A Long Book* (X: P, 2000), 1.",
        "A et al., *A Long Book*, 1.",
        "A, Al, Bo B, Cy C, and Di D. *A Long Book*. X: P, 2000."),
    "edition number": (
        E(title="The Gospel according to Mark", edition=2, year=1989, publisher="Eerdmans",
          place="Grand Rapids", people=[P("Cranfield", "C. E. B.")]),
        "3",
        "C. E. B. Cranfield, *The Gospel According to Mark*, 2nd ed. (Grand Rapids: Eerdmans, 1989), 3.",
        "Cranfield, *The Gospel According to Mark*, 3.",
        "Cranfield, C. E. B. *The Gospel According to Mark*. 2nd ed. Grand Rapids: Eerdmans, 1989."),
    "third edition and headline case": (
        E(title="The gospel of Mark", edition=3, year=2017, publisher="P", place="Q",
          people=[P("Lane", "William L")]),
        "9",
        "William L. Lane, *The Gospel of Mark*, 3rd ed. (Q: P, 2017), 9.",
        "Lane, *The Gospel of Mark*, 9.",
        "Lane, William L. *The Gospel of Mark*. 3rd ed. Q: P, 2017."),
    "multi-volume, one volume": (
        E(title="The Gospel of Matthew", volume="2", year=1988, publisher="Fortress",
          place="Edinburgh", people=[P("Davies", "W. D."), P("Allison", "Dale C.")]),
        "61",
        "W. D. Davies and Dale C. Allison, *The Gospel of Matthew*, vol. 2 (Edinburgh: Fortress, 1988), 61.",
        "Davies and Allison, *The Gospel of Matthew*, 2:61.",
        "Davies, W. D., and Dale C. Allison. *The Gospel of Matthew*. Vol. 2. Edinburgh: Fortress, 1988."),
    "volume without page": (
        E(title="Vangelo di Marco", volume="1", lang="it", year=2018, publisher="Paideia",
          place="Brescia", people=[P("Pesch", "Rudolf")]),
        None,
        "Rudolf Pesch, *Vangelo di Marco*, vol. 1 (Brescia: Paideia, 2018).",
        "Pesch, *Vangelo di Marco*.",
        "Pesch, Rudolf. *Vangelo di Marco*. Vol. 1. Brescia: Paideia, 2018."),
    "two editors": (
        E(title="Hellenistic Commentary", year=1995, publisher="Abingdon", place="Nashville, TN",
          people=[P("Boring", "M. Eugene", "editor"), P("Berger", "K.", "editor")]),
        "5",
        "M. Eugene Boring and K. Berger, eds., *Hellenistic Commentary* (Nashville, TN: Abingdon, 1995), 5.",
        "Boring and Berger, *Hellenistic Commentary*, 5.",
        "Boring, M. Eugene, and K. Berger, eds. *Hellenistic Commentary*. Nashville, TN: Abingdon, 1995."),
    "one editor": (
        E(title="Anthology", year=1900, publisher="P", place="X",
          people=[P("Schaff", "Philip", "editor")]),
        "2",
        "Philip Schaff, ed., *Anthology* (X: P, 1900), 2.",
        "Schaff, *Anthology*, 2.",
        "Schaff, Philip, ed. *Anthology*. X: P, 1900."),
    "translation": (
        E(title="Homilies on Luke", year=1996, publisher="Catholic University of America Press",
          place="Washington, DC",
          people=[P("Origen", ""), P("Lienhard", "Joseph T.", "translator")]),
        "14",
        "Origen, *Homilies on Luke*, trans. Joseph T. Lienhard (Washington, DC: Catholic University "
        "of America Press, 1996), 14.",
        "Origen, *Homilies on Luke*, 14.",
        "Origen. *Homilies on Luke*. Translated by Joseph T. Lienhard. Washington, DC: Catholic "
        "University of America Press, 1996."),
    "translation, edition and series": (
        E(title="Theology of the New Testament", edition=2, year=1955, publisher="Scribner",
          place="New York", series="New Testament Library", series_number="3",
          people=[P("Bultmann", "Rudolf"), P("Grobel", "Kendrick", "translator")]),
        "9",
        "Rudolf Bultmann, *Theology of the New Testament*, trans. Kendrick Grobel, 2nd ed., NTL 3 "
        "(New York: Scribner, 1955), 9.",
        "Bultmann, *Theology of the New Testament*, 9.",
        "Bultmann, Rudolf. *Theology of the New Testament*. Translated by Kendrick Grobel. 2nd ed. "
        "NTL 3. New York: Scribner, 1955."),
    "author and editor": (
        E(title="Collected Essays", year=1990, publisher="P", place="X",
          people=[P("Lohmeyer", "Ernst"), P("Meyer", "Hans", "editor")]),
        "8",
        "Ernst Lohmeyer, *Collected Essays*, ed. Hans Meyer (X: P, 1990), 8.",
        "Lohmeyer, *Collected Essays*, 8.",
        "Lohmeyer, Ernst. *Collected Essays*. Edited by Hans Meyer. X: P, 1990."),
    "suffix and particle": (
        E(title="Mark", year=1999, publisher="P", place="X",
          people=[P("Allen", "O. W. Jr."), P("van Iersel", "B.")]),
        "4",
        "O. W. Allen Jr. and B. van Iersel, *Mark* (X: P, 1999), 4.",
        "Allen and van Iersel, *Mark*, 4.",
        "Allen, O. W., Jr., and B. van Iersel. *Mark*. X: P, 1999."),
    "contribution in a host": (
        E(title="Mark", year=1969, kind="contribution", publisher="Broadman", place="Nashville",
          host="Allen, C. J., The Broadman Bible Commentary. Vol. 8. General articles, Matthew, Mark",
          people=[P("Turlington", "H. E.")]),
        "300",
        "H. E. Turlington, “Mark,” in *The Broadman Bible Commentary*, ed. C. J. Allen "
        "(Nashville: Broadman, 1969), 300.",
        "Turlington, “Mark,” 300.",
        "Turlington, H. E. “Mark.” In *The Broadman Bible Commentary*. Edited by C. J. Allen. "
        "Nashville: Broadman, 1969."),
    "missing publisher and place are marked": (
        E(title="The Making of Mark", year=1985, people=[P("Kelber", "Werner H.")]),
        "2",
        "Werner H. Kelber, *The Making of Mark* ([place missing]: [publisher missing], 1985), 2.",
        "Kelber, *The Making of Mark*, 2.",
        "Kelber, Werner H. *The Making of Mark*. [place missing]: [publisher missing], 1985."),
    "missing year and author": (
        E(title="Untitled Notes", publisher="P", place="X"),
        "1",
        "[author missing], *Untitled Notes* (X: P, n.d.), 1.",
        "[author missing], *Untitled Notes*, 1.",
        "[author missing]. *Untitled Notes*. X: P, n.d."),
    "italian title keeps casing": (
        E(title="Il Vangelo di Marco", subtitle="Immagini di redenzione", lang="it", edition=2,
          year=1995, publisher="Queriniana", place="Brescia", people=[P("Gnilka", "Joachim")]),
        "10",
        "Joachim Gnilka, *Il Vangelo di Marco: Immagini di redenzione*, 2nd ed. (Brescia: Queriniana, 1995), 10.",
        "Gnilka, *Il Vangelo di Marco*, 10.",
        "Gnilka, Joachim. *Il Vangelo di Marco: Immagini di redenzione*. 2nd ed. Brescia: Queriniana, 1995."),
}


def test_twenty_books():
    assert len(CASES) >= 20
    bad = []
    for name, (ed, page, full, short, bib) in CASES.items():
        got = cite.cite(ed, page)
        for label, want, have in (("full", full, got.full_note), ("short", short, got.short_note),
                                  ("bib", bib, got.bibliography)):
            if want != have:
                bad.append(f"{name} [{label}]\n  want {want}\n  got  {have}")
    assert not bad, "\n" + "\n".join(bad)


def test_missing_list():
    got = cite.cite(CASES["missing publisher and place are marked"][0], "2")
    assert got.missing == ["place", "publisher"]
    assert cite.cite(CASES["monograph"][0], "1").missing == []


def test_markup():
    ed = CASES["monograph"][0]
    assert "<i>Invitation to Mark</i>" in cite.cite(ed, 1, "html").full_note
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
    assert t["translator"] == [{"given": "Joseph T.", "family": "Lienhard"}]
    assert t["author"] == [{"literal": "Origen"}]
    assert cite.csl_name(P("van Iersel", "B."))["non-dropping-particle"] == "van"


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
    INSERT INTO people VALUES ('p1','Paul J Achtemeier','Achtemeier','Paul J');
    INSERT INTO works VALUES ('w1','book');
    INSERT INTO editions (edition_id, work_id, title, year, lang) VALUES ('e1','w1','Invitation to Mark',1978,'en');
    INSERT INTO edition_people VALUES ('e1','p1','author',0);
    """)
    con.commit()
    before = cite.cite(cite.load_editions(db)[0], 1)
    assert "[publisher missing]" in before.full_note
    con.execute("UPDATE editions SET publisher='Image Books', place='Garden City, NY'")
    con.commit()
    after = cite.cite(cite.load_editions(db)[0], 1)
    assert after.full_note == "Paul J. Achtemeier, *Invitation to Mark* (Garden City, NY: Image Books, 1978), 1."
    con.close()


REAL = cite.find_db()


@pytest.mark.skipif(not REAL.exists(), reason="no build/catalog.sqlite")
def test_real_catalog_renders_and_validates(tmp_path):
    eds = cite.load_editions(REAL)
    assert len(eds) > 100
    for e in eds:
        c = cite.cite(e, "1")
        assert c.full_note and c.short_note and c.bibliography
        assert "None" not in c.full_note
    stats = cite.export(REAL, tmp_path)
    assert stats["editions"] == len(eds)
    assert len(json.loads((tmp_path / "catalog.csl.json").read_text())) == len(eds)
    probs = [p for p in cite.check(tmp_path)]
    assert not probs, probs[:5]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
