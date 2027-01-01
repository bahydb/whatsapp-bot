"""Browser tests for a countdown to one time and to day zones in English and Arabic (phone width)."""

import json
import re

import pytest

from app.features.custom_commands.countdown import format_countdown
from tests.dashboard.browser import Person

expect = pytest.importorskip("playwright.sync_api").expect


def test_countdown_create_card_edit_add_remove_and_save_english(person):
    person.go_to("My commands")
    person.click("New command")
    person.field("Words", person.window).fill("holiday")
    person.window.locator("label.choice").filter(has_text=re.compile(r"^\s*Countdown\s*$")).click()

    person.field("Kind", person.window).select_option(label="Day zones")

    # Starts with one empty period and Arabic defaults; saving empty dates shows an error next to that period
    periods = person.window.locator(".countdown-date")
    expect(periods).to_have_count(1)
    expect(person.field("Before it starts", person.window)).to_be_hidden()
    person.window.locator("summary:visible").click()
    expect(person.field("Before it starts", person.window)).to_have_value(re.compile(r"باقي \{days\} يوم"))
    person.click("Save", person.window)
    expect(periods.first.locator(".error")).to_have_text("Choose a first day and a last day.")

    # Fill first period: setting first day auto-fills last day to the same date; preview bubble updates
    person.field("Name", periods.first).fill("Spring Break")
    person.field("First day", periods.first).fill("2027-03-09")
    expect(person.field("Last day", periods.first)).to_have_value("2027-03-09")
    person.field("Last day", periods.first).fill("2027-03-13")
    person.field("Starts at", periods.first).fill("18:30")
    # Moving first day past last day pulls last day forward too
    person.field("First day", periods.first).fill("2027-03-15")
    expect(person.field("Last day", periods.first)).to_have_value("2027-03-15")
    person.field("First day", periods.first).fill("2027-03-09")
    person.field("Last day", periods.first).fill("2027-03-13")
    expect(person.window.locator(".chat")).to_contain_text("Spring Break")
    expect(person.window.locator(".chat")).to_contain_text("باقي 12 يوم و5 ساعات و30 دقيقة و10 ثوانٍ")
    expect(person.window.locator(".chat")).to_contain_text("مدتها : 5 أيام")

    # End before start shows an error next to the right period
    person.click("Add a date", person.window)
    person.field("First day", periods.nth(1)).fill("2027-05-05")
    person.field("Last day", periods.nth(1)).fill("2027-05-01")
    person.click("Save", person.window)
    expect(periods.nth(1).locator(".error")).to_have_text("The last day cannot be before the first day.")
    expect(periods.first.locator(".error")).to_be_hidden()

    # Fill the 2nd period properly and add 2 more (4 total) so the card shows 3 plus "+1 more"
    person.field("Name", periods.nth(1)).fill("Midterm")
    person.field("First day", periods.nth(1)).fill("2027-05-01")
    person.field("Last day", periods.nth(1)).fill("2027-05-03")
    for name, start, end in (
        ("Summer", "2027-07-01", "2027-07-10"),
        ("National Day", "2027-09-23", "2027-09-23"),
    ):
        person.click("Add a date", person.window)
        last = periods.last
        person.field("Name", last).fill(name)
        person.field("First day", last).fill(start)
        person.field("Last day", last).fill(end)
    expect(periods).to_have_count(4)
    periods.last.get_by_role("switch").click()  # repeats every year

    person.click("Save", person.window)
    person.is_told("Saved")
    expect(person.page.locator("dialog[open]")).to_have_count(0)

    # Card shows 3 holidays with dates and "+1 more"
    card = person.page.locator("article.card").filter(has_text="holiday")
    expect(card).to_contain_text("Countdown")
    expect(card).to_contain_text("Spring Break")
    expect(card).to_contain_text("9 Mar 2027, 18:30 – 13 Mar 2027")
    expect(card).to_contain_text("Midterm")
    expect(card).to_contain_text("Summer")
    expect(card).to_contain_text("+1 more")

    # Edit: add one period, remove one period, check unsaved-changes prompt on cancel, then save
    person.click("Edit", card)
    expect(periods).to_have_count(4)
    expect(periods.nth(3).get_by_role("switch")).to_be_checked()

    person.click("Add a date", person.window)
    expect(periods).to_have_count(5)
    person.field("Name", periods.nth(4)).fill("Winter")
    person.field("First day", periods.nth(4)).fill("2027-12-30")
    person.field("Last day", periods.nth(4)).fill("2028-01-02")

    # Remove the 2nd period ("Midterm") and check animations clean up
    periods.nth(1).get_by_role("button", name="Remove this date").click()
    expect(periods).to_have_count(4)
    person.page.wait_for_function("document.getAnimations().every((a) => a.playState !== 'running')")
    expect(person.page.locator(".leaving")).to_have_count(0)

    # Unsaved-changes guard asks before closing; choosing Cancel keeps our edits
    person.page.keyboard.press("Escape")
    person.sees("You have unsaved changes")
    person.click("Cancel", person.window)
    expect(periods).to_have_count(4)

    person.click("Save", person.window)
    person.is_told("Saved")
    expect(person.page.locator("dialog[open]")).to_have_count(0)

    saved = next(c for c in person.saved("commands") if c["triggers"] == "holiday")
    data = json.loads(saved["response_text"])
    assert data["version"] == 2 and not {"before", "during", "after"} & set(data)  # the bot knows the usual texts
    assert [p["title"] for p in data["periods"]] == ["Spring Break", "Summer", "National Day", "Winter"]
    assert data["periods"][2]["yearly"] is True
    assert (data["mode"], [p["time"] for p in data["periods"]]) == ("dates", ["18:30", "00:00", "00:00", "00:00"])

    # Duplicate copies all periods with empty triggers
    person.click("Make a copy", card)
    expect(person.field("Words", person.window)).to_have_value("")
    expect(periods).to_have_count(4)
    person.click("Cancel", person.window)
    expect(person.page.locator("dialog[open]")).to_have_count(0)

    # Clean up
    person.click("Delete", card)
    person.click("Delete", person.window)
    expect(card).to_have_count(0)


