"""
The bot's built-in commands and every text it can send. All of it can be changed in the dashboard.

- commands.py     the built-in commands and the words that start them
- texts/          the default wording of every message, one file per topic
- messages.py     finds the current wording and sends it
- editing.py      saves the changes made in the dashboard
"""

from app.bot_texts.commands import (
    BUILTIN_COMMANDS_REGISTRY,
    get_command_triggers,
    get_command_words,
    is_command_enabled,
    normalize_command_key,
    read_command,
)
from app.bot_texts.definitions import MessageCategory, PermissionLevel
from app.bot_texts.editing import (
    get_all_bot_messages_config,
    reset_message_or_command,
    set_section_silence,
    update_command,
    update_message,
)
from app.bot_texts.messages import (
    BOT_MESSAGES_REGISTRY,
    detect_command_language,
    get_bot_message_text,
    is_message_silent,
    normalize_message_key,
    send_bot_message,
)
from app.bot_texts.texts.help_menu import DEFAULT_HELP_AR, DEFAULT_HELP_EN

__all__ = [
    "BOT_MESSAGES_REGISTRY",
    "BUILTIN_COMMANDS_REGISTRY",
    "DEFAULT_HELP_AR",
    "DEFAULT_HELP_EN",
    "MessageCategory",
    "PermissionLevel",
    "detect_command_language",
    "get_all_bot_messages_config",
    "get_bot_message_text",
    "get_command_triggers",
    "get_command_words",
    "is_command_enabled",
    "is_message_silent",
    "normalize_command_key",
    "normalize_message_key",
    "read_command",
    "reset_message_or_command",
    "send_bot_message",
    "set_section_silence",
    "update_command",
    "update_message",
]
