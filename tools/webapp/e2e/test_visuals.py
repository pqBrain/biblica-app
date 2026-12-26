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
    # after a drag with the mouse, Enter still opens the person in focus
    noah = page.locator(".vt-p", has_text="Noah").first
    noah.focus()
    box = page.locator(".vt-canvas").bounding_box()
    page.mouse.move(box["x"] + 20, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + 80, box["y"] + box["height"] / 2, steps=4)
    page.mouse.up()
    noah.focus()
    page.keyboard.press("Enter")
    expect(page.locator(".vt-side h2")).to_have_text("Noah")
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


def test_satellite_pictures_come_from_the_free_service_with_its_credit(open_page):
    p = open_page()
    asked: list[str] = []
    p.page.on("request", lambda r: "tiles.maps.eox.at" in r.url and asked.append(r.url))
    page = p.go("#/visual?view=map&item=Jerusalem@Josh.10.1")
    expect(page.locator(".viz-map.sat .viz-sat image").first).to_be_attached()
    expect(page.locator(".viz-credit")).to_contain_text("EOxCloudless")
    page.wait_for_timeout(400)
    assert 0 < len(asked) <= 40, len(asked)
    before = len(asked)
    for _ in range(4):                      # nothing is asked for while the map still moves
        page.click(".viz-zoom [data-z='0.6']")
    page.wait_for_timeout(600)
    zooms = {u.split("/g/")[1].split("/")[0] for u in asked[before:]}
    assert 0 < len(zooms) <= 2, zooms


def test_the_drawn_map_keeps_its_colours_while_no_picture_has_come(open_page):
    p = open_page()
    p.page.route("https://tiles.maps.eox.at/**", lambda r: None)      # neither a picture nor an error
    page = p.go("#/visual")                 # a page opened on the map would never finish loading
    page.evaluate("location.hash = '#/visual?view=map&item=Jerusalem@Josh.10.1'")
    expect(page.locator(".viz-sat image").first).to_be_attached()
    expect(page.locator(".vpl .viz-map:not(.sat)")).to_be_visible()
    expect(page.locator(".viz-credit")).to_be_hidden()


def test_the_drawn_map_shows_when_the_picture_service_is_silent(open_page):
    p = open_page()
    p.page.route("https://tiles.maps.eox.at/**", lambda r: r.abort())
    p.page.route("https://upload.wikimedia.org/**", lambda r: r.abort())
    page = p.go("#/visual?view=map&item=Jerusalem@Josh.10.1")
    expect(page.locator(".vpl .viz-map:not(.sat)")).to_be_visible()
    expect(page.locator(".viz-credit")).to_be_hidden()
    expect(page.locator(".viz-land").first).to_be_attached()
    expect(page.locator(".vpl figure, .vpl-list a[data-id='Abana@2Kgs.5.12'] img")).to_have_count(0)
    p.errors[:] = [e for e in p.errors if "upload.wikimedia.org" not in e and "tiles.maps.eox.at" not in e]
