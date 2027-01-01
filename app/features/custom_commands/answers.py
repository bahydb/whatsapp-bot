"""Turns the saved answer of a custom command into the text to send."""

import random
import re

from app.core.text import read_json_object

# A line of "---" separates several possible answers. "- - -", "——" and "• - -" work too.
SEPARATOR = re.compile(r"(?:^|\r?\n)\s*(?:[•*]\s*)?(?:[-–—_]\s*){2,}(?:\r?\n|$)")

WRAPPERS = {
    "parentheses": "()", "round": "()", "()": "()",
    "brackets": "[]", "square": "[]", "[]": "[]",
    "curly": "{}", "braces": "{}", "{}": "{}",
    "quotes": '""', "quote": '""', '""': '""',
}


def pick_random_response(text: str) -> str:
    """Returns one of the answers that are separated by "---"."""
    options = [part.strip() for part in SEPARATOR.split((text or "").strip()) if part.strip()]
    return random.choice(options) if options else text or ""


def format_copy_command(saved: str, typed: str) -> str:
    """
    The answer type "copy the command" puts what the sender typed next to other text. Saved as:
    {"position": "start", "middle" or "end", "prefix", "suffix", "use_space", "wrap_style"}
    """
    typed = (typed or "").strip()
    config = read_json_object(saved)
    if not config:
        if "{command}" in (saved or "") or "{input}" in (saved or ""):
            return saved.replace("{command}", typed).replace("{input}", typed)
        config = {"prefix": saved or ""}

    left, right = WRAPPERS.get(str(config.get("wrap_style", "")).lower().strip(), ("", ""))
    position = str(config.get("position", "middle")).lower().strip()
    prefix = str(config.get("prefix", "")) if position != "start" else ""
    suffix = str(config.get("suffix", "")) if position != "end" else ""
    space = " " if config.get("use_space", True) else ""
    return space.join(part for part in (prefix, f"{left}{typed}{right}", suffix) if part)
