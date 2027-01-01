"""Clicks through the menu for the longest voice message on Features > Voice to text."""

import pytest

from tests.dashboard.browser import Person

expect = pytest.importorskip("playwright.sync_api").expect
NAME = "transcribe_max_audio_seconds"


def _open(person, page="Features", tab="Voice to text"):
    person.go_to(page)
    person.page.get_by_role("tab", name=tab).click()


def test_choosing_the_longest_voice_message(person):
    _open(person)
    menu = person.field("Longest voice message")
    expect(menu).to_have_value("600")
    expect(menu.locator("option")).to_have_text(["5 minutes", "10 minutes", "20 minutes", "30 minutes", "40 minutes", "60 minutes"])

    menu.select_option(label="60 minutes")
    person.click("Save")
    person.is_told("Saved")
    assert person.saved("settings")[NAME] == 3600
    person.page.reload()
    _open(person)
    expect(menu).to_have_value("3600")

    # Another number, saved with an older version, stays a choice until something else is chosen
    address = person.page.url.split("#")[0] + "api/settings"
    assert person.page.request.post(address, data={NAME: 90}).ok
    assert person.page.request.post(address, data={NAME: 3601}).status == 400
    person.page.reload()
    _open(person)
    expect(menu).to_have_value("90")
    expect(menu.locator("option").first).to_have_text("1.5 minutes")
    menu.select_option(label="10 minutes")
    person.click("Save")
    person.is_told("Saved")
    expect(menu.locator("option")).to_have_count(6)
    assert person.saved("settings")[NAME] == 600


def test_the_arabic_words_follow_the_number(site):
    page = site.new_page(language="ar", width=390, height=800)
    person = Person(page)
    page.locator(".phone-menu").get_by_role("button", name="الميزات").click()
    page.get_by_role("tab", name="الصوت إلى نص").click()
    options = person.field("أطول رسالة صوتية").locator("option")
    expect(options).to_have_text(["5 دقائق", "10 دقائق", "20 دقيقة", "30 دقيقة", "40 دقيقة", "60 دقيقة"])
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.context.close()
