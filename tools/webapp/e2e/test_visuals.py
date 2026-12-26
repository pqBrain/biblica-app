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


def test_ticked_box_opens_commentaries_from_the_events_map(open_page):
    p = open_page()
    page = p.go("#/visual?view=event")
    page.check("#vzjump")
    page.locator(".vj-stop circle").last.click(force=True)
    page.wait_for_function("location.hash.startsWith('#/verse?ref=')")
