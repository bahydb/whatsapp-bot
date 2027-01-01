"""
Everything the bot remembers, in one SQLite file (bot_database.db).

- core.py           opens the database; keeps answers in memory until something changes
- create.py         creates the tables on the first start (defaults.py: the usual settings)
- settings.py       settings, name -> text
- commands.py       the custom commands that are switched on
- blacklist.py      people the bot ignores
- right_hand.py     assistants of the owner
- alerts.py         groups the bot is in
- hidden_ids.py     which hidden WhatsApp id belongs to which phone number
- mention_lists.py  the mention lists of every group
- passwords.py      saving a password so that nobody can read it
- backup.py         a copy of the database for every day
"""

from app.database.alerts import (
    claim_group_alert,
    is_group_alerted,
    normalize_group_jid,
    record_group_leave,
    seed_known_groups,
)
from app.database.backup import back_up_database
from app.database.blacklist import (
    add_phone_to_blacklist,
    is_phone_blacklisted,
    list_blacklist,
    remove_phone_from_blacklist,
    remove_phone_from_blacklist_by_number,
)
from app.database.commands import get_active_commands
from app.database.core import DB_PATH, db_session, get_db, remember
from app.database.create import init_db
from app.database.defaults import DEFAULT_HIJAZI_STARTER_VOCAB
from app.database.hidden_ids import get_hidden_ids, save_hidden_ids
from app.database.mention_lists import (
    delete_group_mention_list,
    get_group_mention_list,
    remove_members_from_group_mention_list,
    upsert_group_mention_list,
)
from app.database.passwords import hash_password, verify_password
from app.database.right_hand import (
    add_right_hand_number,
    get_right_hand_numbers_list,
    is_phone_right_hand,
    remove_right_hand_number,
)
from app.database.settings import delete_setting, get_setting, set_setting, set_settings

__all__ = [
    "DB_PATH",
    "DEFAULT_HIJAZI_STARTER_VOCAB",
    "add_phone_to_blacklist",
    "add_right_hand_number",
    "back_up_database",
    "claim_group_alert",
    "db_session",
    "delete_group_mention_list",
    "delete_setting",
    "get_active_commands",
    "get_db",
    "get_group_mention_list",
    "get_hidden_ids",
    "get_right_hand_numbers_list",
    "get_setting",
    "hash_password",
    "init_db",
    "is_group_alerted",
    "is_phone_blacklisted",
    "is_phone_right_hand",
    "list_blacklist",
    "normalize_group_jid",
    "record_group_leave",
    "remember",
    "remove_members_from_group_mention_list",
    "remove_phone_from_blacklist",
    "remove_phone_from_blacklist_by_number",
    "remove_right_hand_number",
    "save_hidden_ids",
    "seed_known_groups",
    "set_setting",
    "set_settings",
    "upsert_group_mention_list",
    "verify_password",
]
