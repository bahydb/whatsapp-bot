"""Clicks through the commands, the texts and the media library."""

import re

import pytest

from tests.dashboard.browser import picture

expect = pytest.importorskip("playwright.sync_api").expect


def test_a_command_from_its_beginning_to_its_end(person):
    person.go_to("My commands")
    person.click("New command")
    person.click("Save")
    person.sees("Enter at least one word.")
    person.sees("Write what the bot should answer.")
    person.field("Words", person.window).fill("price, prices")
    person.field("Answer when the message", person.window).select_option(label="contains it")
    person.window.locator("textarea").locator("visible=true").first.fill("It costs 5")
    expect(person.window.locator(".chat")).to_contain_text("… price …")
    expect(person.window.locator(".chat")).to_contain_text("It costs 5")
    person.click("Save", person.window)
    person.is_told("Saved")

    card = person.page.locator("article.card").filter(has_text="prices")
    expect(card).to_contain_text("contains it")
    saved = next(c for c in person.saved("commands") if c["triggers"] == "price, prices")
    assert (saved["match_type"], saved["response_type"], saved["response_text"]) == ("contains", "text", "It costs 5")

    person.click("Edit", card)
    person.window.locator("textarea").locator("visible=true").first.fill("It costs 6")
    person.switch("Only for admins", person.window).click()
    person.click("Save", person.window)
    expect(card).to_contain_text("It costs 6")
    expect(card).to_contain_text("Only for admins")

    card.get_by_role("switch").click()
    expect(card.get_by_role("switch")).to_have_attribute("aria-checked", "false")
    person.click("Make a copy", card)
    expect(person.field("Words", person.window)).to_have_value("")
    person.click("Cancel", person.window)

    person.click("Delete", card)
    person.sees('The command "price, prices" will be gone for good.')
    person.click("Cancel", person.window)
    person.click("Delete", card)
    person.click("Delete", person.window)
    expect(card).to_have_count(0)
    assert all(c["triggers"] != "price, prices" for c in person.saved("commands"))


def test_the_window_says_when_another_command_has_the_same_word(person):
    person.go_to("My commands")
    person.click("New command")
    words = person.field("Words", person.window)
    note = person.window.get_by_text("Note:")
    words.fill("Closing time, HELP")
    expect(note).to_have_count(1)
    expect(note).to_contain_text('Note: "HELP" also belongs to: ')
    words.fill("Closing time, أهلاً")
    expect(note).to_have_count(0)
    person.window.locator("textarea").locator("visible=true").first.fill("At 6 pm")
    person.click("Save", person.window)
    person.is_told("Saved")

    person.click("New command")
    words.fill("-closing time")
    expect(note).to_have_text('Note: "-closing time" also belongs to: At 6 pm')
    words.fill("اهلا")  # the same word, written without the small signs
    expect(note).to_have_text('Note: "اهلا" also belongs to: At 6 pm')
    person.click("Cancel", person.window)
    person.click("Do not save", person.window)

    # The command itself does not count.
    card = person.page.locator("article.card").filter(has_text="Closing time")
    person.click("Edit", card)
    expect(words).to_have_value("Closing time, أهلاً")
    expect(note).to_have_count(0)
    person.click("Cancel", person.window)
    person.page.get_by_role("searchbox").fill("اهلا")
    expect(card).to_be_visible()
    person.page.get_by_role("searchbox").fill("something else")
    expect(card).to_have_count(0)
    person.page.get_by_role("searchbox").fill("")
    person.click("Delete", card)
    person.click("Delete", person.window)
    expect(card).to_have_count(0)


def test_the_question_and_the_answer_are_on_their_own_sides(person):
    """Also when the word is in another language than the page."""
    person.go_to("My commands")
    person.click("New command")
    bubbles = person.window.locator(".chat .bubble")
    for direction in ("ltr", "rtl"):
        person.page.evaluate("direction => { document.documentElement.dir = direction }", direction)
        for word in ("price", "السعر"):
            person.field("Words", person.window).fill(word)
            expect(bubbles.first).to_have_text(word)
            question, answer = bubbles.nth(0).bounding_box(), bubbles.nth(1).bounding_box()
            assert (question["x"] > answer["x"]) == (direction == "ltr"), (direction, word)


