"""Answers the transcription command: finds the voice note, turns it into text and sends the text."""

import asyncio
import logging
import os
import shutil
import tempfile
from typing import Any, Dict, Optional, Set

from app import whatsapp
from app.bot_texts import is_command_enabled, send_bot_message
from app.core.config import WAHA_SESSION
from app.database import get_setting
from app.features.custom_commands.counting import fill
from app.features.transcription.audio import AudioProcessingError, QuotaExhaustedError, RateLimitExceededError
from app.features.transcription.command import (
    detect_transcribe_lang,
    is_transcribe_trigger,
    split_message_for_whatsapp,
)
from app.features.transcription.history import get_cached_transcript, set_cached_transcript
from app.features.transcription.keys import get_gemini_api_key
from app.features.transcription.listeners import BEST_EFFORT_CANDIDATES, select_best_effort_candidate
from app.features.transcription.pipeline import (
    FullAccuracyStrategy,
    MediaTooLongError,
    MediaTooShortError,
    transcribe_media_file,
)
from app.messages.message import Message

logger = logging.getLogger("transcription")

_in_progress: Set[str] = set()  # voice notes this process is working on, so nobody gets the same text twice

SWITCHED_OFF = "⚠️ ميزة تفريغ الصوتيات معطلة حالياً من لوحة تحكم البوت."
DAILY_LIMIT = "⚠️ تم استهلاك الحد اليومي لخدمة تفريغ الصوتيات (Gemini API Quota Exceeded). يرجى المحاولة في وقت لاحق."
BUSY = "⚠️ خوادم التفريغ مشغولة حالياً بكثرة الطلبات. يرجى المحاولة مجدداً بعد دقيقة."


async def _send_transcript(text: str, lang: str, address: Dict[str, Any], unclear: bool = False) -> None:
    title = "📝 *Voice Transcript:*" if lang == "en" else "📝 *التفريغ الصوتي:*"
    for part in split_message_for_whatsapp(f"{title}\n\n{text}"):
        await whatsapp.send_text(text=part, **address)
    if unclear:
        await send_bot_message(key="transcribe_unclear_note", lang=lang, **address)


def _length_in_words(minutes: int, seconds: int, lang: str) -> str:
    if lang == "en":
        return f"{minutes} min" + (f" {seconds} s" if seconds else "")
    return fill("{minutes} دقيقة و{seconds} ثانية", {"minutes": minutes, "seconds": seconds})


async def _find_voice_note(message: Dict[str, Any], message_id: str, chat_id: str, session_name: str) -> Optional[whatsapp.Subject]:
    """Returns the message that was replied to, the message itself, or the latest voice note of the chat."""
    subject = whatsapp.find_subject(message, message_id)
    if subject.is_reply or subject.has_media or subject.is_voice:
        return subject
    for recent in await whatsapp.get_recent_messages(chat_id, session_name, limit=6):
        found = whatsapp.Subject(str(recent.get("id") or ""), True, [recent])
        if found.is_voice and found.message_id != message_id:
            return found
    return None


async def handle_transcribe_command(
    msg_payload: Dict[str, Any],
    chat_id: str,
    message_id: str,
    session_name: str = WAHA_SESSION,
    is_admin: bool = False,
    command_text: Optional[str] = None,
) -> bool:
    lang = detect_transcribe_lang(command_text or msg_payload.get("body"))
    chat = {"chat_id": chat_id, "session_name": session_name}
    address = {**chat, "reply_to": message_id}

    if not is_command_enabled("voice_transcribe"):
        if is_admin:
            await send_bot_message(key="err_transcribe_failed", default_text=SWITCHED_OFF, lang=lang, **address)
        return True
    if get_setting("transcription_admin_only", "0") == "1" and not is_admin:
        logger.info("Transcription is for admins only; ignored a request in %s.", chat_id)
        return True

    voice = await _find_voice_note(msg_payload, message_id, chat_id, session_name)
    if not voice:
        await send_bot_message(key="err_transcribe_no_media", lang=lang, **address)
        return True
    if not voice.is_voice and (voice.is_picture or not voice.has_media):
        await send_bot_message(key="err_transcribe_unsupported", lang=lang, **address)
        return True

    to_voice = {**chat, "reply_to": voice.message_id}
    if voice.message_id in _in_progress:
        logger.info("Already working on the voice note %s.", voice.message_id)
        return True
    known = get_cached_transcript(voice.message_id)
    if known:
        await _send_transcript(known, lang, to_voice)
        return True
    if not get_gemini_api_key():
        await send_bot_message(key="err_transcribe_no_key", lang=lang, **address)
        return True

    _in_progress.add(voice.message_id)
    folder = tempfile.mkdtemp(prefix="waha_transcribe_")
    attempts = BEST_EFFORT_CANDIDATES.set([])  # texts of steps that worked, in case a later step fails
    longest = float(get_setting("transcribe_max_audio_seconds", "600") or 600)
    typing = asyncio.create_task(whatsapp.keep_typing(chat_id, session_name))
    try:
        media = await whatsapp.get_media({}, voice, chat_id, session_name)  # {}: what a message holds itself is only a preview
        if not media:
            await send_bot_message(key="err_transcribe_download", lang=lang, **address)
            return True
        path = os.path.join(folder, "input_audio.raw")
        with open(path, "wb") as file:
            file.write(media.data)

        transcript = await transcribe_media_file(path, folder, FullAccuracyStrategy(), longest)
        text = transcript.text.strip()
        if text:
            if not transcript.failed_parts:
                set_cached_transcript(voice.message_id, text)
            await _send_transcript(text, lang, to_voice)
            if transcript.failed_parts:  # nobody should think that this is everything
                await send_bot_message(key="transcribe_incomplete_note", lang=lang, **to_voice)
            return True
        guess = select_best_effort_candidate()
        if guess:
            await _send_transcript(guess, lang, to_voice, unclear=True)
        else:
            await send_bot_message(key="err_transcribe_no_speech", lang=lang, **to_voice)
    except AudioProcessingError:
        await send_bot_message(key="err_transcribe_format", lang=lang, **address)
    except MediaTooShortError:
        await send_bot_message(key="err_transcribe_too_short", lang=lang, **address)
    except MediaTooLongError as too_long:
        minutes, seconds = divmod(int(too_long.duration), 60)
        limit = max(1, int(longest / 60))
        placeholders = {
            "length": _length_in_words(minutes, seconds, lang), "limit": _length_in_words(limit, 0, lang),
            "duration_min": minutes, "duration_sec": seconds, "max_min": limit, "min": minutes, "sec": seconds,
        }
        await send_bot_message(key="err_transcribe_duration_exceeded", placeholders=placeholders, lang=lang, **address)
    except QuotaExhaustedError:
        logger.error("The daily limit of Gemini is used up.")
        await send_bot_message(key="err_transcribe_failed", default_text=DAILY_LIMIT, lang=lang, **address)
    except RateLimitExceededError:
        logger.error("Gemini is too busy, also after several tries.")
        await send_bot_message(key="err_transcribe_failed", default_text=BUSY, lang=lang, **address)
    except Exception as e:
        logger.exception("Transcription failed: %s", e)
        guess = select_best_effort_candidate()
        if guess:
            await _send_transcript(guess, lang, to_voice, unclear=True)
        else:
            await send_bot_message(key="err_transcribe_failed", lang=lang, **address)
    finally:
        typing.cancel()
        BEST_EFFORT_CANDIDATES.reset(attempts)
        _in_progress.discard(voice.message_id)
        await whatsapp.stop_typing(chat_id, session_name=session_name)
        shutil.rmtree(folder, ignore_errors=True)
    return True


async def answer(message: Message) -> bool:
    if not is_transcribe_trigger(message.text, message.is_group):
        return False
    return await handle_transcribe_command(**message.basics, is_admin=message.is_admin, command_text=message.text)
