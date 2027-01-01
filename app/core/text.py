"""Cleans message text, so that small spelling differences do not matter when we compare it."""

import json
import re
import unicodedata
from typing import Any, Dict, Tuple

ARABIC_DIACRITICS = re.compile(r"[\u064B-\u0652\u0670\u0640]")  # harakat and tatweel
INVISIBLE_CHARS = re.compile(r"[\u200B-\u200F\uFEFF\u202A-\u202E\u2066-\u2069\u061C]")  # direction marks and such
WHATSAPP_MENTION = re.compile(r"@\d{7,20}(?:@c\.us|@lid|@s\.whatsapp\.net)?\b")
BOT_MENTION = re.compile(r"@bot\b|@البوت\b", re.IGNORECASE)
DASHES = "-‐‑‒–—―−⁃ـ﹘﹣－"  # everything a phone keyboard may type instead of "-"
LEADING_MENTIONS = re.compile(r"^(?:@\S+\s+)+(?=[" + re.escape(DASHES) + "])")

# Phones replace some characters with "smart" ones: change them back.
SMART_CHARACTERS = str.maketrans({
    "\u06d4": ".", "\u00b7": ".",
    "\u201c": '"', "\u201d": '"', "\u00ab": '"', "\u00bb": '"',
    "\u2018": "'", "\u2019": "'", "`": "'",
    **dict.fromkeys(DASHES.replace("ـ", ""), "-"),
})
# Arabic letters that people mix up, those of Persian and Urdu keyboards that look the same, and Arabic digits.
SAME_LETTERS = str.maketrans({
    **dict.fromkeys("أإآٱٲٳ", "ا"), **dict.fromkeys("ةەہۃھ", "ه"), **dict.fromkeys("ىیې", "ي"), "ک": "ك",
    **{digit: str(number % 10) for number, digit in enumerate("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹")},
})


def split_leading_dash(text: str) -> Tuple[bool, str]:
    """
    Commands start with "-". Returns (has a dash?, the text without it). A space after the "-" does not
    matter, and somebody may be mentioned before it: "@bot - word".
    """
    clean = LEADING_MENTIONS.sub("", INVISIBLE_CHARS.sub("", text or "").strip())
    if clean.startswith(tuple(DASHES)):
        return True, clean.lstrip(DASHES).strip()
    return False, clean


def strip_mentions(text: str) -> str:
    """Removes @mentions, so a phone number inside one never triggers a command."""
    return BOT_MENTION.sub(" ", WHATSAPP_MENTION.sub(" ", text or ""))


def normalize_text(text: str) -> str:
    """Returns the text in one simple spelling: lower case, no mentions, no harakat, one form of each letter."""
    clean = INVISIBLE_CHARS.sub("", strip_mentions(text))
    clean = unicodedata.normalize("NFKC", clean)  # one sign for the same letter, however the keyboard built it
    clean = clean.translate(SMART_CHARACTERS).lower()
    clean = ARABIC_DIACRITICS.sub("", clean).translate(SAME_LETTERS)
    return re.sub(r"\s+", " ", clean).strip()


def read_json_object(text: str) -> Dict[str, Any]:
    """Reads {"name": value, ...}. Anything else gives {}."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
