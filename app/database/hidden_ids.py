"""Which hidden WhatsApp id (LID) belongs to which phone number. Shared by all workers of the bot."""

from typing import Dict, List

from app.core.phones import normalize_phone
from app.database.core import db_session, remember


@remember
def get_hidden_ids() -> Dict[str, str]:
    """Returns {hidden id: phone number}."""
    with db_session() as conn:
        return {row["lid"]: row["phone"] for row in conn.execute("SELECT lid, phone FROM hidden_ids")}


def phone_behind(number: str) -> str:
    """Returns the phone number of a person. A hidden id stays as it is while nobody knows the number behind it."""
    number = normalize_phone(number)
    return get_hidden_ids().get(number, number)


def with_phones(numbers: List[str]) -> List[str]:
    """Adds the phone numbers behind the hidden ids in this list, as far as we know them."""
    return list(dict.fromkeys([*numbers, *map(phone_behind, numbers)]))


def save_hidden_ids(phones: Dict[str, str]) -> None:
    """Saves the pairs that are new or have changed."""
    known = get_hidden_ids()
    new = [(lid, phone) for lid, phone in phones.items() if known.get(lid) != phone]
    if new:
        with db_session() as conn:
            conn.executemany("INSERT OR REPLACE INTO hidden_ids (lid, phone) VALUES (?, ?)", new)