@pytest.mark.parametrize("kind, name, day", [("specific", "Counting down to", "Day"), ("dates", "Name", "First day")])
def test_an_english_date_under_an_arabic_title_stays_in_order(person, kind, name, day):
    """An Arabic first line in a bubble must not reverse an English date on the second line."""
    person.go_to("My commands")
    person.click("New command")
    person.field("Words", person.window).fill("holiday")
    person.window.locator("label.choice").filter(has_text=re.compile(r"^\s*Countdown\s*$")).click()
    person.field("Kind", person.window).select_option(kind)
    person.field(name, person.window).fill("الإجازة")
    person.field(day, person.window).fill("2027-03-10")
    person.click("Save", person.window)
    expect(person.page.locator("dialog[open]")).to_have_count(0)

    card = person.page.locator("article.card").filter(has_text="الإجازة")
    bubble_span = card.locator(".bubble span")
    expect(bubble_span).to_contain_text("10 Mar 2027")
    x_10, x_mar = bubble_span.evaluate("""(el) => {
        const node = el.firstChild;
        const text = node.textContent;
        const rectOf = (part) => {
            const start = text.indexOf(part);
            const range = document.createRange();
            range.setStart(node, start);
            range.setEnd(node, start + part.length);
            return range.getClientRects()[0].left;
        };
        return [rectOf('10'), rectOf('Mar')];
    }""")
    assert x_10 < x_mar, (x_10, x_mar)

    person.click("Delete", card)
    person.click("Delete", person.window)
    expect(card).to_have_count(0)


def test_every_kind_of_answer(person):
    def new_command(words, kind, save=True):
        person.click("New command")
        person.field("Words", person.window).fill(words)
        person.window.locator("label.choice").filter(has_text=re.compile(f"^\\s*{kind}\\s*$")).click()

    def save():
        person.click("Save", person.window)
        expect(person.page.locator("dialog[open]")).to_have_count(0)
        return max(person.saved("commands"), key=lambda command: command["id"])

    person.go_to("My commands")
    new_command("logo", "Picture or video")
    person.click("Save", person.window)
    person.sees("Choose a file or upload one.")
    person.window.locator("input[type=file]").set_input_files({"name": "logo.png", "mimeType": "image/png", "buffer": picture()})
    person.is_told("File uploaded")
    expect(person.window.locator(".chat img")).to_be_visible()
    saved = save()
    assert (saved["response_type"], saved["media_name"]) == ("image", "logo.png")

    new_command("logo sticker", "Text")
    person.window.locator("textarea").locator("visible=true").first.fill("left over")
    person.window.locator("label.choice").filter(has_text="Sticker").click()
    person.window.get_by_title("logo.png").click()
    expect(person.window.locator("textarea").locator("visible=true")).to_have_count(0)  # WhatsApp shows no text below a sticker
    expect(person.window.locator(".chat")).not_to_contain_text("left over")
    saved = save()
    assert (saved["media_name"], saved["response_text"]) == ("logo.png", "")

    new_command("rent", "Countdown")
    person.field("Kind", person.window).select_option(label="Monthly")
    person.field("Counting down to", person.window).fill("Rent day")
    person.field("Day of the month", person.window).fill("27")
    assert '"day_of_month": 27' in save()["response_text"].replace('":27', '": 27')
    expect(person.page.locator("article.card").filter(has_text="Rent day")).to_contain_text("every month, day 27, 00:00")

    new_command("say", "Repeat")
    person.field("Text before", person.window).fill("You said")
    person.field("Signs around it", person.window).select_option(label="[ ]")
    expect(person.window.locator(".chat")).to_contain_text("You said [say]")
    assert '"prefix":"You said"' in save()["response_text"].replace('": "', '":"')

    person.click("New command")
    person.field("Words", person.window).fill("left over")
    person.field("Answer when the message", person.window).select_option(label="Every message")
    person.window.locator("textarea").locator("visible=true").first.fill("Hi")
    person.click("Save", person.window)
    person.sees("Add at least one phone number.")
    person.window.locator("input[type=tel]").fill("0500")
    person.click("Save", person.window)
    person.sees("This number is too short.")
    person.window.locator("input[type=tel]").fill("+1 555 000 2222")
    saved = save()  # the number was typed but "Add" was not pressed
    assert (saved["match_type"], saved["allowed_numbers"].lstrip("+")) == ("every_message", "15550002222")
    assert saved["triggers"] == ""


def test_a_command_that_no_longer_needs_the_mention(person):
    person.go_to("My commands")
    person.click("New command")
    person.field("Words", person.window).fill("opening hours")
    person.field("Answer when the message", person.window).select_option(label="mentions the bot (@bot)")
    mention_switch = person.switch("Only with @bot", person.window)
    expect(mention_switch).to_have_attribute("aria-checked", "true")
    expect(mention_switch).to_be_disabled()
    person.window.locator("textarea").locator("visible=true").first.fill("From 9 to 5")
    person.click("Save", person.window)
    card = person.page.locator("article.card").filter(has_text="opening hours")
    expect(card).to_be_visible()
    assert next(c for c in person.saved("commands") if c["triggers"] == "opening hours")["require_bot_mention"] == 1

    person.click("Edit", card)
    expect(mention_switch).to_have_attribute("aria-checked", "true")
    expect(mention_switch).to_be_disabled()
    person.field("Answer when the message", person.window).select_option(label="contains it")
    expect(mention_switch).to_be_enabled()
    expect(mention_switch).to_have_attribute("aria-checked", "false")
    person.click("Save", person.window)
    expect(card).to_contain_text("contains it")
    assert next(c for c in person.saved("commands") if c["triggers"] == "opening hours")["require_bot_mention"] == 0


