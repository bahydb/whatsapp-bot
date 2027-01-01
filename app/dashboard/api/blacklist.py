"""The Blacklist page: people the bot ignores."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth import require_auth
from app.core.phones import normalize_phone
from app.database import add_phone_to_blacklist, list_blacklist, remove_phone_from_blacklist

router = APIRouter(prefix="/api/blacklist", tags=["blacklist"], dependencies=[Depends(require_auth)])

DEFAULT_REASON = "Manual Dashboard Ban"


class BlacklistAdd(BaseModel):
    phone_number: str
    reason: Optional[str] = DEFAULT_REASON


@router.get("")
def get_blacklist():
    return list_blacklist()


@router.post("")
def add_blacklist(item: BlacklistAdd):
    phone = normalize_phone(item.phone_number)
    if len(phone) < 6:
        raise HTTPException(400, "Invalid phone number format")
    add_phone_to_blacklist(phone, item.reason or DEFAULT_REASON)
    return {"message": f"Phone number +{phone} added to blacklist"}


@router.delete("/{blacklist_id}")
def delete_blacklist(blacklist_id: int):
    if not remove_phone_from_blacklist(blacklist_id):
        raise HTTPException(404, "Blacklist entry not found")
    return {"message": "Number removed from blacklist"}
