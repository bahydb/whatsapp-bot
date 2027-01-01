"""
The words that start a custom command, as typed in the dashboard: "hello, hi, (bot mention) why".

"(bot mention)" next to a word means: it only counts when the bot is mentioned.
"""

import re
from functools import lru_cache
from typing import NamedTuple, Tuple

from app.core.text import normalize_text, split_leading_dash

BOT_MENTION = re.compile(
    "|".join(map(re.escape, (
        "(bot mention)", "[bot mention]", "{bot mention}", "(منشن البوت)", "[منشن البوت]", "منشن البوت",
        "(منشن)", "[منشن]", "@bot", "@البوت",
    ))),
    re.IGNORECASE,
)


class Trigger(NamedTuple):
    needs_mention: bool
    word: str  # in simple spelling, see normalize_text


def _simple(word: str) -> str:
    """"- رمضان" and "–رمضان" become "-رمضان": the space and the kind of dash do not matter."""
    has_dash, rest = split_leading_dash(word)
    rest = normalize_text(rest) if has_dash else ""
    return f"-{rest}" if rest else normalize_text(word)


@lru_cache(maxsize=2048)
def parse_triggers(text: str) -> Tuple[Trigger, ...]:
    """Splits the text at its commas. For a word like "..." one dot more or less is fine too,
    because phones and computers do not type dots in the same way."""
    triggers = []
    for part in filter(str.strip, re.split("[,،]", text or "")):
        needs_mention = bool(BOT_MENTION.search(part))
        word = _simple(BOT_MENTION.sub("", part))
        triggers.append(Trigger(needs_mention, word))
        if re.fullmatch(r"\.{2,}", word):
            triggers += [Trigger(needs_mention, "." * n) for n in (len(word) - 1, len(word) + 1) if n >= 2]
    return tuple(dict.fromkeys(triggers))
