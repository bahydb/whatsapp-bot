"""
-help answers in English, -المساعدة in Arabic. In private chats it works without the "-".

The texts are in app/bot_texts/texts/groups_and_help.py and can be changed in the dashboard.
"""

from app.bot_texts import read_command
from app.messages.message import Message


async def answer(message: Message) -> bool:
    word = read_command("help_menu", message.text, message.is_group)
    if not word or message.is_media or message.from_me:
        return False
    await message.reply_with("sys_help_en" if word.isascii() else "sys_help_ar")
    return True
