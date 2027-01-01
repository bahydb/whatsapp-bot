"""
The built-in commands (the ones that start with "-"): their words and their on/off switch.

The dashboard can switch a command off (setting cmd_enabled_<key>) and change its words
(setting cmd_triggers_<key>, a JSON list).
"""

import json
from typing import Dict, List, Optional, Set

from app.bot_texts.definitions import BuiltinCommand, PermissionLevel
from app.core.text import normalize_text, split_leading_dash
from app.database import get_setting

_COMMANDS = [
    BuiltinCommand(
        key="delete_message",
        name="حذف الرسائل (-احذفها)",
        name_en="Delete Messages (-delete / -احذفها)",
        description="حذف الرسائل بالرد عليها (متاح للجميع لرسائل البوت، وللمشرفين والمالك لأي رسالة)",
        description_en="Delete messages by reply (Available to everyone for bot messages, and to group admins & owner for any message)",
        permission=PermissionLevel.EVERYONE_AND_ADMIN,
        default_triggers=["-احذفها", "-delete", "-del"],
    ),
    BuiltinCommand(
        key="kick_member",
        name="طرد الأعضاء (-اطرد)",
        name_en="Kick Member (-kick / -اطرد)",
        description="طرد عضو من المجموعة بالرد على رسالته أو منشنته (متاح لمشرفي المجموعة والمالك)",
        description_en="Kick a member by reply or mention (Available to group admins & owner)",
        permission=PermissionLevel.WA_ADMIN,
        default_triggers=["-اطرد", "-kick"],
    ),
    BuiltinCommand(
        key="sticker_maker",
        name="صانع الملصقات (-ستكرها)",
        name_en="Sticker Maker (-sticker / -ستكرها)",
        description="تحويل الصور والفيديوهات والملصقات إلى ملصق واتساب",
        description_en="Convert images, videos, and GIFs into WhatsApp stickers",
        permission=PermissionLevel.EVERYONE,
        default_triggers=["-ستكرها", "-لصقها", "-sticker", "-s"],
    ),
    BuiltinCommand(
        key="video_downloader",
        name="تحميل المقاطع (-حملها)",
        name_en="Video Downloader (-download / -حملها)",
        description="تنزيل مقاطع الفيديو والصور من إنستقرام ومنصة X وتيك توك، ومقاطع يوتيوب شورتس",
        description_en="Download videos and pictures from Instagram, X and TikTok (no watermark), and YouTube Shorts",
        permission=PermissionLevel.EVERYONE,
        default_triggers=["-حملها", "-download", "-dl"],
    ),
    BuiltinCommand(
        key="voice_transcribe",
        name="تفريغ الصوتيات (-اكتبها)",
        name_en="Voice Transcription (-transcribe / -اكتبها)",
        description="تحويل الرسائل والتسجيلات الصوتية إلى نص بدقة عالية عبر Gemini AI",
        description_en="Transcribe voice notes and audio into text via Gemini AI",
        permission=PermissionLevel.EVERYONE,
        default_triggers=["-اكتبها", "-transcribe", "-text"],
    ),
    BuiltinCommand(
        key="summarize",
        name="التلخيص الذكي (-لخصها)",
        name_en="Smart Summaries (-summarize / -لخصها)",
        description="تلخيص الرسائل النصية والصوتية والصور والفيديوهات بالرد عليها عبر Gemini AI",
        description_en="Summarize text, voice, image, and video messages by reply via Gemini AI",
        permission=PermissionLevel.EVERYONE,
        default_triggers=["-لخصها", "-summarize"],
    ),
    BuiltinCommand(
        key="mention_all",
        name="منشن الكل (-منشن الكل)",
        name_en="Mention All (-all / -everyone)",
        description="عمل منشن لجميع أعضاء المجموعة في رسالة واحدة",
        description_en="Mention all group members in a single message",
        permission=PermissionLevel.OWNER_AND_WHITELISTED,
        default_triggers=["-منشن الكل", "-منشن_الكل", "-منشن للكل", "-all", "-everyone", "-mention all"],
    ),
    BuiltinCommand(
        key="group_mention_lists",
        name="قوائم المنشن المخصصة (-add / -delete)",
        name_en="Custom Mention Lists (-add / -delete)",
        description="إنشاء وإدارة واستدعاء قوائم منشن فرعية مخصصة للمجموعات",
        description_en="Create, manage, and mention custom sub-lists within groups",
        permission=PermissionLevel.BOT_OWNER_AND_RIGHT_HAND,
        default_triggers=["-add", "-delete", "-remove"],
        fixed_words=True,
    ),
    BuiltinCommand(
        key="save_it",
        name="حفظ في مكتبة الوسائط (-saveit)",
        name_en="Save to Media Library (-saveit / -save)",
        description="حفظ الوسائط والملصقات في مكتبة وسائط لوحة التحكم",
        description_en="Save media and stickers directly into the dashboard media library",
        permission=PermissionLevel.BOT_OWNER_AND_RIGHT_HAND,
        default_triggers=["-saveit", "-save", "-حفظ"],
    ),
    BuiltinCommand(
        key="help_menu",
        name="قائمة الأوامر (-help / -المساعدة)",
        name_en="Help Menu (-help / -commands)",
        description="عرض قائمة المساعدة والأوامر المتاحة في البوت",
        description_en="Display bot help menu and list of available commands",
        permission=PermissionLevel.EVERYONE,
        default_triggers=["-help", "-commands", "-المساعدة", "-مساعدة", "-اوامر", "-الاوامر"],
    ),
    BuiltinCommand(
        key="ping",
        name="فحص الاتصال (-ping)",
        name_en="Ping Check (-ping)",
        description="التحقق من اتصال واستجابة خادم البوت",
        description_en="Check bot connection latency and server responsiveness",
        permission=PermissionLevel.EVERYONE,
        default_triggers=["-ping"],
    ),
]

