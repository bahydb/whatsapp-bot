"""Answers the sticker command: gets the picture or video, makes the sticker and sends it."""

import asyncio
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from app import whatsapp
from app.bot_texts import send_bot_message
from app.core.config import DEFAULT_STICKER_PACK_AUTHOR, WAHA_SESSION
from app.core.heavy import run_heavy
from app.database import get_setting
from app.features.stickers.animated import make_animated_sticker
from app.features.stickers.background import remove_background
from app.features.stickers.command import StickerCommand, is_sticker_trigger, parse_sticker_command
from app.features.stickers.limits import (
    SAFE_STICKER_BYTES,
    get_animated_sticker_max_bytes,
    get_animated_sticker_max_duration,
)
from app.features.stickers.media_info import (
    check_min_frame_duration,
    get_video_duration_seconds,
    get_webp_duration_seconds,
    is_animated_webp,
    is_full_size,
    is_video_or_gif,
)
from app.features.stickers.metadata import inject_whatsapp_metadata, webp_has_sound_metadata
from app.features.stickers.photo import fills_the_sticker, make_static_sticker
from app.features.stickers.sound import Sound, decrypt_whatsapp_sticker_audio, trim_sound
from app.messages.message import Message

logger = logging.getLogger("stickers")


@dataclass
class Sticker:
    """A finished sticker, ready to send."""

    data: bytes
    sound: Optional[Sound] = None
    sound_expired: bool = False  # it had a sound, but WhatsApp does not keep it any more
    details: Optional[Dict[str, Any]] = None  # how many seconds were cut off


@dataclass
class Request:
    """What the sender asked for."""

    message: Dict[str, Any]
    chat_id: str
    session_name: str
    command: StickerCommand
    subject: whatsapp.Subject
    media: whatsapp.Media
    pack_name: str = ""
    author: str = ""


async def _names(message: Dict[str, Any], command: StickerCommand, session_name: str) -> Tuple[str, str]:
    """Returns the pack name and the author to write inside the sticker."""
    pack_name = get_setting("sticker_pack_name", "") or ""
    if command.custom_rights:
        pack_name = command.custom_rights
    elif command.want_rights:
        pack_name = await whatsapp.get_sender_name(message, session_name) or pack_name
    return pack_name, get_setting("sticker_pack_author", DEFAULT_STICKER_PACK_AUTHOR) or ""


async def _photo_sticker(request: Request, is_cutout: bool) -> Sticker:
    data, names = request.media.data, (request.pack_name, request.author)
    if request.media.is_webp and len(data) <= SAFE_STICKER_BYTES and await asyncio.to_thread(fills_the_sticker, data):
        return Sticker(inject_whatsapp_metadata(data, *names))  # already a good sticker: only our name is new
    blur = False if is_cutout else None  # a cut-out never gets the blurred background
    return Sticker(await asyncio.to_thread(make_static_sticker, data, *names, sticker_blur_enabled=blur))


async def _video_sticker(request: Request) -> Optional[Sticker]:
    is_gif = "gif" in request.media.mimetype or request.media.data.startswith(b"GIF8")
    data, error, details = await asyncio.to_thread(
        make_animated_sticker, request.media.data, ext=".gif" if is_gif else ".mp4",
        pack_name=request.pack_name, author=request.author, want_sound=request.command.want_sound,
    )
    if not data:
        logger.error("Could not make a sticker from the video: %s", error)
        return None
    ogg = details.get("audio_ogg")
    sound = Sound(ogg, details["used_duration"], details["sound_sha256"]) if ogg else None
    return Sticker(data, sound, details=details)


def _seconds_of_sticker(data: bytes) -> float:
    seconds = get_webp_duration_seconds(data)
    if seconds:
        return seconds
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "sticker.webp")
        with open(path, "wb") as file:
            file.write(data)
        return get_video_duration_seconds(path)


async def _sound_of_sticker(request: Request, seconds: float) -> Tuple[Optional[Sound], bool]:
    """Returns (the sound of somebody's sound sticker, did it have a sound that is gone now?)."""
    places = [*request.subject.parts, request.message]
    details = next(filter(None, map(whatsapp.sticker_audio_of, places)), None)
    if not details:
        details = await whatsapp.fetch_message_sticker_audio_from_waha(
            request.chat_id, request.subject.message_id, request.session_name,
            stanza_id=(request.message.get("_data") or {}).get("quotedStanzaID"),
        )
    unlocked = await asyncio.to_thread(decrypt_whatsapp_sticker_audio, details) if details else None
    if unlocked:
        return Sound(unlocked[0], float(details.get("duration") or seconds or 1), unlocked[1]), False
    return None, bool(details) or webp_has_sound_metadata(request.media.data)


