"""The words of the command: -لخصها, -summarize."""

from app.bot_texts import read_command


def is_summarize_trigger(text: str, is_group: bool = False) -> bool:
    """Groups need the "-"; private chats work with or without it."""
    return bool(read_command("summarize", text, is_group))
