"""Clicks through everything else: login, switches, settings, blacklist, the connection, and the page on a phone."""

import pytest

from tests.dashboard.browser import PASSWORD, Person

expect = pytest.importorskip("playwright.sync_api").expect


def test_login(site):
    page = site.new_page(login=False)
    person = Person(page)
    person.field("Username").fill("admin")
    person.field("Password").fill("wrong")
    person.click("Log in")
    person.sees("Wrong username or password.")
    person.field("Password").fill(PASSWORD)
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", level=1).locator("visible=true")).to_have_text("Overview")

    page.reload()
    person.sees("WhatsApp is linked and the bot is answering.")
    person.click("Log out")
    person.sees("Log in to manage your bot.")
    page.context.close()


def test_every_button_can_be_pressed(person):
    """A button may only be grey when something has to be typed or switched on first."""
    grey = "button:disabled, input:disabled, select:disabled"
    allowed = {"Add", "Change", "Log in", "Link your phoneScan the QR code with the number the bot should use."}
    for name in ("Overview", "My commands", "Built-in commands", "Features", "Scheduled messages", "Media library", "Blacklist", "Settings"):
        person.go_to(name)
        tabs = person.page.get_by_role("tab").locator("visible=true")
        for tab in tabs.all() or [None]:
            if tab:
                tab.click()
            person.page.wait_for_load_state("networkidle")
            found = person.page.locator(grey).locator("visible=true").all_inner_texts()
            assert {"".join(text.split("\n")).strip() for text in found} <= allowed, name


def test_bot_switch(person):
    switch = person.page.get_by_role("switch", name="Bot").locator("visible=true").first
    expect(switch).to_have_attribute("aria-checked", "true")
    switch.click()
    person.is_told("The bot is off")
    person.sees("WhatsApp is linked, but the bot does not answer anybody.")
    assert person.saved("settings")["bot_enabled"] is False
    person.click("Switch on")
    person.is_told("The bot is on")
    assert person.saved("settings")["bot_enabled"] is True


def test_changed_settings_wait_for_save(person):
    bar = person.page.locator(".save-bar")
    person.go_to("Features")
    person.page.get_by_role("tab", name="Summaries").click()
    person.switch("Only for admins").click()
    expect(bar).to_be_visible()
    person.go_to("Settings")
    person.field("Your WhatsApp number").fill("15550009999")
    person.click("Undo", bar)
    expect(bar).to_be_hidden()
    expect(person.field("Your WhatsApp number")).to_have_value("")
    assert person.saved("settings")["summary_admin_only"] is False

    person.field("Your WhatsApp number").fill("15550009999")
    person.go_to("Features")
    person.switch("Only for admins").click()
    person.field("Longest voice or video, in minutes").fill("5")
    person.click("Save", bar)
    person.is_told("Saved")
    expect(bar).to_be_hidden()
    saved = person.saved("settings")
    assert (saved["admin_phone_number"], saved["summary_admin_only"], saved["summary_max_media_seconds"]) == ("15550009999", True, 300)

    person.field("Longest voice or video, in minutes").fill("500")  # too much: shown to the person, not sent
    person.go_to("Overview")
    person.click("Save", bar)
    expect(person.field("Longest voice or video, in minutes")).to_be_focused()
    assert person.saved("settings")["summary_max_media_seconds"] == 300


def test_blacklist(person):
    person.go_to("Blacklist")
    person.sees("Nobody is blocked")
    person.field("Phone number").fill("+1 555 000 3333")
    person.field("Reason").fill("Spam")
    person.click("Block")
    line = person.page.locator("li").filter(has_text="+15550003333")
    expect(line).to_contain_text("Spam")
    person.click("Unblock", line)
    person.click("Unblock", person.window)
    person.sees("Nobody is blocked")
    assert person.saved("blacklist") == []


