"""The words that start a transcription (-اكتبها, -transcribe), and cutting long answers into messages."""

from typing import List, Optional

from app.bot_texts import detect_command_language, read_command


def is_transcribe_trigger(body: str, is_group: bool = False) -> bool:
    """Is this message the transcription command? Groups need the "-" in front."""
    return bool(read_command("voice_transcribe", body, is_group))


def detect_transcribe_lang(body: Optional[str]) -> str:
    return detect_command_language(body)


def split_message_for_whatsapp(text: str, max_chars: int = 3500) -> List[str]:
    """Cuts a long text into several messages, between lines or, for very long lines, between words."""
    if len(text) <= max_chars:
        return [text]
    messages, current = [], ""
    for line in text.split("\n"):
        pieces = [("\n", line)] if len(line) <= max_chars else [(" ", word) for word in line.split(" ")]
        for number, (glue, piece) in enumerate(pieces):
            glue = "\n" if number == 0 else glue
            if current and len(current) + len(glue) + len(piece) > max_chars:
                messages.append(current.strip())
                current = ""
            current = f"{current}{glue}{piece}" if current else piece
    if current:
        messages.append(current.strip())
    return messages
