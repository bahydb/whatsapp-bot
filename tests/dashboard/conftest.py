"""
The tests called test_click_… use the dashboard like a person: they click and type in a real browser, and then
ask the bot what was saved. Without Playwright or a browser they are skipped. To run them: pip install playwright
"""

import pytest

from tests.dashboard.browser import Person, open_site, sync_playwright


@pytest.fixture(scope="module")
def site():
    if not sync_playwright:
        pytest.skip("Playwright is not installed")
    with open_site() as site:
        if not site:
            pytest.skip("there is no browser on this computer")
        yield site


@pytest.fixture
def person(site):
    """Somebody who has logged in on a computer, in English."""
    site.waha.status = "WORKING"
    page = site.new_page()
    yield Person(page)
    page.context.close()
    assert site.problems == []
