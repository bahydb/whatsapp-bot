"""
Puts numbers into the text of a countdown, with the right Arabic word after each number.

"{days} يوم" becomes "يوم", "يومان", "5 أيام" or "13 يوم". It does not matter which of these words the text
has. In a row like "{days} يوم و{hours} ساعة", parts that are 0 are left out: nobody says "0 days and 3 hours".
"""

import re
from typing import Any, Dict

# How a word is said with 2, with 3 to 10, and with every other number. With 1 it is the last one, without the number.
UNITS = (
    ("يومان", "أيام", "يوم"),
    ("ساعتان", "ساعات", "ساعة"),
    ("دقيقتان", "دقائق", "دقيقة"),
    ("ثانيتان", "ثوانٍ", "ثانية"),
)
OTHER_SPELLINGS = {
    "ايام": 0, "يومين": 0, "يوماً": 0, "يومًا": 0, "ساعتين": 1, "دقيقتين": 2, "ثانيتين": 3,
    "دقايق": 2, "ثواني": 3, "ثوان": 3,
}
WORDS = {**OTHER_SPELLINGS, **{word: unit for unit, forms in enumerate(UNITS) for word in forms}}

PLACEHOLDER = re.compile(r"\{([a-z]+)\}")
NUMBER = r"\{(?:days?|hours|minutes|seconds|total)\}"
PART = NUMBER + r"[ \t]*(?:" + "|".join(sorted(WORDS, key=len, reverse=True)) + r")(?![\w\u064b-\u0652])"
ROW = re.compile(rf"{PART}(?:[ \t]*[,،]?[ \t]*(?:و[ \t]*)?{PART})*")
PART_IN_ROW = re.compile(rf"([ \t,،و]*)({PART})")


def time_parts(seconds: int) -> Dict[str, int]:
    left = max(0, seconds)
    return {"days": left // 86400, "hours": left // 3600 % 24, "minutes": left // 60 % 60, "seconds": left % 60}


def count(number: int, unit: int) -> str:
    """count(5, 0) -> "5 أيام" """
    two, few, many = UNITS[unit]
    if number in (1, 2):
        return two if number == 2 else many
    return f"{number} {few if 3 <= number % 100 <= 10 else many}"


def fill(template: str, values: Dict[str, Any]) -> str:
    """Replaces known {placeholders}. Unknown ones and stray { } stay as they are."""

    def fill_one(found: re.Match) -> str:
        return str(values.get(found[1], found[0]))

    def fill_row(row: re.Match) -> str:
        parts = []
        for between, part in PART_IN_ROW.findall(row[0]):
            name, word = PLACEHOLDER.match(part)[1], part.split("}")[1].strip()
            if name not in values:
                return PLACEHOLDER.sub(fill_one, row[0])
            parts.append((between, values[name], WORDS[word]))
        said = [part for part in parts if part[1]] or parts[-1:]
        return "".join((between if i else "") + count(number, unit) for i, (between, number, unit) in enumerate(said))

    # Everything in one go, so that a title with "{days}" in it stays a title.
    either = re.compile(f"{ROW.pattern}|{PLACEHOLDER.pattern}")
    return either.sub(lambda found: fill_one(found) if found[1] else fill_row(found), template)