def test_link_the_phone(site):
    site.waha.status = "SCAN_QR_CODE"
    page = site.new_page()
    person = Person(page)
    person.sees("Waiting for your phone")
    person.click("Show QR code")
    expect(person.window.get_by_role("img", name="Link your phone")).to_be_visible()
    site.waha.status = "WORKING"
    person.is_told("Your phone is linked. The bot is ready.")
    expect(page.locator("dialog[open]")).to_have_count(0)

    site.waha.asked.clear()
    person.click("Stop")
    person.click("Cancel", person.window)
    assert site.waha.asked == []
    person.click("Stop")
    person.click("Stop", person.window)
    person.is_told("WhatsApp was stopped")
    assert site.waha.asked == ["POST /api/sessions/default/stop"]
    person.click("Reconnect")
    person.is_told("WAHA knows the address of the bot")
    assert [hook["url"] for hook in site.waha.webhooks] == [f"{site.address}/webhook"]
    page.context.close()


def test_change_the_login(person):
    person.go_to("Settings")
    person.field("New username").fill("owner")
    person.field("Your password now").fill("wrong")
    person.click("Change")
    expect(person.page.locator(".toast .icon use[href='#i-alert']")).to_have_count(1)
    for name in ("owner", "admin"):
        person.field("New username").fill(name)
        person.field("Your password now").fill(PASSWORD)
        person.click("Change")
        expect(person.page.locator(".sidebar footer")).to_contain_text(name)


def test_settings_password_fields_toggle_independently(person):
    person.go_to("Settings")
    new_pw = person.field("New password")
    old_pw = person.field("Your password now")
    new_eye = new_pw.locator("xpath=..").get_by_role("button", name="Show what I type")
    old_eye = old_pw.locator("xpath=..").get_by_role("button", name="Show what I type")

    expect(new_pw).to_have_attribute("type", "password")
    expect(old_pw).to_have_attribute("type", "password")
    new_eye.click()
    expect(new_pw).to_have_attribute("type", "text")
    expect(old_pw).to_have_attribute("type", "password")
    old_eye.click()
    expect(new_pw).to_have_attribute("type", "text")
    expect(old_pw).to_have_attribute("type", "text")
    new_eye.click()
    expect(new_pw).to_have_attribute("type", "password")
    expect(old_pw).to_have_attribute("type", "text")


def test_summaries_notice_opens_voice_tab_when_gemini_key_is_missing(person):
    person.go_to("Features")
    person.page.get_by_role("tab", name="Summaries").click()
    notice = person.page.locator("[data-feature='summaries'] .notice")
    expect(notice).to_be_visible()
    expect(notice).to_contain_text("Summaries need a Gemini key before they can work.")
    assert notice.evaluate("el => getComputedStyle(el).marginBottom") == "0px"
    person.click("Add Gemini key", notice)
    expect(person.page.get_by_role("tab", name="Voice to text")).to_have_attribute("aria-selected", "true")
    expect(person.page.get_by_role("link", name="Get a free key from Google")).to_be_visible()


def test_a_wrong_number_in_a_closed_fold_is_shown(person):
    page = person.page
    person.go_to("Features")
    page.get_by_role("tab", name="Voice to text").click()
    fold = page.locator("details").filter(has_text="Requests per minute")
    fold.locator("summary").first.click()
    number = person.field("Requests per minute")
    number.fill("99")
    fold.locator("summary").first.click()
    expect(number).to_be_hidden()
    person.go_to("My commands")
    person.click("Save")
    expect(number).to_be_focused()
    expect(number).to_be_in_viewport(ratio=1)


def test_language_and_colours_are_remembered(person):
    page = person.page
    person.click("Dark colours")
    page.get_by_title("العربية").click()
    page.reload()
    expect(page.get_by_role("heading", level=1).locator("visible=true")).to_have_text("الرئيسية")
    assert page.evaluate("[document.documentElement.dir, document.documentElement.classList.contains('dark')]") == ["rtl", True]


