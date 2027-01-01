"""Phone numbers: one spelling for all the ways people and WhatsApp write them."""

import re
from typing import List

SHORTEST_PHONE, LONGEST_PHONE = 7, 13  # digits, with the country code


def digits_of(jid) -> str:
    """Returns the number inside a WhatsApp id: "966500000000:12@c.us" -> "966500000000". Also reads "٩٦٦"."""
    return "".join(str(int(sign)) for sign in str(jid or "").split("@")[0].split(":")[0] if sign.isdecimal())


def normalize_phone(phone) -> str:
    """Returns the international number without "+" or "00". Saudi local numbers (05..., 5...) get 966."""
    digits = digits_of(phone)
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("05") and len(digits) == 10:
        return "966" + digits[1:]
    if digits.startswith("5") and len(digits) == 9:
        return "966" + digits
    return digits


def phones_match(first, second) -> bool:
    """
    Do both belong to the same person? The last 9 digits decide when the country code is missing.

    The ids of groups and hidden ids are longer than any phone number. They have to be exactly the same,
    because a long id can end like somebody's phone number.
    """
    a, b = normalize_phone(first), normalize_phone(second)
    if a == b:
        return bool(a)
    return min(len(a), len(b)) >= 9 and max(len(a), len(b)) <= LONGEST_PHONE and a[-9:] == b[-9:]


def canonicalize_member_jid(member) -> str:
    """Returns the id to save for a person: "<number>@lid" for hidden ids, else "<phone>@c.us"."""
    digits = digits_of(member)
    if not digits:
        return ""
    if "@lid" in str(member).lower():
        return f"{digits}@lid"
    return f"{normalize_phone(digits) or digits}@c.us"


def get_command_allowed_numbers_list(allowed_numbers: str) -> List[str]:
    """Splits "0500000001, +966500000002" into clean numbers. Commas, semicolons, "،" and new lines all work."""
    numbers: List[str] = []
    for part in re.split(r"[\r\n,;،]+", str(allowed_numbers or "")):
        words = part.split()
        several = len(words) > 1 and all(len(re.sub(r"\D", "", w)) >= SHORTEST_PHONE for w in words)
        for item in words if several else [part]:
            number = normalize_phone(item)
            if number and number not in numbers:
                numbers.append(number)
    return numbers


def is_sender_in_allowed_numbers(allowed_numbers: str, *senders: str) -> bool:
    """Is one of these ids or numbers in the list?"""
    allowed = get_command_allowed_numbers_list(allowed_numbers)
    return any(phones_match(str(sender).strip(), number) for sender in senders if sender for number in allowed)
