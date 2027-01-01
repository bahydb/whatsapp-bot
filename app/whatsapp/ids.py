"""
Who is behind a WhatsApp id?

WhatsApp writes the same person in different ways: a phone id ("966500000000@c.us") or a hidden
id called LID ("100000000000001@lid"). This file remembers which LID belongs to which phone.
"""

import asyncio
import logging
import os
import time
from typing import Any, Dict, Iterable, Optional, Set, Tuple

from app import whatsapp
from app.core.config import WAHA_SESSION
from app.core.phones import LONGEST_PHONE, digits_of, normalize_phone, phones_match
from app.database import get_hidden_ids, save_hidden_ids
from app.whatsapp.client import api_url, get_headers

logger = logging.getLogger("whatsapp")

RETRY_UNKNOWN_LID_SECONDS = 300


def _load_known_lids() -> Tuple[Dict[str, str], Dict[str, str]]:
    """Reads pairs that are known from the start: SEED_LID_MAP="lid1:phone1,lid2:phone2"."""
    lid_to_phone = {}
    for pair in os.getenv("SEED_LID_MAP", "").split(","):
        lid, colon, phone = pair.partition(":")
        if colon and digits_of(lid) and normalize_phone(phone):
            lid_to_phone[digits_of(lid)] = normalize_phone(phone)
    return lid_to_phone, {phone: lid for lid, phone in lid_to_phone.items()}


LID_CACHE, PHONE_TO_LID_CACHE = _load_known_lids()
FAILED_LID_CACHE: Dict[str, float] = {}  # LIDs nobody knows, and when we asked


def update_lid_cache(lid: str, phone: str) -> None:
    """Remembers that this LID and this phone are the same person."""
    lid, phone = digits_of(lid), normalize_phone(phone)
    if lid and phone:
        LID_CACHE[lid] = phone
        PHONE_TO_LID_CACHE[phone] = lid


def id_text(value: Any) -> str:
    """Returns an id as text. WhatsApp sometimes sends it in parts: {"user": "9665...", "server": "c.us"}."""
    if isinstance(value, dict):
        user = value.get("user")
        return str(value.get("_serialized") or (f"{user}@{value.get('server') or 'c.us'}" if user else ""))
    return str(value or "").strip()


def id_variants(jid: str) -> Set[str]:
    """Returns every way this person may be written: number, phone id, LID... Two people are the same
    when their sets have something in common."""
    raw = str(jid or "").strip()
    digits = digits_of(raw)
    phone = normalize_phone(digits)
    if not phone:
        return {raw} if raw else set()
    variants = {raw, digits, f"{digits}@c.us", f"{digits}@lid", phone, f"{phone}@c.us"}
    if digits in LID_CACHE:
        variants |= {LID_CACHE[digits], f"{LID_CACHE[digits]}@c.us"}
    if phone in PHONE_TO_LID_CACHE:
        variants |= {PHONE_TO_LID_CACHE[phone], f"{PHONE_TO_LID_CACHE[phone]}@lid"}
    return variants


def belongs_to(jid: Any, person: Optional[Dict[str, Any]]) -> bool:
    """Is this the id of `person`? A person is a dictionary with one or more of: id, phone, lid."""
    jid = id_text(jid)
    if not jid or "@g.us" in jid or not isinstance(person, dict):
        return False
    known = set().union(*(id_variants(id_text(person.get(name))) for name in ("id", "phone", "lid")))
    return bool(id_variants(jid) & known) or ("@lid" not in jid and phones_match(jid, person.get("phone")))


async def _ask_for_phone(path: str, *fields: str) -> str:
    """Asks WAHA one question about a LID and reads the phone number from the answer."""
    try:
        resp = await whatsapp.get_http_client().get(api_url(path), headers=get_headers(), timeout=1.2)
        if resp.status_code == 200:
            data = resp.json()
            answer = next((id_text(data[f]) for f in fields if data.get(f)), "")
            return "" if "@lid" in answer else normalize_phone(answer)
    except Exception as e:
        logger.debug("No phone number from %s: %s", path, e)
    return ""


async def resolve_lid_to_phone(lid: str, session_name: str = WAHA_SESSION) -> Optional[str]:
    """Returns the phone number behind a LID, or None. Unknown ones are asked again after 5 minutes."""
    lid = digits_of(lid)
    if not lid:
        return None
    known = LID_CACHE.get(lid) or get_hidden_ids().get(lid)  # the second one: another worker has asked already
    if known:
        update_lid_cache(lid, known)
        return known
    if time.time() - FAILED_LID_CACHE.get(lid, 0) < RETRY_UNKNOWN_LID_SECONDS:
        return None

    phone = await _ask_for_phone(f"{session_name}/lids/{lid}", "pn", "phone")
    phone = phone or await _ask_for_phone(f"{session_name}/contacts/{lid}@lid", "id")
    if phone:
        update_lid_cache(lid, phone)
        save_hidden_ids({lid: phone})  # the blacklist and the list of right hands need it, too
        return phone
    FAILED_LID_CACHE[lid] = time.time()
    return None


async def resolve_lids_to_phones(lids: Iterable[str], session_name: str = WAHA_SESSION) -> Dict[str, Optional[str]]:
    """The same for many people at once: asks at most 10 questions at the same time."""
    lids, gate = list(dict.fromkeys(lids)), asyncio.Semaphore(10)

    async def ask(lid: str) -> Optional[str]:
        async with gate:
            return await whatsapp.resolve_lid_to_phone(lid, session_name)

    return dict(zip(lids, await asyncio.gather(*map(ask, lids))))


def load_hidden_ids() -> None:
    """Every worker calls this to learn what the leader has found out (see prime_contact_cache)."""
    for lid, phone in get_hidden_ids().items():
        update_lid_cache(lid, phone)


async def prime_contact_cache(session_name: str = WAHA_SESSION) -> None:
    """
    Learns all LIDs at once from the contact list, so messages need fewer questions.
    The list is long, so only the leader asks for it and saves the result for the other workers.
    """
    try:
        resp = await whatsapp.get_http_client().get(
            api_url(f"contacts/all?session={session_name}"), headers=get_headers(), timeout=8.0
        )
        contacts = resp.json() if resp.status_code == 200 else []
        for contact in contacts if isinstance(contacts, list) else []:
            # For these contacts "id" is the phone and "number" is the LID (or the phone again).
            contact_id, number = id_text(contact.get("id")), digits_of(contact.get("number"))
            if "@lid" in contact_id:
                contact_id, number = number, digits_of(contact_id)
            if "@g.us" not in contact_id and number != digits_of(contact_id):
                update_lid_cache(number, contact_id)
        save_hidden_ids(LID_CACHE)
        logger.info("Contact list read: %d ids known.", len(LID_CACHE))
    except Exception as e:
        logger.warning("Could not read the contact list: %s", e)


def looks_like_lid(raw: str) -> bool:
    """A LID is marked with "@lid", or is a number that is too long for a phone."""
    return "@lid" in raw or len(digits_of(raw)) > LONGEST_PHONE
