"""
Every setting that the dashboard can change: its usual value and which values are allowed.

A new setting needs one line in SETTINGS. The dashboard API then reads, checks and saves it.
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from app.bot_texts import BOT_MESSAGES_REGISTRY
from app.core.config import DEFAULT_ADMIN_PHONE, DEFAULT_STICKER_PACK_AUTHOR, WAHA_SESSION
from app.core.phones import get_command_allowed_numbers_list
from app.database import DEFAULT_HIJAZI_STARTER_VOCAB, get_setting

GEMINI_MODEL = "gemini-3-flash-preview"


@dataclass(frozen=True)
class Setting:
    usual: Any  # used while nothing is saved. Its type (yes/no, number or text) is the type of the setting
    lowest: Optional[float] = None
    highest: Optional[float] = None
    choices: Tuple[str, ...] = ()
    correct_it: bool = False  # a number outside the limits is corrected, not refused
    may_be_empty: bool = False  # an empty text stays empty and does not become the usual value
    saved_as: str = ""  # the name in the database, when it is another one (its own name was used by older versions)


SETTINGS: Dict[str, Setting] = {
    # The bot
    "bot_enabled": Setting(True),
    "reply_in_groups": Setting(False),
    "waha_session": Setting(WAHA_SESSION),
    "admin_phone_number": Setting(DEFAULT_ADMIN_PHONE, may_be_empty=True),
    "right_hand_numbers": Setting(""),
    "mention_all_allow_all_members": Setting(False),
    "ticket_alerts_enabled": Setting(True),
    "ticket_alert_numbers": Setting(""),
    # Stickers
    "sticker_pack_name": Setting(""),
    "sticker_pack_author": Setting(DEFAULT_STICKER_PACK_AUTHOR, may_be_empty=True),
    "sticker_sound_flag": Setting("ص"),
    "sticker_rights_flag": Setting("ح"),
    "sticker_cutout_flag": Setting("ش"),
    "sticker_scale_mode": Setting("max"),
    "sticker_blur_enabled": Setting(True),
    "sticker_max_duration": Setting(60.0, 1, 60, correct_it=True),
    "sticker_max_bytes": Setting(980_000, 100_000, 995_000, correct_it=True),
    "twitter_translate_model": Setting(GEMINI_MODEL),  # translates the text of posts from X
    # Voice messages to text
    "transcription_enabled": Setting(True, saved_as="cmd_enabled_voice_transcribe"),
    "transcription_admin_only": Setting(False),
    "gemini_transcribe_model": Setting(GEMINI_MODEL),
    "gemini_merge_model": Setting(GEMINI_MODEL),
    "gemini_max_rpm": Setting(15, 1, 15),
    "transcribe_single_max_seconds": Setting(60.0, 1),
    "transcribe_chunk_seconds": Setting(55.0, 1),
    "transcribe_max_audio_seconds": Setting(600.0, 1, 3600),
    "transcribe_max_concurrency": Setting(3, 1, 10),
    "transcribe_dual_mode": Setting("triple", choices=("triple", "dual-arabic-only", "dual-always", "off")),
    "transcribe_judge_model": Setting(GEMINI_MODEL),
    "transcribe_judge_audio_enabled": Setting(True),
    "transcribe_judge_max_audio_sec": Setting(90.0, 1),
    "transcribe_similarity_threshold": Setting(0.90, 0.1, 1),
    "transcribe_dialect_vocab": Setting(DEFAULT_HIJAZI_STARTER_VOCAB, may_be_empty=True),
    # Summaries
    "summary_enabled": Setting(True, saved_as="cmd_enabled_summarize"),
    "summary_admin_only": Setting(False),
    "summary_max_media_seconds": Setting(1800, 30, 3600),
    "summary_user_limit": Setting(1, 0, 100),  # 0 = no limit
    "summary_user_window_minutes": Setting(10, 1, 1440),
}

# Texts of the bot that also have an older setting name, like "ban_response_template".
TEXT_NAMES = {m.legacy_setting_key: m.key for m in BOT_MESSAGES_REGISTRY.values() if m.legacy_setting_key}


def read_setting(name: str) -> Any:
    """Returns the saved value in the right type, or the usual one."""
    setting = SETTINGS[name]
    saved = get_setting(setting.saved_as or name)
    if saved is None:
        saved = get_setting(name)
    if saved is None or not (saved.strip() or setting.may_be_empty):
        return setting.usual
    if isinstance(setting.usual, bool):
        return saved == "1"
    if isinstance(setting.usual, str):
        return saved
    try:
        return type(setting.usual)(float(saved))
    except ValueError:
        return setting.usual


def text_to_save(name: str, value: Any) -> str:
    """Returns the value the way it is saved. Raises ValueError when it is not allowed."""
    setting = SETTINGS[name]
    if isinstance(setting.usual, bool):
        return "1" if value else "0"
    if isinstance(setting.usual, str):
        value = value.strip()
        if name == "ticket_alert_numbers":
            return clean_numbers(value)
        if setting.choices and value not in setting.choices:
            raise ValueError(f"{name} must be one of: {', '.join(setting.choices)}")
        return value if value or setting.may_be_empty else setting.usual

    lowest = value if setting.lowest is None else setting.lowest
    highest = max(value, lowest) if setting.highest is None else setting.highest
    if setting.correct_it:
        value = min(max(value, lowest), highest)
    if not lowest <= value <= highest:  # also refuses "not a number"
        limits = f"at least {lowest}" if setting.highest is None else f"between {lowest} and {highest}"
        raise ValueError(f"{name} must be {limits}")
    return str(int(value)) if float(value).is_integer() else str(round(value, 2))


def clean_numbers(text: str) -> str:
    """One phone number per line, without spaces and invisible characters."""
    return "\n".join(get_command_allowed_numbers_list(text))
