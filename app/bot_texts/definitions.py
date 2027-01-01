"""The shape of a built-in command and of a text the bot can send."""

from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Tuple


class MessageCategory(str, Enum):
    ERROR = "error"
    SYSTEM = "system"


class PermissionLevel(str, Enum):
    """Who may use a command. Only shown in the dashboard: each feature does its own check."""

    EVERYONE = "everyone"
    WA_ADMIN = "wa_admin"
    OWNER_AND_WHITELISTED = "owner_and_whitelisted"
    EVERYONE_AND_ADMIN = "everyone_and_admin"
    BOT_OWNER_AND_RIGHT_HAND = "bot_owner_and_right_hand"


# Permission -> its label in the Arabic and in the English dashboard.
PERMISSION_BADGES = {
    PermissionLevel.EVERYONE: ("الجميع", "Everyone"),
    PermissionLevel.WA_ADMIN: ("مشرفي المجموعة والمالك", "Group Admins & Owner"),
    PermissionLevel.OWNER_AND_WHITELISTED: ("المالك والمصرح لهم", "Owner & Whitelisted"),
    PermissionLevel.EVERYONE_AND_ADMIN: ("الجميع / المشرفين", "Everyone / Admins"),
    PermissionLevel.BOT_OWNER_AND_RIGHT_HAND: ("مالك البوت واليد اليمنى", "Bot Owner & Right-Hand"),
}


@dataclass(frozen=True)
class BuiltinCommand:
    key: str
    name: str
    name_en: str
    description: str
    description_en: str
    permission: PermissionLevel
    default_triggers: List[str]
    fixed_words: bool = False  # True: every word means something else, so they cannot be changed

    @property
    def permission_badge(self) -> Tuple[str, str]:
        """Who may use it, in Arabic and in English."""
        return PERMISSION_BADGES[self.permission]


@dataclass(frozen=True)
class BotMessage:
    key: str  # keys of error messages start with "err_"
    name: str
    name_en: str
    description: str
    description_en: str
    default_text: str
    default_text_en: str = ""  # used when the command was written in English
    legacy_setting_key: Optional[str] = None  # an older name under which the text may still be saved
    placeholders: Tuple[str, ...] = ()

    @property
    def category(self) -> MessageCategory:
        return MessageCategory.ERROR if self.key.startswith("err_") else MessageCategory.SYSTEM