def test_back_button_and_reload_stay_on_the_page(person):
    person.go_to("My commands")
    person.go_to("Blacklist")
    person.page.reload()
    expect(person.page.get_by_role("heading", level=1).locator("visible=true")).to_have_text("Blacklist")
    person.page.go_back()
    expect(person.page.get_by_role("heading", level=1)).to_have_text("My commands")


def test_a_key_in_the_env_file_can_only_be_removed_there(person):
    def with_key(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "has_gemini_api_key": True, "gemini_api_key": "••••••••1234"})

    person.page.route("**/api/settings", with_key)
    person.page.reload()
    person.go_to("Features")
    person.page.get_by_role("tab", name="Voice to text").click()
    person.click("Remove the key")
    person.click("Remove the key", person.window)
    person.is_told("There is also a key in the file .env.")
    person.page.unroute("**/api/settings")


def test_youtube_login_unauthenticated_shows_error(person):
    page = person.page
    refresh_reply = {
        "success": True,
        "status": "guest_only",
        "authenticated": False,
        "message": "Guest YouTube cookies refreshed (not signed into an account).",
    }
    page.route(
        "**/api/settings/youtube-browser/start",
        lambda route: route.fulfill(json={"success": True, "active": True, "novnc_url": ""}),
    )
    page.route(
        "**/api/settings/youtube-browser/finish",
        lambda route: route.fulfill(json={
            "success": True,
            "status": "guest_only",
            "authenticated": False,
            "message": "Exported 5 cookies (not signed into an account yet).",
        }),
    )
    page.route(
        "**/api/settings/refresh-youtube-cookies",
        lambda route: route.fulfill(json=refresh_reply),
    )

    person.go_to("Features")
    page.get_by_role("tab", name="Video downloads").click()

    person.click("Log in to YouTube")
    person.click("I am logged in, save it")
    finish_toast = page.locator(".toast").filter(has_text="not signed into an account yet")
    expect(finish_toast).to_be_visible()
    expect(finish_toast.locator("use[href='#i-alert']")).to_have_count(1)
    expect(page.locator(".toast").filter(has_text="The YouTube login is saved")).to_have_count(0)

    person.click("Check now")
    refresh_toast = page.locator(".toast").filter(has_text="Guest YouTube cookies refreshed")
    expect(refresh_toast).to_be_visible()
    expect(refresh_toast.locator("use[href='#i-alert']")).to_have_count(1)
    expect(page.locator(".toast").filter(has_text="The YouTube login works")).to_have_count(0)

    refresh_reply.update(
        status="authenticated",
        authenticated=True,
        message="Authenticated YouTube session verified and refreshed!",
    )
    person.click("Check now")
    ok_toast = page.locator(".toast").filter(has_text="The YouTube login works")
    expect(ok_toast).to_be_visible()
    expect(ok_toast.locator("use[href='#i-check']")).to_have_count(1)


def test_on_a_phone(site):
    page = site.new_page(width=390, height=800)
    person = Person(page)
    menu = page.locator(".phone-menu")
    menu.get_by_role("button", name="Features").click()
    page.get_by_role("tab", name="Voice to text").click()
    page.get_by_role("tab", name="Group tools").click()
    expect(page.get_by_role("tab", name="Group tools")).to_be_in_viewport(ratio=0.9)
    menu.get_by_role("button", name="More").click()
    person.window.get_by_role("button", name="Settings").click()
    expect(page.locator(".phone-header b")).to_have_text("Settings")
    expect(page.locator("dialog[open]")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.context.close()
    assert site.problems == []


def test_phone_save_bar_does_not_cover_the_last_card(site):
    page = site.new_page(width=390, height=800)
    person = Person(page)
    page.locator(".phone-menu").get_by_role("button", name="Features").click()
    person.switch("Fill the empty edges").click()
    bar = page.locator(".save-bar")
    expect(bar).to_be_visible()
    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    last_card = page.locator("[data-feature='stickers'] section.card").last.bounding_box()
    bar_box = bar.bounding_box()
    assert last_card["y"] + last_card["height"] <= bar_box["y"], (last_card, bar_box)
    page.context.close()
    assert site.problems == []
