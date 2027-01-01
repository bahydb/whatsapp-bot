"""Clicks through the Instagram login card on Features > Video downloads."""

import json

import pytest

expect = pytest.importorskip("playwright.sync_api").expect


def _open_instagram_card(person):
    person.go_to("Features")
    person.page.get_by_role("tab", name="Video downloads").click()
    return person.page.locator("[data-feature='downloads'] section.card").filter(has_text="Instagram login")


def test_instagram_login_card(person):
    page = person.page
    card = _open_instagram_card(person)
    chip = card.locator("header .chip")
    field = person.field("Value of sessionid", card)
    eye = field.locator("xpath=..").get_by_role("button", name="Show what I type")
    login_btn = card.get_by_role("button", name="Log in", exact=True)

    # Initial guest state: plain chip with no icon, disabled login button, no facts.
    expect(chip).to_have_text("Not logged in")
    expect(chip).not_to_have_class("chip solid")
    expect(chip).not_to_have_class("chip warn")
    expect(chip.locator("svg")).to_be_hidden()
    expect(card.locator("dl.facts")).to_be_hidden()
    expect(login_btn).to_be_disabled()

    # The eye button shows and hides the typed text.
    expect(field).to_have_attribute("type", "password")
    expect(eye).to_have_attribute("aria-pressed", "false")
    eye.click()
    expect(field).to_have_attribute("type", "text")
    expect(eye).to_have_attribute("aria-pressed", "true")
    eye.click()
    expect(field).to_have_attribute("type", "password")
    expect(eye).to_have_attribute("aria-pressed", "false")

    # (a) Text without a sessionid, asked for real at the server: error toast, typed text stays.
    bad_text = "not a login at all"
    field.fill(bad_text)
    expect(login_btn).to_be_enabled()
    login_btn.click()
    no_login_toast = page.locator(".toast").filter(has_text="There is no sessionid in this text.")
    expect(no_login_toast).to_be_visible()
    expect(no_login_toast.locator("use[href='#i-alert']")).to_have_count(1)
    expect(field).to_have_value(bad_text)
    assert bad_text not in json.dumps(person.saved("settings"))

    # (b) Full flow with mocked server responses for log-in, check (ended), and log-out.
    secret_login = "99887766%3Asupersecretvalue%3A1"
    ig_state = {"instagram_status": "guest", "instagram_account": "", "instagram_checked_at": ""}
    seen_logins = []

    def settings_route(route):
        if route.request.method != "GET":
            route.continue_()
            return
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), **ig_state})

    def login_route(route):
        payload = route.request.post_data_json or {}
        seen_logins.append(payload.get("login"))
        ig_state.update(
            instagram_status="logged_in",
            instagram_account="Spare Account",
            instagram_checked_at="2026-12-24 18:00:00",
        )
        route.fulfill(json={"status": "logged_in"})

    def check_route(route):
        ig_state.update(
            instagram_status="ended",
            instagram_account="",
            instagram_checked_at="2026-12-24 18:05:00",
        )
        route.fulfill(json={"status": "ended"})

    def logout_route(route):
        ig_state.update(
            instagram_status="guest",
            instagram_account="",
            instagram_checked_at="",
        )
        route.fulfill(json={"status": "guest"})

    page.route("**/api/settings", settings_route)
    page.route("**/api/settings/instagram/log-in", login_route)
    page.route("**/api/settings/instagram/check", check_route)
    page.route("**/api/settings/instagram/log-out", logout_route)

    try:
        # Log in -> chip "Logged in", account name shown, field gone, secret never in GET /api/settings.
        field.fill(secret_login)
        eye.click()
        expect(field).to_have_attribute("type", "text")
        login_btn.click()

        ok_toast = page.locator(".toast").filter(has_text="The Instagram login works").last
        expect(ok_toast).to_be_visible()
        expect(ok_toast.locator("use[href='#i-check']")).to_have_count(1)
        expect(chip).to_have_text("Logged in")
        expect(chip).to_have_class("chip solid")
        expect(chip.locator("use[href='#i-check']")).to_have_count(1)
        expect(card.locator("dl.facts")).to_be_visible()
        expect(card.locator("dl.facts")).to_contain_text("Spare Account")
        expect(card.locator("dl.facts")).to_contain_text("Last check")
        expect(field).to_be_hidden()
        assert seen_logins == [secret_login]
        assert secret_login not in json.dumps(person.saved("settings"))

        # Check that says ended -> error toast, chip "The login has ended", field is back (empty and hidden again).
        person.click("Check now", card)
        ended_toast = page.locator(".toast").filter(has_text="Instagram has ended this login. Log in again.")
        expect(ended_toast).to_be_visible()
        expect(ended_toast.locator("use[href='#i-alert']")).to_have_count(1)
        expect(chip).to_have_text("The login has ended")
        expect(chip).to_have_class("chip warn")
        expect(chip.locator("use[href='#i-alert']")).to_have_count(1)
        expect(field).to_be_visible()
        expect(field).to_have_value("")
        expect(field).to_have_attribute("type", "password")

        # Log in again so we can test removing the login.
        field.fill(secret_login)
        login_btn.click()
        expect(chip).to_have_text("Logged in")

        # Remove -> asks first; cancelling keeps it, confirming switches back to "Not logged in".
        person.click("Remove the login", card)
        expect(person.window).to_contain_text("The bot forgets this login and downloads as a guest.")
        person.click("Cancel", person.window)
        expect(chip).to_have_text("Logged in")

        person.click("Remove the login", card)
        person.click("Remove the login", person.window)
        deleted_toast = page.locator(".toast").filter(has_text="Deleted")
        expect(deleted_toast).to_be_visible()
        expect(chip).to_have_text("Not logged in")
        expect(chip.locator("svg")).to_be_hidden()
        expect(card.locator("dl.facts")).to_be_hidden()
        expect(field).to_be_visible()
        assert secret_login not in json.dumps(person.saved("settings"))
    finally:
        page.unroute("**/api/settings")
        page.unroute("**/api/settings/instagram/log-in")
        page.unroute("**/api/settings/instagram/check")
        page.unroute("**/api/settings/instagram/log-out")
