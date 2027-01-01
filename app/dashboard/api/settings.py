"""Reading and saving the settings of the bot. settings_table.py knows which ones exist."""

import asyncio
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, create_model

from app import whatsapp
from app.bot_texts import BOT_MESSAGES_REGISTRY, get_bot_message_text, get_command_triggers, update_command, update_message
from app.core.auth import require_auth
from app.core.config import DEFAULT_ADMIN_USERNAME, DEFAULT_WAHA_DASHBOARD_URL, TIMEZONE, WAHA_SESSION, WAHA_WEBHOOK_URL
from app.dashboard.api import gemini_key
from app.dashboard.api.owner_sticker import describe_owner_sticker
from app.dashboard.api.settings_table import SETTINGS, TEXT_NAMES, read_setting, text_to_save
from app.dashboard.api.video_logins import describe_video_logins
from app.database import get_setting, set_setting, set_settings
from app.features.transcription.keys import get_key_pool
from app.features.transcription.limits import get_rate_limiter

router = APIRouter(tags=["settings"])
logged_in = [Depends(require_auth)]

# Every field may be left out: only the fields that were sent are changed.
SettingsUpdate = create_model(
    "SettingsUpdate",
    __base__=BaseModel,
    **{name: (Optional[type(setting.usual)], None) for name, setting in SETTINGS.items()},
    **{name: (Optional[str], None) for name in (*TEXT_NAMES, "gemini_api_key", "transcribe_command_trigger")},
)


@router.get("/api/settings", dependencies=logged_in)
def get_all_settings() -> Dict[str, Any]:
    return {
        **{name: read_setting(name) for name in SETTINGS},
        **{name: get_bot_message_text(name) or BOT_MESSAGES_REGISTRY[key].default_text for name, key in TEXT_NAMES.items()},
        "transcribe_command_trigger": get_command_triggers("voice_transcribe")[0],
        **gemini_key.describe(),
        **describe_owner_sticker(),
        **describe_video_logins(),
        "admin_username": get_setting("admin_username", DEFAULT_ADMIN_USERNAME),
        "transcription_stats": get_rate_limiter().get_stats(),
        "gemini_key_pool": get_key_pool().get_pool_status(),
        "waha_dashboard_url": DEFAULT_WAHA_DASHBOARD_URL,
        "webhook_url": WAHA_WEBHOOK_URL,
        "timezone": str(TIMEZONE),
    }


@router.post("/api/settings", dependencies=logged_in)
async def update_settings(update: SettingsUpdate) -> Dict[str, Any]:
    """Checks everything first: a refused value saves nothing at all."""
    changes = update.model_dump(exclude_none=True)
    try:
        ready = {SETTINGS[n].saved_as or n: text_to_save(n, v) for n, v in changes.items() if n in SETTINGS}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    set_settings(ready)

    for name in changes.keys() & TEXT_NAMES.keys():
        update_message(name, text=changes[name].strip() or BOT_MESSAGES_REGISTRY[TEXT_NAMES[name]].default_text)
    word, words = changes.get("transcribe_command_trigger", "").strip(), get_command_triggers("voice_transcribe")
    if word not in ("", words[0]):  # the page shows only the first word of the command
        update_command("voice_transcribe", triggers=[word, *words[1:]])
    if "gemini_api_key" in changes:
        gemini_key.save(changes["gemini_api_key"])
    if "admin_phone_number" in changes:
        await whatsapp.get_admin_identity(force_refresh=True)
    if "gemini_max_rpm" in changes:
        get_rate_limiter().update_rpm(changes["gemini_max_rpm"])
    # In a thread, because it also asks the YouTube browser: messages should not have to wait for that.
    return {"message": "Settings updated", **await asyncio.to_thread(get_all_settings)}


@router.put("/api/settings/custom-responses", dependencies=logged_in)
async def update_custom_responses(update: SettingsUpdate) -> Dict[str, Any]:
    return {**await update_settings(update), "message": "Custom response templates updated successfully"}


def _switch(name: str) -> Dict[str, bool]:
    turned_on = not read_setting(name)
    set_setting(name, "1" if turned_on else "0")
    return {name: turned_on}


@router.post("/api/settings/toggle-bot", dependencies=logged_in)
def toggle_bot():
    return _switch("bot_enabled")


@router.post("/api/settings/toggle-groups", dependencies=logged_in)
def toggle_groups():
    return _switch("reply_in_groups")


@router.get("/api/status")
async def get_status():
    """Is everything running? Works without a login, so it must not show anything private."""
    sessions = await whatsapp.get_sessions()
    return {
        "status": "online",
        "bot_enabled": read_setting("bot_enabled"),
        "waha": {"online": sessions["online"], "status": sessions["status"]},
        "session": WAHA_SESSION,
        "reply_in_groups": read_setting("reply_in_groups"),
    }