async def _copy_moving_sticker(request: Request) -> Optional[Sticker]:
    """Takes over a moving sticker. It stays exactly as it is, unless it is too big, too long or too small."""
    data, names = request.media.data, (request.pack_name, request.author)
    seconds = await asyncio.to_thread(_seconds_of_sticker, data)
    sound, sound_expired = None, False
    if request.command.want_sound:
        sound, sound_expired = await _sound_of_sticker(request, seconds)

    max_bytes = get_animated_sticker_max_bytes()
    is_fine = (
        len(data) <= max_bytes
        and seconds <= get_animated_sticker_max_duration()
        and check_min_frame_duration(data)
        and (sound or len(data) > SAFE_STICKER_BYTES or is_full_size(data))
    )
    details: Dict[str, Any] = {}
    if not is_fine:
        smaller, _, details = await asyncio.to_thread(
            make_animated_sticker, data, ext=".webp", pack_name=request.pack_name, author=request.author
        )
        if smaller:
            data = smaller
            if sound and details.get("was_trimmed"):
                sound = await asyncio.to_thread(trim_sound, sound, details["used_duration"])
        elif len(data) > max_bytes:
            logger.warning("The moving sticker is too big and could not be made smaller; nothing was sent.")
            return None
    if data is request.media.data or sound:
        data = inject_whatsapp_metadata(data, *names, sound_sha256=sound.sha256 if sound else None)
    return Sticker(data, sound, sound_expired, details)


def _is_moving(media: whatsapp.Media, subject: whatsapp.Subject) -> bool:
    if media.is_webp:
        return is_animated_webp(media.data) or subject.is_animated
    return is_video_or_gif(media.mimetype) or media.data.startswith(b"GIF8") or b"ftyp" in media.data[:32]


async def _send_trimmed_notice(details: Dict[str, Any], lang: str, answer: Dict[str, Any]) -> None:
    """Tells how many seconds of the video are missing in the sticker."""
    seconds = {"used": details["used_duration"], "cut": details["cut_duration"], "total": details["original_duration"]}
    await send_bot_message(
        key="sys_sticker_trimmed", placeholders={name: f"{value:g}" for name, value in seconds.items()}, lang=lang, **answer
    )


async def handle_sticker_command(
    msg_payload: Dict[str, Any],
    chat_id: str,
    message_id: str,
    session_name: str = WAHA_SESSION,
    command_text: Optional[str] = None,
    is_group: Optional[bool] = None,
) -> bool:
    if command_text is None:
        command_text = whatsapp.text_of(msg_payload)
    if is_group is None:
        is_group = chat_id.endswith("@g.us")
    command = parse_sticker_command(command_text, is_group) or StickerCommand("ستكرها")
    lang = "en" if re.search(r"[A-Za-z]", command.trigger) else "ar"
    answer = {"chat_id": chat_id, "session_name": session_name, "reply_to": message_id}

    subject = whatsapp.find_subject(msg_payload, message_id)
    media = await whatsapp.get_media(msg_payload, subject, chat_id, session_name)
    if not media:
        await send_bot_message(key="err_sticker_no_media", lang=lang, **answer)
        return True
    moves = _is_moving(media, subject)

    cutout = None
    if command.want_cutout:
        cutout = None if moves else await run_heavy(remove_background, media.data)
        if cutout:
            media = whatsapp.Media(cutout, "image/png")
        else:  # say why, and still send a sticker with its background
            reason = "sys_sticker_cutout_still_only" if moves else "sys_sticker_cutout_failed"
            await send_bot_message(key=reason, lang=lang, **answer)

    names = await _names(msg_payload, command, session_name)
    request = Request(msg_payload, chat_id, session_name, command, subject, media, *names)
    try:
        if not moves:
            sticker = await _photo_sticker(request, bool(cutout))
        elif media.is_webp:
            sticker = await _copy_moving_sticker(request)
            if not sticker:
                return True
        else:
            sticker = await _video_sticker(request)
        if sticker:
            sound = {"sticker_audio": sticker.sound.for_waha()} if sticker.sound else {}
            await whatsapp.send_sticker(file_bytes=sticker.data, mimetype="image/webp", **answer, **sound)
    except Exception as e:
        logger.exception("Could not make the sticker: %s", e)
        sticker = None
    if not sticker:
        await send_bot_message(key="err_sticker_failed", lang=lang, **answer)
        return True

    if sticker.details and sticker.details.get("was_trimmed"):
        await _send_trimmed_notice(sticker.details, lang, answer)
    if command.want_sound and not sticker.sound:
        missing = "sys_sticker_sound_expired" if sticker.sound_expired else "sys_sticker_no_sound"
        await send_bot_message(key=missing, lang=lang, **answer)
    return True


async def answer(message: Message) -> bool:
    if not is_sticker_trigger(message.text, message.is_group):
        return False
    return await handle_sticker_command(**message.basics, command_text=message.text, is_group=message.is_group)
