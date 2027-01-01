"""The sticker that the bot sends when somebody tries to kick its owner."""

import asyncio
import base64
from typing import Any, Dict

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.core.auth import require_auth
from app.core.config import ASSETS_DIR
from app.dashboard.api.settings_table import read_setting
from app.database import db_session, get_setting, set_setting
from app.features.stickers.media_info import is_animated_webp
from app.features.stickers.metadata import inject_whatsapp_metadata
from app.features.stickers.photo import make_static_sticker

router = APIRouter(prefix="/api/settings", tags=["owner sticker"], dependencies=[Depends(require_auth)])


class MediaChoice(BaseModel):
    media_id: int


def describe_owner_sticker() -> Dict[str, Any]:
    sticker = (get_setting("owner_protect_sticker", "") or "").strip()
    if sticker and not sticker.startswith("data:"):
        sticker = f"data:image/webp;base64,{sticker}"
    return {"has_owner_protect_sticker": bool(sticker), "owner_protect_sticker_preview": sticker}


async def _save(picture: bytes) -> Dict[str, Any]:
    def make_sticker() -> bytes:
        names = {"pack_name": read_setting("sticker_pack_name"), "author": read_setting("sticker_pack_author")}
        if is_animated_webp(picture):
            return inject_whatsapp_metadata(picture, **names)
        return make_static_sticker(picture, **names)

    try:
        sticker = await asyncio.to_thread(make_sticker)
    except Exception as e:
        raise HTTPException(400, f"Could not make a sticker from this file: {e}") from e
    set_setting("owner_protect_sticker", base64.b64encode(sticker).decode("ascii"))
    return {"message": "Owner protection sticker saved successfully", **describe_owner_sticker()}


@router.post("/owner-protect-sticker")
async def upload_owner_sticker(file: UploadFile = File(...)):
    return await _save(await file.read())


@router.post("/owner-protect-sticker-from-media")
async def choose_owner_sticker_from_media(choice: MediaChoice):
    with db_session() as conn:
        row = conn.execute("SELECT filename FROM media_files WHERE id = ?", (choice.media_id,)).fetchone()
    path = ASSETS_DIR / row["filename"] if row else None
    if not path or not path.exists():
        raise HTTPException(404, "Media item not found")
    return await _save(path.read_bytes())


@router.delete("/owner-protect-sticker")
def delete_owner_sticker():
    set_setting("owner_protect_sticker", "")
    return {"message": "Owner protection sticker cleared", **describe_owner_sticker()}