def test_a_countdown_to_one_time(person):
    person.go_to("My commands")
    person.click("New command")
    person.field("Words", person.window).fill("game")
    person.window.locator("label.choice").filter(has_text=re.compile(r"^\s*Countdown\s*$")).click()

    # One time is the first kind: no list of days, only a name, a day and a time
    expect(person.field("Kind", person.window)).to_have_value("specific")
    expect(person.window.locator(".countdown-date").first).to_be_hidden()
    expect(person.field("Day of the month", person.window)).to_be_hidden()
    person.click("Save", person.window)
    expect(person.window.locator(".error").filter(has_text="Choose a day.")).to_be_visible()

    person.field("Counting down to", person.window).fill("GTA 6")
    day = person.window.locator("input[type=date]:visible")
    day.fill("2099-11-18")
    person.window.locator("input[type=time]:visible").fill("14:00")
    chat = person.window.locator(".chat")
    expect(chat).to_contain_text("12 يوم و5 ساعات و30 دقيقة و10 ثوانٍ")
    person.click("Save", person.window)
    person.is_told("Saved")

    def saved():
        return json.loads(next(c for c in person.saved("commands") if c["triggers"] == "game")["response_text"])

    # The usual texts are not saved
    assert saved() == {"mode": "specific", "target_datetime": "2099-11-18T14:00", "title": "GTA 6"}
    card = person.page.locator("article.card").filter(has_text="GTA 6")
    expect(card).to_contain_text("18 Nov 2099")

    # Own texts
    person.click("Edit", card)
    expect(person.field("Kind", person.window)).to_have_value("specific")
    expect(day).to_have_value("2099-11-18")
    person.window.locator("summary:visible").click()
    person.field("Before it comes", person.window).fill("{title}: {days} يوم")
    person.field("When the time has come", person.window).fill("{title} is out!")
    expect(chat).to_contain_text("GTA 6: 12 يوم")
    person.click("Save", person.window)
    person.is_told("Saved")
    assert (saved()["before"], saved()["after"]) == ("{title}: {days} يوم", "{title} is out!")

    # Every year: nothing comes after it
    person.click("Edit", card)
    person.switch("Repeats every year", person.window).click()
    person.window.locator("summary:visible").click()
    expect(person.field("Before it comes", person.window)).to_be_visible()
    expect(person.window.get_by_text("When the time has come").locator("visible=true")).to_have_count(0)
    person.click("Save", person.window)
    person.is_told("Saved")
    assert saved()["yearly"] is True
    expect(card).to_contain_text("18 Nov 2099, 14:00, every year")
    person.click("Edit", card)
    expect(person.switch("Repeats every year", person.window)).to_be_checked()
    person.field("Kind", person.window).select_option("weekly")
    expect(chat).to_contain_text("4 أيام و5 ساعات")
    person.field("Kind", person.window).select_option("daily")
    expect(chat).to_contain_text("5 ساعات و30 دقيقة")
    expect(chat).not_to_contain_text("يوم")
    expect(day).to_have_count(0)
    person.click("Save", person.window)
    person.is_told("Saved")
    assert (saved()["mode"], saved()["time"], saved()["title"]) == ("daily", "14:00", "GTA 6")
    expect(card).to_contain_text("every day, 14:00")

    # Changing the kind keeps the name, and shows only what this kind needs
    person.click("Edit", card)
    person.field("Kind", person.window).select_option("dates")
    expect(day).to_have_count(2)
    expect(person.field("Counting down to", person.window)).to_be_hidden()
    person.field("Kind", person.window).select_option("weekly")
    expect(person.field("Counting down to", person.window)).to_have_value("GTA 6")
    expect(day).to_have_count(0)
    person.page.keyboard.press("Escape")
    person.click("Do not save", person.window)
    person.click("Delete", card)
    person.click("Delete", person.window)
    expect(card).to_have_count(0)


