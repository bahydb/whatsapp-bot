"""
REST API endpoints for managing:
1. Built-in (-) commands (triggers, enablement).
2. Error responses & System responses (text templates, individual silence switches).
3. Section-level master silence switches ('error' and 'system').
4. Resetting items to registry defaults.
"""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.core.auth import require_auth
from app.bot_texts import (
    BUILTIN_COMMANDS_REGISTRY,
    BOT_MESSAGES_REGISTRY,
    get_all_bot_messages_config,
    update_message,
    update_command,
    set_section_silence,
    reset_message_or_command,
    normalize_message_key,
    normalize_command_key,
)

router = APIRouter(
    prefix="/api/bot-messages",
    tags=["bot-messages"],
    dependencies=[Depends(require_auth)],
)


class MessageUpdateRequest(BaseModel):
    text: Optional[str] = None
    is_silent: Optional[bool] = None


class SectionSilenceRequest(BaseModel):
    silent: bool


class CommandUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    triggers: Optional[List[str]] = None


@router.get("")
def get_bot_messages_config():
    """
    Returns full configuration:
    - Master silence switches for errors and system responses
    - Built-in commands with current triggers and enablement status
    - Error responses with text templates and silence status
    - System responses with text templates and silence status
    """
    return get_all_bot_messages_config()


@router.put("/messages/{key}")
def api_update_message(key: str, req: MessageUpdateRequest):
    """
    Updates the text template and/or individual silence toggle for a message.
    Dual-writes legacy SQLite keys for backward compatibility.
    """
    canon = normalize_message_key(key)
    if canon not in BOT_MESSAGES_REGISTRY:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Message template '{key}' not found in registry.",
        )

    try:
        updated_item = update_message(canon, text=req.text, is_silent=req.is_silent)
        return {
            "success": True,
            "message": f"Message template '{canon}' updated successfully.",
            "item": updated_item,
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.put("/silence-section/{section}")
def api_silence_section(section: str, req: SectionSilenceRequest):
    """
    Toggles master silence for an entire category section ('error' or 'system').
    When enabled, all messages within that section are suppressed from sending text replies.
    """
    sec = section.strip().lower()
    if sec not in ("error", "system"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid section. Must be 'error' or 'system'.",
        )

    try:
        res = set_section_silence(sec, req.silent)
        return {
            "success": True,
            "section": sec,
            "silent": res,
            "message": f"Master silence for '{sec}' section updated to {res}.",
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.put("/commands/{key}")
def api_update_command(key: str, req: CommandUpdateRequest):
    """
    Updates enablement and/or trigger list for a built-in command.
    Enforces leading '-' on all triggers for group safety.
    """
    canon = normalize_command_key(key)
    if canon not in BUILTIN_COMMANDS_REGISTRY:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Built-in command '{key}' not found in registry.",
        )

    try:
        updated_item = update_command(canon, enabled=req.enabled, triggers=req.triggers)
        return {
            "success": True,
            "message": f"Command '{canon}' updated successfully.",
            "item": updated_item,
        }
    except ValueError as ve:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(ve),
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.post("/reset/{key}")
def api_reset_item(key: str):
    """
    Resets a message template or built-in command back to registry defaults
    by deleting customized keys from SQLite.
    """
    try:
        canon = reset_message_or_command(key)
        return {
            "success": True,
            "message": f"Reset '{canon}' to registry default successfully.",
            "key": canon,
        }
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Item '{key}' not found in bot messages or commands registry.",
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )
