"""Answers the command, step by step: find the message, check the limits, wait for a turn, summarize, send."""

import asyncio
import logging
import math
import os
import shutil
import tempfile
from typing import Any, Dict, Optional

from app import whatsapp
from app.bot_texts import detect_command_language, send_bot_message
from app.core.config import WAHA_SESSION
from app.database import get_setting
from app.features.summaries import turns, usage
from app.features.summaries.command import is_summarize_trigger
from app.features.summaries.content import EXTRACTORS, UnreadableMediaError
from app.features.summaries.source import (
    MediaTooLargeError,
    MediaUnavailableError,
    describe,
    download_media_file,
    fetch_message,
    find_target,
)
from app.features.summaries.writer import AlreadyShortError, NothingToSummarizeError, write_summary
from app.features.transcription import shared_cache
from app.features.transcription.command import split_message_for_whatsapp
from app.features.transcription.keys import get_gemini_api_key
from app.features.transcription.pipeline import MediaTooLongError, MediaTooShortError
from app.messages.message import Message

logger = logging.getLogger("summarizer")

MIN_WORDS, MIN_CHARS = 15, 100


class _Rejected(Exception):
    """Ends the command with one of the bot's own messages."""

    def __init__(self, key: str, **placeholders):
        super().__init__(key)
        self.key = key
        self.placeholders = placeholders


def _int_setting(key: str, default: int) -> int:
    try:
        return int(float(get_setting(key, str(default))))
    except (TypeError, ValueError):
        return default


def is_too_short(text: str) -> bool:
    return len(text.split()) < MIN_WORDS and len(text) < MIN_CHARS


async def _send_summary(summary: str, target_id: str, chat_id: str, session_name: str) -> None:
    for part in split_message_for_whatsapp(summary):
        await whatsapp.send_text(chat_id=chat_id, text=part, session_name=session_name, reply_to=target_id)


async def _make_summary(target, chat_id: str, session_name: str, lang: str) -> str:
    max_seconds = _int_setting("summary_max_media_seconds", 1800)
    temp_dir = tempfile.mkdtemp(prefix="waha_summary_")
    try:
        path = os.path.join(temp_dir, "input.bin")
        if target.kind != "text":
            message = await fetch_message(chat_id, target.message_id, session_name)
            found = describe(message, target.message_id)
            if found.kind == "text" or (found.kind and not target.kind):
                target.kind, target.text = found.kind, found.text
            if target.kind not in EXTRACTORS:
                raise _Rejected("err_summary_unsupported" if target.kind else "err_summary_failed")
            if target.kind != "text":
                await download_media_file(message, path)
        if target.kind == "text" and is_too_short(target.text):
            raise _Rejected("err_summary_too_short")
        content = await EXTRACTORS[target.kind](target, path, temp_dir, max_seconds)
        return await write_summary(content, lang)
    finally:
        await asyncio.to_thread(shutil.rmtree, temp_dir, ignore_errors=True)


async def handle_summarize_command(
    msg_payload: Dict[str, Any],
    chat_id: str,
    message_id: str,
    session_name: str = WAHA_SESSION,
    is_admin: bool = False,
    sender_id: str = "",
    command_text: Optional[str] = None,
) -> bool:
    lang = detect_command_language(command_text or msg_payload.get("body", ""))
    if get_setting("summary_admin_only", "0") == "1" and not is_admin:
        logger.info(f"Ignored summary request from non-admin in {chat_id} (admin-only mode).")
        return True

    typing: Optional[asyncio.Task] = None
    ticket: Optional[int] = None
    saved_as = f"short_summary_{lang}"  # where every worker finds a summary that was already made
    target = find_target(msg_payload)
    try:
        if not target or not target.message_id:
            raise _Rejected("err_summary_no_target")
        if target.kind == "unsupported":
            raise _Rejected("err_summary_unsupported")
        if target.kind == "text" and is_too_short(target.text):
            raise _Rejected("err_summary_too_short")
        max_seconds = _int_setting("summary_max_media_seconds", 1800)
        if target.kind in ("audio", "video") and target.duration > max_seconds:
            raise MediaTooLongError(target.duration, max_seconds)

        summary = await asyncio.to_thread(shared_cache.get, saved_as, target.message_id)
        if not summary:
            if not get_gemini_api_key():
                raise _Rejected("err_summary_no_key")
            limit = _int_setting("summary_user_limit", 1)
            if limit > 0 and not is_admin:
                window = max(1, _int_setting("summary_user_window_minutes", 10))
                ticket, wait = await asyncio.to_thread(usage.take, sender_id or chat_id, limit, window)
                if ticket is None:
                    raise _Rejected(
                        "err_summary_rate_limited", limit=limit, window=window, wait=max(1, math.ceil(wait / 60))
                    )

            async def tell_waiting(count: int) -> None:
                await send_bot_message(
                    chat_id=chat_id, key="summary_queued", placeholders={"ahead": count},
                    session_name=session_name, reply_to=message_id, lang=lang,
                )

            async with turns.my_turn(chat_id, tell_waiting):
                # The request before this one may have been for the same message.
                summary = await asyncio.to_thread(shared_cache.get, saved_as, target.message_id)
                if not summary:
                    typing = asyncio.create_task(whatsapp.keep_typing(chat_id, session_name))
                    summary = await _make_summary(target, chat_id, session_name, lang)
                    ticket = None  # Finished work counts towards the limit.
                    await asyncio.to_thread(shared_cache.put, saved_as, target.message_id, summary)
                await _send_summary(summary, target.message_id, chat_id, session_name)
            return True

        await _send_summary(summary, target.message_id, chat_id, session_name)
        return True

    except _Rejected as e:
        problem, values = e.key, e.placeholders
    except MediaTooLongError as e:
        problem = "err_summary_too_long"
        values = {"minutes": math.ceil(e.duration / 60), "max_min": f"{e.limit / 60:g}"}
    except MediaTooLargeError:
        problem, values = "err_summary_too_large", {}
    except AlreadyShortError:
        problem, values = "err_summary_too_short", {}
    except (NothingToSummarizeError, MediaTooShortError):
        problem, values = "err_summary_nothing", {}
    except (MediaUnavailableError, UnreadableMediaError) as e:
        logger.warning(f"Media to summarize is unavailable: {e}")
        problem, values = "err_summary_media", {}
    except Exception as e:
        logger.exception(f"Summary failed: {e}")
        problem, values = "err_summary_failed", {}
    finally:
        if typing:
            typing.cancel()
            await whatsapp.stop_typing(chat_id, session_name=session_name)
        if ticket is not None:
            await asyncio.to_thread(usage.refund, ticket)

    await send_bot_message(
        chat_id=chat_id, key=problem, placeholders=values, session_name=session_name, reply_to=message_id, lang=lang
    )
    return True


async def answer(message: Message) -> bool:
    if not is_summarize_trigger(message.text, message.is_group):
        return False
    return await handle_summarize_command(
        **message.basics, is_admin=message.is_admin, sender_id=message.phone or message.sender, command_text=message.text
    )