def test_the_countdown_shows_the_time_zone_of_the_bot(person):
    person.go_to("My commands")
    person.click("New command")
    person.window.locator("label.choice").filter(has_text="Countdown").click()
    person.sees("Times are in the time zone of the bot: " + person.saved("settings")["timezone"])
    person.page.keyboard.press("Escape")


def test_dates_of_the_server_are_shown_in_the_time_of_the_visitor(person):
    show = "(date) => DashboardParts.helpers.niceDate.call({ lang: 'en' }, date, true)"
    from_database, from_program = (person.page.evaluate(show, date) for date in ("2026-12-24 14:22:25", "2026-12-24T14:22:25Z"))
    assert "Dec 2026" in from_database and from_program == from_database
    assert person.page.evaluate(show, "") == ""


def test_hidden_countdown_day_does_not_block_saving(person):
    person.go_to("My commands")
    person.click("New command")
    person.window.locator("label.choice").filter(has_text=re.compile(r"^\s*Countdown\s*$")).click()
    person.field("Kind", person.window).select_option(label="Monthly")
    person.field("Day of the month", person.window).fill("35")
    person.window.locator("label.choice").filter(has_text=re.compile(r"^\s*Text\s*$")).click()
    person.field("Words", person.window).fill("hidden day check")
    person.window.locator("textarea").locator("visible=true").first.fill("works")
    person.click("Save", person.window)
    expect(person.page.locator("dialog[open]")).to_have_count(0)
    saved = next(c for c in person.saved("commands") if c["triggers"] == "hidden day check")
    assert saved["response_text"] == "works"

    # Out-of-range day on a monthly countdown is clamped to 1..31 instead of saved raw.
    person.click("New command")
    person.field("Words", person.window).fill("clamped day")
    person.window.locator("label.choice").filter(has_text=re.compile(r"^\s*Countdown\s*$")).click()
    person.field("Kind", person.window).select_option(label="Monthly")
    person.field("Day of the month", person.window).fill("35")
    person.click("Save", person.window)
    expect(person.page.locator("dialog[open]")).to_have_count(0)
    monthly = next(c for c in person.saved("commands") if c["triggers"] == "clamped day")
    assert '"day_of_month": 31' in monthly["response_text"].replace('":31', '": 31')


def test_leaving_a_changed_command_asks_first(person):
    person.go_to("My commands")
    person.click("New command")
    person.field("Words", person.window).fill("half")
    for _ in range(8):  # quickly: the end of the last question must not close the next one
        person.page.keyboard.press("Escape")
        person.click("Cancel", person.window)
    expect(person.field("Words", person.window)).to_have_value("half")
    person.page.keyboard.press("Escape")
    person.click("Do not save", person.window)
    expect(person.page.locator("dialog[open]")).to_have_count(0)


def test_built_in_commands(person):
    person.go_to("Built-in commands")
    card = person.page.locator("article.card").filter(has_text="Ping Check")
    card.get_by_placeholder("New word").fill("-kick")
    person.click("Add", card)
    person.is_told("-kick already belongs to: Kick Member")
    card.get_by_placeholder("New word").fill("alive")
    person.click("Add", card)
    expect(card.locator(".word").filter(has_text="-alive")).to_be_visible()
    card.get_by_role("switch").click()
    person.is_told("Off: Ping Check")
    saved = next(c for c in person.saved("bot-messages")["commands"] if c["key"] == "ping")
    assert (saved["enabled"], saved["triggers"]) == (False, ["-ping", "-alive"])

    card.locator(".word").filter(has_text="-alive").get_by_role("button").click()
    expect(card.locator(".word")).to_have_count(1)
    person.click("Back to the original", card)
    person.click("Back to the original", person.window)
    expect(card.get_by_role("switch")).to_have_attribute("aria-checked", "true")


