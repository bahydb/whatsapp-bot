"""Things slide and fade when somebody presses something. Nothing may jump, and quick presses must not confuse the page."""

import pytest

from tests.dashboard.browser import Person

expect = pytest.importorskip("playwright.sync_api").expect

# Writes down where the heading and the cards are, each time the page is drawn, and what is just fading out.
WATCH = """() => {
  window.drawn = [];
  const look = () => {
    const things = [...document.querySelectorAll('main h1, main article.card')].filter((el) => el.offsetWidth && !el.closest('.leaving'));
    const places = things.map((el) => [el.textContent.trim().split(/\\s+/)[0], el.getBoundingClientRect().top]);
    drawn.push({ time: document.timeline.currentTime, places: Object.fromEntries(places), leaving: document.querySelector('.leaving')?.textContent || '' });
    requestAnimationFrame(() => new ResizeObserver((_, observer) => { observer.disconnect(); look(); }).observe(document.body));
  };
  look();
}"""


def jumps(drawn):
    """What went a part of its way too fast. The whole way takes 0.28 seconds, and its first steps are the biggest.
    A quarter of the way more is allowed, because the clock of a busy computer is not exact."""
    found = []
    for name in {name for moment in drawn for name in moment["places"]}:
        seen = [(moment["time"], moment["places"][name]) for moment in drawn if name in moment["places"]]
        way = max(top for _, top in seen) - min(top for _, top in seen)
        for (before, old), (now, new) in zip(seen, seen[1:]):
            if abs(new - old) > 8 + way * (0.25 + (now - before) / 75):
                found.append(f"{name}: {new - old:.0f} of {way:.0f} pixels in {now - before:.0f} ms")
    return found


@pytest.fixture
def commands(person):
    """The page "My commands" with nine commands, scrolled to its end."""
    address = f"{person.page.url.split('#')[0]}api/commands"
    ask = person.page.context.request
    for number in range(1, 10):
        new = {"triggers": f"word{number}", "match_type": "exact", "response_type": "text", "response_text": "Hello"}
        ask.post(address, data=new, max_retries=3)
    person.page.reload()
    person.go_to("My commands")
    person.page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    yield person
    for command in person.saved("commands"):
        ask.delete(f"{address}/{command['id']}", max_retries=3)


def cards(person):
    return person.page.locator("main article.card").locator("visible=true")


def nothing_moves(person):
    """Waits for the end of every movement. Then nothing may be left of what has faded out."""
    person.page.wait_for_function("document.getAnimations().every((a) => a.playState !== 'running')")
    expect(person.page.locator(".leaving")).to_have_count(0)


def test_a_deleted_command_fades_out_and_the_rest_slides(commands):
    page = commands.page
    for word in ("word1", "word6"):  # the last one and one in the middle
        page.evaluate(WATCH)
        commands.click("Delete", cards(commands).filter(has_text=word))
        commands.click("Delete", commands.window)
        expect(cards(commands).filter(has_text=word)).to_have_count(0)
        nothing_moves(commands)
        drawn = page.evaluate("drawn")
        assert jumps(drawn) == []
        assert any(word in moment["leaving"] for moment in drawn), "it was gone at once"


def test_the_cards_come_back_after_a_search(commands):
    page = commands.page
    page.evaluate("window.scrollTo(0, 0)")
    page.evaluate(WATCH)
    page.get_by_placeholder("Search…").fill("word5")
    expect(cards(commands)).to_have_count(1)
    page.get_by_placeholder("Search…").fill("")
    expect(cards(commands)).to_have_count(9)
    nothing_moves(commands)
    assert jumps(page.evaluate("drawn")) == []


def test_quick_presses_end_in_the_last_state(commands):
    page = commands.page
    was = page.evaluate("document.documentElement.className")
    page.get_by_role("button", name="Dark colours").dblclick()
    page.get_by_role("button", name="Blacklist").click()
    page.get_by_role("button", name="My commands").click()
    page.get_by_role("button", name="Sticker", exact=True).click()
    page.get_by_role("button", name="Text", exact=True).click()
    commands.click("New command")
    page.keyboard.press("Escape")
    commands.click("New command")
    nothing_moves(commands)
    expect(commands.window.get_by_role("heading", name="New command")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("dialog.window").locator("visible=true")).to_have_count(0)
    expect(page.locator(".tab-page").locator("visible=true")).to_have_count(1)
    expect(cards(commands)).to_have_count(9)
    assert page.evaluate("document.documentElement.className") == was


def test_a_window_fades_out_before_it_is_gone(commands):
    commands.click("New command")
    nothing_moves(commands)
    seen = commands.page.evaluate("""async () => {
      const dialog = document.querySelector('dialog[open]');
      dialog.querySelector('header button').click();
      for (const _ of [1, 2]) await new Promise(requestAnimationFrame);
      return [dialog.open, getComputedStyle(dialog).display, getComputedStyle(dialog).pointerEvents];
    }""")
    assert seen == [False, "flex", "none"]  # closed, but still seen, and what is behind it can be pressed again
    expect(commands.page.locator("dialog.window").locator("visible=true")).to_have_count(0)


def test_nothing_moves_when_the_visitor_does_not_want_it(commands):
    page = commands.page
    page.emulate_media(reduced_motion="reduce")
    page.evaluate(WATCH)
    commands.click("Delete", cards(commands).first)
    commands.click("Delete", commands.window)
    expect(cards(commands)).to_have_count(8)
    commands.go_to("Blacklist")
    assert page.evaluate("document.getAnimations().filter((a) => a.effect.getComputedTiming().duration > 1).length") == 0
    assert all(moment["leaving"] == "" for moment in page.evaluate("drawn"))


def test_a_phone_window_and_the_messages_leave_nothing_behind(site):
    page = site.new_page(width=390, height=800)
    menu = page.locator(".phone-menu")
    menu.get_by_role("button", name="More").click()
    page.keyboard.press("Escape")
    menu.get_by_role("button", name="More").click()
    page.wait_for_function("getComputedStyle(document.body, '::after').opacity === '1'")  # the page behind it is dark
    Person(page).window.get_by_role("button", name="Settings").click()
    expect(page.locator(".phone-header b")).to_have_text("Settings")
    expect(page.locator("dialog.window").locator("visible=true")).to_have_count(0)
    page.wait_for_function("getComputedStyle(document.body, '::after').opacity === '0'")
    for number in (1, 2, 3):
        page.evaluate("(text) => Alpine.$data(document.body).addToast(text)", f"Message {number}")
    messages = page.locator(".toasts:not(.leaving) .toast")
    for left in (2, 1, 0):
        messages.first.get_by_role("button").click()
        expect(messages).to_have_count(left)
    nothing_moves(Person(page))
    page.context.close()
    assert site.problems == []
