"""
Reads a sticker command, for example:

    -sticker        -sticker s        -ستكرها ح "my name"        -ستكرها ش

The letters after the word mean: ص / s = with sound, ح / r = with my name on it, ش / p = without
the background. The Arabic letters can be changed on the dashboard. A text in quotes is the name.
"""

import re
from dataclasses import dataclass
from typing import Optional, Tuple

from app.bot_texts import get_command_words, is_command_enabled
from app.core.text import normalize_text, split_leading_dash
from app.database import get_setting

QUOTED_TEXT = re.compile(r'["“]([^"”]{1,120})["”]|«([^»]{1,120})»|[\'‘’]([^\'‘’]{1,120})[\'‘’]')
PUNCTUATION = "!؟?.,،\"'“”«»‘’"


@dataclass
class StickerCommand:
    trigger: str
    want_sound: bool = False
    want_rights: bool = False
    want_cutout: bool = False
    custom_rights: Optional[str] = None


def get_sticker_flag_tokens() -> Tuple[str, str, str]:
    """Returns the letters for sound, name and cut-out."""
    letters = (("sticker_sound_flag", "ص"), ("sticker_rights_flag", "ح"), ("sticker_cutout_flag", "ش"))
    return tuple((get_setting(name) or "").strip() or letter for name, letter in letters)


def parse_sticker_command(text: str, is_group: bool = False) -> Optional[StickerCommand]:
    """Returns the command, or None when the text is something else. Groups need the "-" in front."""
    has_dash, clean = split_leading_dash(text)
    if not clean or (is_group and not has_dash) or not is_command_enabled("sticker_maker"):
        return None

    words = clean.split()
    for trigger in sorted(get_command_words("sticker_maker"), key=len, reverse=True):
        length = len(trigger.split())
        if normalize_text(" ".join(words[:length])).strip("!؟?. ") == trigger:
            break
    else:
        return None
    command = StickerCommand(trigger)
    rest = " ".join(clean.split(None, length)[length:])

    names = list(QUOTED_TEXT.finditer(rest))
    if len(names) > 1:
        return None
    if names:
        command.custom_rights = next(n for n in names[0].groups() if n is not None).strip() or None
        rest = f"{rest[:names[0].start()]} {rest[names[0].end():]}"

    sound, rights, cutout = map(normalize_text, get_sticker_flag_tokens())
    words = (word for word in rest.split() if not word.startswith("@"))  # who is mentioned does not matter
    for word in filter(None, (w.strip(PUNCTUATION) for w in words)):
        letter = normalize_text(word)
        if letter in (sound, "s", "sound"):
            command.want_sound = True
        elif letter in (rights, "r", "rights"):
            command.want_rights = True
        elif letter in (cutout, "p", "png"):
            command.want_cutout = True
        else:
            return None  # a normal sentence that happens to start with our word
    if command.custom_rights and not command.want_rights:
        return None
    return command


def is_sticker_trigger(text: str, is_group: bool = False) -> bool:
    return parse_sticker_command(text, is_group) is not None
