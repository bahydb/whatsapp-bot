"""What the "Bot texts" page of the dashboard reads and changes."""

import json
from typing import Any, Dict, List, Optional

from app.bot_texts.commands import (
    BUILTIN_COMMANDS_REGISTRY,
    get_command_triggers,
    is_command_enabled,
    normalize_command_key,
)
from app.bot_texts.definitions import MessageCategory
from app.bot_texts.messages import (
    BOT_MESSAGES_REGISTRY,
    get_bot_message_text,
    is_message_silent,
    normalize_message_key,
)
from app.core.text import normalize_text, split_leading_dash
from app.database import delete_setting, get_setting, set_setting, set_settings


def _describe_command(command) -> Dict[str, Any]:
    badge, badge_en = command.permission_badge
    return {
        "key": command.key,
        "name": command.name,
        "name_en": command.name_en,
        "description": command.description,
        "description_en": command.description_en,
        "permission": command.permission.value,
        "permission_badge": badge,
        "permission_badge_en": badge_en,
        "enabled": is_command_enabled(command.key),
        "triggers": get_command_triggers(command.key),
        "default_triggers": list(command.default_triggers),
        "fixed_words": command.fixed_words,
    }


def _describe_message(message) -> Dict[str, Any]:
    return {
        "key": message.key,
        "name": message.name,
        "name_en": message.name_en,
        "description": message.description,
        "description_en": message.description_en,
        "text": get_bot_message_text(message.key),
        "default_text": message.default_text,
        "is_silent": is_message_silent(message.key),
        "default_silent": False,
        "placeholders": list(message.placeholders),
    }


def get_all_bot_messages_config() -> Dict[str, Any]:
    """Returns every command and every text with its current state."""
    messages = BOT_MESSAGES_REGISTRY.values()
    return {
        "section_silence": {s: get_setting(f"msg_silent_all_{s}", "0") == "1" for s in ("error", "system")},
        "commands": [_describe_command(c) for c in BUILTIN_COMMANDS_REGISTRY.values()],
        "errors": [_describe_message(m) for m in messages if m.category == MessageCategory.ERROR],
        "system": [_describe_message(m) for m in messages if m.category == MessageCategory.SYSTEM],
    }


def update_message(key: str, text: Optional[str] = None, is_silent: Optional[bool] = None) -> Dict[str, Any]:
    """Saves a new wording and/or the silence switch of one text."""
    main_key = normalize_message_key(key)
    message = BOT_MESSAGES_REGISTRY.get(main_key)
    if not message:
        raise KeyError(f"Message key '{key}' not found in registry.")
    if text is not None:
        set_setting(f"msg_text_{main_key}", str(text))
        if message.legacy_setting_key:
            set_setting(message.legacy_setting_key, str(text))
    if is_silent is not None:
        set_setting(f"msg_silent_{main_key}", "1" if is_silent else "0")
    return {"key": main_key, "text": get_bot_message_text(main_key), "is_silent": is_message_silent(main_key)}


def set_section_silence(section: str, silent: bool) -> bool:
    """Switches all error messages, or all confirmations, off or on."""
    section = section.strip().lower()
    if section not in ("error", "system"):
        raise ValueError("Section must be 'error' or 'system'")
    set_setting(f"msg_silent_all_{section}", "1" if silent else "0")
    return silent


def update_command(key: str, enabled: Optional[bool] = None, triggers: Optional[List[str]] = None) -> Dict[str, Any]:
    """Switches a built-in command on or off and/or changes its words (each one gets a leading "-")."""
    command = normalize_command_key(key)
    if command not in BUILTIN_COMMANDS_REGISTRY:
        raise KeyError(f"Command key '{key}' not found in registry.")
    changes = {}
    if triggers is not None:
        if BUILTIN_COMMANDS_REGISTRY[command].fixed_words:
            raise ValueError("The words of this command cannot be changed.")
        words = [split_leading_dash(str(trigger))[1] for trigger in triggers]
        words = list(dict.fromkeys(f"-{word}" for word in words if normalize_text(word)))
        if not words:
            raise ValueError("At least one trigger is required for command.")
        changes[f"cmd_triggers_{command}"] = json.dumps(words, ensure_ascii=False)
    if enabled is not None:
        changes[f"cmd_enabled_{command}"] = "1" if enabled else "0"
    set_settings(changes)

    return {"key": command, "enabled": is_command_enabled(command), "triggers": get_command_triggers(command)}


def reset_message_or_command(key: str) -> str:
    """Forgets every change made to one command or one text."""
    command, message_key = normalize_command_key(key), normalize_message_key(key)
    if command in BUILTIN_COMMANDS_REGISTRY:
        delete_setting(f"cmd_enabled_{command}")
        delete_setting(f"cmd_triggers_{command}")
        if command == "voice_transcribe":  # the names of these two in older versions
            delete_setting("transcribe_command_trigger")
            delete_setting("transcription_enabled")
        return command

    message = BOT_MESSAGES_REGISTRY.get(message_key)
    if not message:
        raise KeyError(f"Item '{key}' not found in bot messages or commands registry.")
    delete_setting(f"msg_text_{message_key}")
    delete_setting(f"msg_silent_{message_key}")
    if message.legacy_setting_key:
        set_setting(message.legacy_setting_key, message.default_text)
    return message_key
