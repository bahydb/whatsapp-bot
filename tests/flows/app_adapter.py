"""The only file here that knows where things live inside `app/`. If code moves, change it here and nowhere else."""

from app.database import seed_known_groups
from app.messages import router
from app.whatsapp import client as whatsapp_client
from app.whatsapp import groups, identity, ids

handle_event = router.process_incoming_message


def use_whatsapp(client) -> None:
    """Every request to WhatsApp goes to this client from now on."""
    whatsapp_client._http_client = client


def forget_everything() -> None:
    """Empties what the bot remembers between messages (who is who)."""
    for memory in (
        ids.LID_CACHE, ids.PHONE_TO_LID_CACHE, ids.FAILED_LID_CACHE,
        identity.ADMIN_IDENTITY_CACHE, identity.BOT_IDENTITY_CACHE,
    ):
        memory.clear()
    groups._GROUPS_CACHE.update(timestamp=0.0, group_participants={}, group_names={})


def know_groups(group_ids: list) -> None:
    seed_known_groups([(group_id, "") for group_id in group_ids])
