"""Browser tests for the Scheduled messages dashboard page (English flow + Arabic phone layout)."""

import pytest

from tests.dashboard.browser import Person

expect = pytest.importorskip("playwright.sync_api").expect

GROUPS = [
    {"id": "120363000500000001@g.us", "name": "Family Group"},
    {"id": "120363000500000002@g.us", "name": "Work Team"},
]
LEFT = {"id": "120363000500000003@g.us", "name": "Old Class", "left": True}


def test_groups_the_bot_has_left_are_not_offered(person):
    was_in = [*GROUPS, {**LEFT, "left": False}]
    person.page.route("**/api/scheduled-messages/chats", lambda route: route.fulfill(json=was_in))
    person.go_to("Scheduled messages")
    rows = person.window.locator(".check-list label")
    person.click("New message")
    expect(rows).to_have_count(3)
    person.window.locator("textarea").fill("Hello class")
    rows.filter(has_text="Old Class").click()
    rows.filter(has_text="Work Team").click()
    person.click("Save", person.window)
    person.is_told("Saved")

    # The bot is removed from the group: a new message does not offer it
    person.page.unroute("**/api/scheduled-messages/chats")
    person.page.route("**/api/scheduled-messages/chats", lambda route: route.fulfill(json=[*GROUPS, LEFT]))
    person.page.reload()
    card = person.page.locator("article.card").filter(has_text="Hello class")
    expect(card).to_contain_text("Old Class")
    person.click("New message")
    expect(rows).to_have_count(2)
    person.page.keyboard.press("Escape")

    # The saved message still shows it with a note, so that it can be unticked, and the row does not jump away
    person.click("Edit", card)
    old = rows.filter(has_text="Old Class")
    expect(old).to_contain_text("The bot is not in this group")
    expect(rows.filter(has_text="Work Team").locator("small")).to_be_hidden()
    old.click()
    expect(old).to_be_visible()
    person.click("Save", person.window)
    person.is_told("Saved")
    assert person.saved("scheduled-messages")[0]["chats"] == ["120363000500000002@g.us"]
    person.click("Delete", card)
    person.click("Delete", person.window)
    expect(card).to_have_count(0)


def test_scheduled_message_create_edit_switch_delete(person):
    person.page.route("**/api/scheduled-messages/chats", lambda route: route.fulfill(json=GROUPS))

    person.go_to("Scheduled messages")
    person.sees("No scheduled messages yet")

    # Open window and verify start values (weekly, Friday, 12:00)
    person.click("New message")
    expect(person.field("Day", person.window)).to_have_value("4")
    expect(person.field("Time", person.window)).to_have_value("12:00")

    # Client validation catches empty content and recipients
    person.click("Save", person.window)
    person.sees("Write a message or choose a file.")
    person.sees("Pick at least one group or phone number.")

    # Fill label, message text, pick group via search, and add a phone number
    person.field("Label (optional)", person.window).fill("Friday reminder")
    person.window.locator("textarea").fill("Remember the Friday meeting")
    person.window.get_by_placeholder("Search groups…").fill("Family")
    person.window.locator(".check-list label").filter(has_text="Family Group").click()
    person.window.locator("input[type=tel]").fill("15550100100")
    person.click("Add", person.window)
    expect(person.window.locator(".chat")).to_contain_text("Remember the Friday meeting")
    person.click("Save", person.window)
    person.is_told("Saved")

    # Card displays plain group name (never raw @g.us), schedule and phone
    card = person.page.locator("article.card").filter(has_text="Friday reminder")
    expect(card).to_contain_text("Every Friday, 12:00")
    expect(card).to_contain_text("Family Group")
    expect(card).not_to_contain_text("@g.us")
    expect(card).to_contain_text("+15550100100")

    saved = person.saved("scheduled-messages")
    assert len(saved) == 1 and saved[0]["chats"] == ["120363000500000001@g.us", "15550100100@c.us"]

    # Edit: switch repeat to daily at 09:00 and update text; "Send me a test" is shown for saved items
    person.click("Edit", card)
    expect(person.window.get_by_role("button", name="Send me a test")).to_be_visible()
    person.window.locator("label.choice").filter(has_text="Daily").click()
    person.field("Time", person.window).fill("09:00")
    person.window.locator("textarea").fill("Daily morning check")
    person.click("Send me a test", person.window)
    person.is_told("Save your changes first, then send a test.")
    person.click("Save", person.window)
    person.is_told("Saved")
    expect(card).to_contain_text("Every day, 09:00")
    expect(card).to_contain_text("Daily morning check")

    # Toggle off and back on
    toggle = card.get_by_role("switch")
    toggle.click()
    expect(toggle).to_have_attribute("aria-checked", "false")
    toggle.click()
    expect(toggle).to_have_attribute("aria-checked", "true")

    # Delete with confirmation
    person.click("Delete", card)
    person.sees('The scheduled message "Friday reminder" will be gone for good.')
    person.click("Delete", person.window)
    person.is_told("Deleted")
    expect(card).to_have_count(0)
    assert person.saved("scheduled-messages") == []


def test_schedule_page_arabic_on_phone_has_no_horizontal_scroll(site):
    page = site.new_page(language="ar", width=390, height=800)
    page.route("**/api/scheduled-messages/chats", lambda route: route.fulfill(json=GROUPS))
    person = Person(page)

    # Scheduled messages lives behind "More" on phones
    page.locator(".phone-menu").get_by_role("button", name="المزيد").click()
    person.window.get_by_role("button", name="رسائل مجدولة").click()
    expect(page.locator(".phone-header b")).to_have_text("رسائل مجدولة")
    expect(page.locator("dialog[open]")).to_have_count(0)
    assert page.evaluate("document.documentElement.dir") == "rtl"
    assert page.evaluate("document.documentElement.scrollWidth") <= 390

    # Open the modal window on a 390px phone in Arabic RTL and check no horizontal overflow
    person.click("رسالة جديدة")
    expect(person.window).to_be_visible()
    expect(person.window).to_contain_text("1. محتوى الرسالة")
    expect(person.window).to_contain_text("2. وقت الإرسال")
    expect(person.window).to_contain_text("3. المستلمون")
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    assert person.window.evaluate("el => el.scrollWidth <= el.clientWidth + 1")

    page.keyboard.press("Escape")
    expect(page.locator("dialog[open]")).to_have_count(0)
    page.context.close()
    assert site.problems == []


def test_a_long_group_name_keeps_the_buttons_on_a_phone(site):
    page = site.new_page(language="ar", width=390, height=800)
    group = {"id": "120363000500000001@g.us", "name": "A group with a really long name 2024 " * 2}
    saved = {"id": 1, "name": "Friday", "repeat": "daily", "time": "12:00", "chats": [group["id"]], "text": "hi", "is_active": 1}
    page.route("**/api/scheduled-messages/chats", lambda route: route.fulfill(json=[group]))
    page.route("**/api/scheduled-messages", lambda route: route.fulfill(json=[saved]))
    page.locator(".phone-menu").get_by_role("button", name="المزيد").click()
    Person(page).window.get_by_role("button", name="رسائل مجدولة").click()
    card = page.locator("article.card")
    expect(card).to_contain_text("A group with")
    assert card.get_by_role("button", name="حذف").bounding_box()["x"] >= card.bounding_box()["x"]
    page.context.close()
