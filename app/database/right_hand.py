"""The "right hands": assistants of the owner who may use the admin commands. Saved as one setting."""

import re
from typing import List

from app.core.phones import digits_of, normalize_phone, phones_match
from app.database.core import remember
from app.database.hidden_ids import phone_behind, with_phones
from app.database.settings import get_setting, set_setting

SETTING = "right_hand_numbers"


def _numbers() -> List[str]:
    return [number for number in re.split(r"[,;\s]+", get_setting(SETTING, "")) if number]


@remember
def _numbers_and_phones() -> List[str]:
    return with_phones(_numbers())


def is_phone_right_hand(phone: str) -> bool:
    return bool(phone) and any(phones_match(phone, number) for number in _numbers_and_phones())


def get_right_hand_numbers_list() -> List[str]:
    """Returns the numbers in one common spelling, each one once."""
    return list(dict.fromkeys(filter(None, map(phone_behind, _numbers()))))


def add_right_hand_number(phone: str) -> bool:
    """Returns False when it is not a number, or already in the list."""
    number = normalize_phone(phone) or digits_of(phone or "")
    if not number or is_phone_right_hand(phone):
        return False
    set_setting(SETTING, ", ".join([*_numbers(), number]))
    return True


def remove_right_hand_number(phone: str) -> bool:
    """Returns False when it was not in the list."""
    numbers, person = _numbers(), phone_behind(phone)
    left = [number for number in numbers if not phones_match(phone_behind(number), person)]
    if len(left) < len(numbers):
        set_setting(SETTING, ", ".join(left))
    return len(left) < len(numbers)