def test_bot_texts(person):
    person.go_to("Built-in commands")
    person.page.get_by_role("tab", name="Other texts").click()
    person.page.get_by_role("searchbox").fill("unban confirmation")
    card = person.page.locator("article.card").filter(has_text="Unban Confirmation").locator("visible=true")
    expect(person.page.locator("article.card").locator("visible=true")).to_have_count(1)
    original = card.locator("textarea").input_value()
    card.locator("textarea").fill("Free again:")
    person.click("{phone}", card)
    expect(card.locator("textarea")).to_have_value("Free again: {phone}")
    person.click("Undo", card)
    expect(card.locator("textarea")).to_have_value(original)
    card.locator("textarea").fill("Free again")
    person.click("Save", card)
    expect(card).to_contain_text("Your own text")
    assert "Free again" in [text["text"] for text in person.saved("bot-messages")["system"]]
    person.click("Back to the original", card)
    person.click("Back to the original", person.window)
    expect(card.locator("textarea")).to_have_value(original)

    person.switch("Mute all these texts").click()
    person.is_told("These texts are muted now")
    expect(card.get_by_role("switch")).to_be_disabled()
    person.switch("Mute all these texts").click()
    expect(card.get_by_role("switch")).to_be_enabled()


def test_unsaved_bot_text_shows_outline_chip_and_warns_before_leaving(person):
    person.go_to("Built-in commands")
    person.page.get_by_role("tab", name="Error texts").click()
    card = person.page.locator("article.card").locator("visible=true").first
    chip = card.locator("footer .chip")
    expect(chip).to_have_text("Original")

    original = card.locator("textarea").input_value()
    card.locator("textarea").fill(original + " (edited)")
    expect(chip).to_have_text("Not saved yet")
    expect(chip).to_have_class(re.compile(r"\boutline\b"))
    expect(chip).not_to_have_class(re.compile(r"\bwarn\b"))
    ask_before_leave = "() => { const e = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; }"
    assert person.page.evaluate(ask_before_leave) is True

    person.click("Undo", card)
    expect(chip).to_have_text("Original")
    assert person.page.evaluate(ask_before_leave) is False


def test_media_library(person):
    person.go_to("Media library")
    person.page.locator("input[type=file]").first.set_input_files({"name": "holiday.jpg", "mimeType": "image/jpeg", "buffer": picture("teal", "JPEG")})
    card = person.page.locator("article.file").filter(has_text="holiday.jpg")
    expect(card.locator("img")).to_be_visible()
    assert card.locator("img").evaluate("async (picture) => { await picture.decode(); return picture.naturalWidth; }") == 320  # the small copy
    person.click("Copy the link", card)
    person.is_told("Copied")
    assert person.page.evaluate("navigator.clipboard.readText()").endswith(".jpg")

    # The server refuses it as the protection sticker: then the same picture can be chosen again.
    person.page.route("**/owner-protect-sticker-from-media", lambda route: route.fulfill(status=400, json={"detail": "Not possible"}))
    person.go_to("Settings")
    choice = person.field("Or from the media library")
    choice.select_option(index=1)
    person.is_told("Not possible")
    expect(choice).to_have_value("")
    person.go_to("Media library")

    person.click("Delete", card)
    person.click("Delete", person.window)
    expect(card).to_have_count(0)
    assert all(file["original_name"] != "holiday.jpg" for file in person.saved("media"))


def test_deleting_a_used_file_shows_error_toast_without_confirm(person):
    person.go_to("My commands")
    person.click("New command")
    person.field("Words", person.window).fill("banner")
    person.window.locator("label.choice").filter(has_text="Picture or video").click()
    person.window.locator("input[type=file]").set_input_files({"name": "banner.png", "mimeType": "image/png", "buffer": picture("blue")})
    person.is_told("File uploaded")
    person.click("Save", person.window)
    expect(person.page.locator("dialog[open]")).to_have_count(0)

    person.go_to("Media library")
    file_card = person.page.locator("article.file").filter(has_text="banner.png")
    person.click("Delete", file_card)
    expect(person.page.locator("dialog[open]")).to_have_count(0)
    toast = person.page.locator(".toast").filter(has_text="banner").filter(has_text="Change or delete that first.")
    expect(toast).to_be_visible()
    expect(toast.locator("use[href='#i-alert']")).to_have_count(1)

    # Also works when commands are not loaded or do not include this command.
    person.page.route("**/api/commands", lambda route: route.fulfill(json=[]))
    person.page.reload()
    expect(file_card).to_be_visible()
    person.click("Delete", file_card)
    expect(person.page.locator("dialog[open]")).to_have_count(0)
    fallback = person.page.locator(".toast").filter(has_text="A command or a scheduled message still uses this file.")
    expect(fallback).to_be_visible()
    expect(fallback.locator("use[href='#i-alert']")).to_have_count(1)
    person.page.unroute("**/api/commands")

    person.go_to("My commands")
    cmd_card = person.page.locator("article.card:not(.file)").filter(has_text="banner")
    person.click("Delete", cmd_card)
    person.click("Delete", person.window)
    expect(cmd_card).to_have_count(0)
    person.go_to("Media library")
    person.click("Delete", file_card)
    person.click("Delete", person.window)
    expect(file_card).to_have_count(0)
