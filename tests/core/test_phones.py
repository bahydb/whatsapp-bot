"""How the bot decides that two spellings are the same phone number."""

import pytest

from app.core.phones import phones_match


@pytest.mark.parametrize("first, second", [
    ("966500000001", "966500000001"),
    ("966500000001@c.us", "0500000001"),
    ("966500000001:12@c.us", "500000001"),
    ("+966 50 000 0001", "00966500000001"),
    ("+966 0500000001", "966500000001"),  # a usual mistake: the 0 after the country code
    ("15550001111", "5550001111"),
    ("120363000500000001@g.us", "120363000500000001"),  # a group on the blacklist
    ("900000000500000001@lid", "900000000500000001"),
])
def test_the_same_number_in_two_spellings(first, second):
    assert phones_match(first, second)
    assert phones_match(second, first)


@pytest.mark.parametrize("first, second", [
    ("966500000001", "966500000002"),
    ("120363000500000001@g.us", "966500000001"),  # a group whose id ends like a phone number
    ("900000500000001@lid", "966500000001"),  # a hidden id that ends like a phone number
    ("900000500000001", "0500000001"),
    ("50000001", "966500000001"),  # too short to be sure
    ("", "966500000001"),
    ("", ""),
    (None, None),
])
def test_different_numbers(first, second):
    assert not phones_match(first, second)
    assert not phones_match(second, first)
