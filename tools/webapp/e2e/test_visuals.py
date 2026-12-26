"""End-to-end: the events and Paul's journeys of the Visuals page, on their own and for a passage
(P8.65). They read data/viz only, so they need no library."""
from __future__ import annotations

from playwright.sync_api import expect


def test_events_and_journeys_of_a_passage(open_page):
    p = open_page()
    page = p.go("#/visual?view=event&ref=Matt.2.1-Matt.2.12")
    expect(page.locator(".ve-now h2")).to_be_visible()
    expect(page.locator("button[data-event]")).to_have_count(2)
    expect(page.locator(".viz-tl-ev, .ve-parts")).to_have_count(0)
    page = p.go("#/visual?view=way&ref=Acts.13.1-Acts.13.12")
    expect(page.locator(".vj-tabs a[aria-current]")).to_have_attribute("href", "#/visual?view=way&item=first")
    expect(page.locator(".vj-list button").first).to_be_visible()
    page = p.go("#/visual?view=way&ref=Matt.2.1-Matt.2.12")
    expect(page.locator("#viz-body .viz-pad.mute")).to_be_visible()
    expect(page.locator(".viz-tl-ev")).to_have_count(0)


def test_a_tap_on_a_picture_stays_there_also_with_the_box_ticked(open_page):
    p = open_page()
    page = p.go("#/visual?view=event")
    page.check("#vzjump")
    page.locator(".vj-stop circle").last.click(force=True)
    expect(page.locator(".vj-stop circle").last).to_be_attached()
    assert page.evaluate("location.hash.startsWith('#/visual?')")


def test_verse_references_open_nothing_until_the_box_is_ticked(open_page):
    p = open_page()
    page = p.go("#/visual?view=event")
    ref = page.locator(".ve-now a[href^='#/bible']:not(.btn)").first
    expect(ref).to_be_visible()
    expect(page.locator(".ve-read .vz-read")).to_be_hidden()
    ref.click(force=True)
    ref.press("Enter")
    assert page.evaluate("location.hash") == "#/visual?view=event"
    page.check("#vzjump")
    expect(page.locator(".ve-read .vz-read")).to_be_visible()
    ref.click()
    page.wait_for_function("location.hash.startsWith('#/bible?')")


def test_the_family_tree_opens_at_the_passage(open_page):
    p = open_page()
    page = p.go("#/visual?view=gen&ref=Matt.1.1-Matt.1.17")
    expect(page.locator(".vt-p.lit", has_text="Judah")).to_be_visible()
    expect(page.locator(".vt-passages button[aria-pressed='true']")).to_have_count(1)
    page.get_by_role("button", name="Whole tree").click()
    page.locator(".vt-p", has_text="Adam").first.click()
    expect(page.locator(".vt-side h2")).to_have_text("Adam")
    assert page.evaluate("location.hash") == "#/visual?view=gen&ref=Matt.1.1-Matt.1.17"


def test_the_first_page_has_a_card_per_view_and_finds_names(open_page):
    p = open_page()
    page = p.go("#/visual")
    expect(page.locator(".vh-card")).to_have_count(7)
    page.locator(".vh-find input").fill("nazar")
    expect(page.locator(".vh-find li a").first).to_contain_text("Nazareth")
    page.locator(".vh-find li a").first.click()
    expect(page.locator(".vpl-side h2")).to_have_text("Nazareth")


def test_choosing_a_place_keeps_the_page_and_names_it_in_the_address(open_page):
    p = open_page()
    page = p.go("#/visual?view=map")
    expect(page.locator(".vpl-side h2")).to_have_text("Jerusalem")
    page.locator(".vpl-list input").fill("capernaum")
    page.locator(".vpl-list li:not([hidden]) a").first.click()
    expect(page.locator(".vpl-side h2")).to_have_text("Capernaum")
    assert "item=Capernaum" in page.evaluate("location.hash")