BUILTIN_COMMANDS_REGISTRY: Dict[str, BuiltinCommand] = {c.key: c for c in _COMMANDS}

# Older names of some commands, still accepted.
COMMAND_KEY_ALIASES = {
    "kick_user": "kick_member",
    "transcribe_audio": "voice_transcribe",
    "mention_lists": "group_mention_lists",
    "admin_saveit": "save_it",
}


def normalize_command_key(key: str) -> str:
    """Returns the current name of a command, also when an older name is given."""
    clean = str(key).strip()
    return COMMAND_KEY_ALIASES.get(clean, clean)


def is_command_enabled(key: str) -> bool:
    """Is this built-in command switched on in the dashboard?"""
    command = normalize_command_key(key)
    for name in (command, key):
        value = get_setting(f"cmd_enabled_{name}")
        if value is not None:
            return value == "1"
    if command == "voice_transcribe":
        return get_setting("transcription_enabled", "1") == "1"
    return True


def get_command_triggers(key: str) -> List[str]:
    """Returns the words that start a built-in command, as set in the dashboard."""
    command = normalize_command_key(key)
    known = BUILTIN_COMMANDS_REGISTRY.get(command)
    default = list(known.default_triggers) if known else []
    if known and known.fixed_words:
        return default
    saved = get_setting(f"cmd_triggers_{command}") or get_setting(f"cmd_triggers_{key}")
    try:
        words = json.loads(saved) if saved else []
    except ValueError:
        words = []
    if isinstance(words, list):
        words = [str(w).strip() for w in words if str(w).strip()]
        if words:
            return words

    if command == "voice_transcribe":
        older = (get_setting("transcribe_command_trigger") or "").strip()
        if older.lstrip("-") not in ("", "اكتبها"):  # "اكتبها" was saved on every bot: nobody chose it
            return [older, *default]
    return default


def get_command_words(key: str) -> Set[str]:
    """Returns the same words ready to compare with a normalized message: no dash, simple spelling."""
    words = (normalize_text(split_leading_dash(trigger)[1]) for trigger in get_command_triggers(key))
    return {word for word in words if word}


def read_command(key: str, text: Optional[str], is_group: bool) -> str:
    """
    Returns the command word when this text is the command and nothing else, or "".
    Groups need the "-" in front, private chats do not. A "!" or "؟" at the end does not matter.
    """
    has_dash, clean = split_leading_dash(text or "")
    if (is_group and not has_dash) or not is_command_enabled(key):
        return ""
    word = normalize_text(clean).strip("!؟?.،, ")
    return word if word in get_command_words(key) else ""