def test_an_older_countdown_opens_as_one_time_and_keeps_its_texts(person):
    """Saving it without a change must not change a single letter of its answer."""
    title = "GTA 6 IN :"
    olders = {
        "older one": json.dumps({"mode": "specific", "target_datetime": "2099-11-18T14:00", "time": "00:00", "title": title}),
        "over now": json.dumps({"mode": "specific", "target_datetime": "2020-11-18T14:00", "title": title}),
        "no title": json.dumps({"mode": "specific", "target_datetime": "2020-11-18T14:00", "title": ""}),
        "own text": json.dumps({"target_datetime": "2099-11-18T14:00", "title": title, "template": "{title} {days} يوم"}),
        "very old": f"2099-11-18 14:00 | {title}",
    }
    for word, before in olders.items():
        new = {"triggers": word, "match_type": "exact", "response_type": "countdown", "response_text": before}
        assert person.page.request.post(person.page.url.split("#")[0] + "api/commands", data=new).ok
        person.page.reload()
        person.go_to("My commands")
        card = person.page.locator("article.card").filter(has_text=word)
        person.click("Edit", card)
        expect(person.field("Kind", person.window)).to_have_value("specific")
        expect(person.field("Counting down to", person.window)).to_have_value("" if word == "no title" else title)
        expect(person.window.locator("input[type=date]:visible")).to_have_value(re.compile("-11-18$"))
        expect(person.window.locator("input[type=time]:visible")).to_have_value("14:00")
        person.click("Save", person.window)
        person.is_told("Saved")
        after = next(c for c in person.saved("commands") if c["triggers"] == word)["response_text"]
        assert json.loads(after)["mode"] == "specific"
        days = [format_countdown(text).split(" و")[0] for text in (before, after)]
        assert days[0] == days[1]


def test_countdown_in_arabic_on_phone_width_without_horizontal_scroll(site):
    page = site.new_page(language="ar", width=390, height=800)
    person = Person(page)
    page.locator(".phone-menu").get_by_role("button", name="أوامري").click()
    person.click("أمر جديد")
    person.window.locator("label.choice").filter(has_text=re.compile(r"^\s*عد تنازلي\s*$")).click()
    assert person.window.locator(".content").evaluate("el => el.scrollWidth <= el.clientWidth")
    person.field("النوع", person.window).select_option("dates")

    periods = person.window.locator(".countdown-date")
    expect(periods).to_have_count(1)
    assert page.evaluate("document.documentElement.dir") == "rtl"
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    content = person.window.locator(".content")
    assert content.evaluate("el => el.scrollWidth <= el.clientWidth")

    person.field("الكلمات", person.window).fill("اجازة")
    person.field("الاسم", periods.first).fill("إجازة العيد")
    person.field("أول يوم", periods.first).fill("2027-03-09")
    expect(person.field("آخر يوم", periods.first)).to_have_value("2027-03-09")
    assert person.field("أول يوم", periods.first).get_attribute("dir") == "ltr"
    assert content.evaluate("el => el.scrollWidth <= el.clientWidth")

    person.click("حفظ", person.window)
    person.is_told("تم الحفظ")
    expect(page.locator("dialog[open]")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") <= 390

    card = page.locator("article.card").filter(has_text="إجازة العيد")
    expect(card).to_be_visible()
    person.click("حذف", card)
    person.click("حذف", person.window)
    expect(card).to_have_count(0)

    page.context.close()
    assert site.problems == []
