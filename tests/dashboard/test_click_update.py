"""After an update of the bot, a dashboard that is still open loads the new page by itself, but never in the middle of something."""

import pytest

from app.dashboard.page import _build, page_version

expect = pytest.importorskip("playwright.sync_api").expect

ASK_NOW = "() => Alpine.$data(document.body).pollWahaStatus()"
NOT_TOUCHED = "() => { Alpine.$data(document.body)._lastTouch = 0; }"


def _ask(person, is_quiet=True):
    """The page asks for the status, as it does every 10 seconds. Returns: is it still the same page?"""
    if is_quiet:
        person.page.evaluate(NOT_TOUCHED)
    person.page.evaluate(ASK_NOW)
    person.page.wait_for_timeout(300)
    return person.page.evaluate("() => window.isOldPage === true")


def _update_the_bot(person, version="newer"):
    """From now on the server says that it has another page."""
    status = {**person.saved("waha/status"), "page_version": version}
    person.page.unroute("**/api/waha/status")
    person.page.route("**/api/waha/status", lambda route: route.fulfill(json=status))


def test_the_page_knows_its_version(person):
    assert person.page.evaluate("document.documentElement.dataset.version") == page_version()
    assert person.saved("waha/status")["page_version"] == page_version()
    assert "{{" not in _build()["index.html"][0].split("<body")[0]
    person.page.evaluate("window.isOldPage = true")
    assert _ask(person)  # no update: nothing happens


def test_an_open_page_updates_itself_when_nobody_is_busy(person):
    page = person.page
    page.evaluate("window.isOldPage = true")

    # A window is open: the update waits, and what was typed stays
    person.go_to("My commands")
    _update_the_bot(person)
    person.click("New command")
    person.field("Words", person.window).fill("half a wo")
    assert _ask(person)
    expect(person.field("Words", person.window)).to_have_value("half a wo")
    person.field("Words", person.window).fill("")
    page.keyboard.press("Escape")
    expect(page.locator("dialog[open]")).to_have_count(0)

    # Something is typed and not saved yet
    person.go_to("Blacklist")
    number = page.locator("input[type=tel]").locator("visible=true").first
    number.fill("15550100100")
    assert _ask(person)
    number.fill("")
    person.go_to("Features")
    page.get_by_role("tab", name="Voice to text").click()
    limit = person.field("Longest voice message")
    saved = limit.input_value()
    limit.select_option("1200")
    assert _ask(person)
    limit.select_option(saved)

    # Somebody has just touched the page
    page.mouse.wheel(0, 200)
    page.wait_for_function("window.scrollY === 200")
    assert _ask(person, is_quiet=False)

    # Now nobody is busy: the new page comes, in the same place
    page.evaluate(NOT_TOUCHED)
    with page.expect_navigation():
        page.evaluate(f"() => {{ ({ASK_NOW})(); }}")
    person.is_told("The dashboard was updated")
    expect(page.get_by_role("heading", level=1)).to_have_text("Features")
    expect(page.get_by_role("tab", name="Voice to text")).to_have_attribute("aria-selected", "true")
    page.wait_for_function("window.scrollY === 200")

    # The server still says "newer" (the new page did not arrive): it must not load again and again
    expect(page.locator(".toast")).to_have_count(0)
    page.evaluate("window.isOldPage = true")
    assert _ask(person)

    # The next update is loaded again
    _update_the_bot(person, "newest")
    page.evaluate(NOT_TOUCHED)
    with page.expect_navigation():
        page.evaluate(f"() => {{ ({ASK_NOW})(); }}")
    person.is_told("The dashboard was updated")
