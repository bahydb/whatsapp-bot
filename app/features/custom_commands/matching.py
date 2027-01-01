"""
Which custom command belongs to a message?

They are tried in this order: with a mention of the bot, exact, starts with, contains, only a
mention of the bot, every message. Inside each group, commands for chosen numbers come first,
then commands for admins, then those for everybody.
"""

import re
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from app.core.phones import is_sender_in_allowed_numbers
from app.core.text import normalize_text, split_leading_dash
from app.features.custom_commands.triggers import parse_triggers

Command = Dict[str, Any]


def _is_exact(text: str, word: str) -> bool:
    return text == word


def _starts_with(text: str, word: str) -> bool:
    """A number may not go on: "67" does not start "6789"."""
    return text.startswith(word) and not (word.isdigit() and text[len(word):len(word) + 1].isdigit())


def _whole_word(word: str) -> str:
    """Builds the search for a word that is not a part of a longer word."""
    before = r"(?<![^\W_])" if re.match(r"[^\W_]", word) else r"(?<!\S)"
    after = r"(?![^\W_])" if re.search(r"[^\W_]$", word) else r"(?!\S)"
    return before + re.escape(word) + after


def _contains(text: str, word: str) -> bool:
    return word in text and bool(re.search(_whole_word(word), text))


MATCH_TYPES = (_is_exact, _starts_with, _contains)


def _match_type(command: Command) -> str:
    return re.sub(r"[ _]", "", (command.get("match_type") or "").lower())


def _test_of(command: Command):
    kind = _match_type(command)
    return _is_exact if "exact" in kind else _starts_with if "start" in kind else _contains


def _words_of(command: Command, with_mention: bool) -> List[str]:
    """Returns the words of a command that count only together with a mention of the bot, or those that always count."""
    always = command.get("require_bot_mention") == 1 or "mention" in _match_type(command)
    return [word for needs, word in parse_triggers(command.get("triggers")) if (always or needs) == with_mention]


def _allowed_numbers(command: Command) -> str:
    return (command.get("allowed_numbers") or "").strip()


def is_command_accessible(command: Command, sender_ids: Sequence[str] = (), is_admin: bool = False) -> bool:
    """May this person use it? A list of allowed numbers counts for everybody, also for admins."""
    if _allowed_numbers(command):
        return is_sender_in_allowed_numbers(_allowed_numbers(command), *sender_ids)
    return is_admin or command.get("admin_only", 0) != 1


def _find_all(text: str, commands: List[Command], is_bot_addressed: bool) -> Iterator[Tuple[Command, str]]:
    """Yields every command that fits, the best first, and the word that was found ("" = it needs no word)."""
    has_dash, rest = split_leading_dash(text)
    rest = normalize_text(rest).lstrip("- ")
    # "-ping" and "- ping" work like "ping", also after a mention: "@bot -ping"
    # The last one is for exact words: "word!" and "word؟" also mean "word", unless a command has just that spelling.
    spellings = (f"-{rest}" if has_dash and rest else "", normalize_text(text), rest)
    texts = dict.fromkeys((*spellings, *(spelling.rstrip("!؟?.،, ") for spelling in spellings)))

    with_words = [c for c in commands if _match_type(c) != "everymessage"]
    groups = [(False, [c for c in with_words if _test_of(c) is test]) for test in MATCH_TYPES]
    if is_bot_addressed:
        groups.insert(0, (True, with_words))

    for with_mention, group in groups:
        for spelling in filter(None, texts):
            for command in group:
                for word in _words_of(command, with_mention):
                    if word and _test_of(command)(spelling, word):
                        yield command, word

    for command in with_words if is_bot_addressed else []:
        if "" in _words_of(command, with_mention=True):
            yield command, ""
    for command in commands:
        if _match_type(command) == "everymessage" and _allowed_numbers(command) and text.strip():
            yield command, ""


def find_matching_command(
    text: str, commands: List[Command], is_bot_addressed: bool = False, sender_ids: Sequence[str] = (), is_admin: bool = False
) -> Optional[Command]:
    """Returns the command to answer with, plus "matched_trigger": the word that was found."""
    active = [c for c in commands if c.get("is_active", 1)]
    active.sort(key=lambda c: (not _allowed_numbers(c), c.get("admin_only", 0) != 1))
    for command, word in _find_all(text or "", active, is_bot_addressed):
        if is_command_accessible(command, sender_ids, is_admin):
            return {**command, "matched_trigger": word}
    return None


def as_typed(text: str, trigger: str) -> str:
    """Returns the trigger word the way the sender wrote it: "Hello", "أهلاً". Without a word: the whole text."""
    text = (text or "").strip()
    if not trigger:
        return text
    for pattern in (_whole_word(trigger), re.escape(trigger)):
        found = re.search(pattern, text, re.IGNORECASE)
        if found:
            return found.group(0).strip()
    words, length = text.split(), len(trigger.split())
    typed = (" ".join(words[start:start + length]) for start in range(len(words)))
    return next((part for part in typed if normalize_text(part) == trigger), trigger)
