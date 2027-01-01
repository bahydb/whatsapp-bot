"""-ping: a short answer that shows the bot is running. In private chats it works without the "-"."""

from app.bot_texts import read_command
from app.messages.message import Message


async def answer(message: Message) -> bool:
    word = read_command("ping", message.text, message.is_group)
    if not word or message.from_me:
        return False
    await message.reply_with("sys_ping", lang="en" if word.isascii() else "ar")
    return True
