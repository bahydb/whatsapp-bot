"""Whole-message tests for group join, leave, and participant events."""

import itertools
import os
import sqlite3

from tests.flows.harness import BOT, GROUP_ADMIN, MEMBER, OTHER_MEMBER, OWNER

_GROUP_SEQ = itertools.count(101)
ME = {"id": BOT.jid, "lid": BOT.lid_jid, "pushName": BOT.name}


def fresh_group() -> str:
    return f"120363000000000{next(_GROUP_SEQ)}@g.us"


def play(bot, event: dict) -> list:
    before = len(bot.whatsapp.sent)
    bot.play(event)
    return bot.whatsapp.sent[before:]


def join_event(group_id: str, *, event: str = "group.v2.join", subject: str = "New Group",
               author: str = MEMBER.jid, **extra) -> dict:
    payload = {"group": {"id": group_id, "subject": subject}, "author": author, **extra}
    return {"event": event, "session": "default", "me": ME, "payload": payload}


def participants_event(group_id: str, action: str, targets: list, *,
                       event: str = "group.v2.participants", subject: str = "New Group",
                       author: str = MEMBER.jid) -> dict:
    payload = {
        "group": {"id": group_id, "subject": subject},
        "action": action,
        "participants": targets,
        "author": author,
    }
    return {"event": event, "session": "default", "me": ME, "payload": payload}


def test_bot_added_via_group_v2_join_alerts_owner_with_group_and_adder(bot):
    gid = fresh_group()
    sent = play(bot, join_event(gid, subject="قروب التجربة", author=MEMBER.jid))
    assert len(sent) == 1
    assert sent[0]["body"]["chatId"] == OWNER.jid
    text = sent[0]["body"]["text"]
    assert "قروب التجربة" in text
    assert f"+{MEMBER.phone}" in text


def test_bot_added_by_hidden_lid_and_fallback_when_details_are_missing(bot):
    sent = play(bot, join_event(fresh_group(), subject="Team Chat", author=GROUP_ADMIN.lid_jid))
    assert len(sent) == 1
    assert f"+{GROUP_ADMIN.phone}" in sent[0]["body"]["text"]

    sent_empty = play(bot, join_event(fresh_group(), subject="", author=""))
    assert len(sent_empty) == 1
    assert "مجموعة بدون اسم" in sent_empty[0]["body"]["text"]
    assert "رقم غير محدد / رابط دعوة" in sent_empty[0]["body"]["text"]


def test_bot_added_via_participants_event_matches_jid_and_lid(bot):
    sent_jid = play(bot, participants_event(fresh_group(), "add", [{"id": BOT.jid}]))
    sent_lid = play(bot, participants_event(fresh_group(), "invite", [{"id": BOT.lid_jid}]))
    assert len(sent_jid) == 1 and sent_jid[0]["body"]["chatId"] == OWNER.jid
    assert len(sent_lid) == 1 and sent_lid[0]["body"]["chatId"] == OWNER.jid


def test_duplicate_join_events_for_the_same_group_only_alert_once(bot):
    gid = fresh_group()
    assert len(play(bot, join_event(gid))) == 1
    assert play(bot, join_event(gid)) == []


def test_someone_else_added_or_removed_does_not_alert_or_reset_state(bot):
    gid = fresh_group()
    assert play(bot, participants_event(gid, "add", [{"id": MEMBER.jid}])) == []
    assert play(bot, join_event(gid, event="group.join", recipientIds=[MEMBER.jid])) == []
    assert play(bot, join_event(gid, event="group.v2.join", recipientIds=[OTHER_MEMBER.jid])) == []
    assert play(bot, participants_event(gid, "remove", [{"id": MEMBER.jid}])) == []

    # Once the bot is in the group, another member leaving must not reset the bot's alert state.
    assert len(play(bot, join_event(gid))) == 1
    assert play(bot, join_event(gid, event="group.leave", recipientIds=[MEMBER.jid])) == []
    assert play(bot, participants_event(gid, "remove", [{"id": OTHER_MEMBER.lid_jid}])) == []
    assert play(bot, join_event(gid)) == []


def test_bot_removed_and_readded_triggers_a_new_alert(bot):
    gid = fresh_group()
    assert len(play(bot, join_event(gid))) == 1

    # Removed via group.v2.leave -> no alert, but resets state so re-adding alerts again.
    leave = {"event": "group.v2.leave", "session": "default", "me": ME, "payload": {"group": {"id": gid}}}
    assert play(bot, leave) == []
    assert len(play(bot, join_event(gid))) == 1

    # Removed via group.v2.participants using the bot's LID -> also resets state.
    assert play(bot, participants_event(gid, "remove", [{"id": BOT.lid_jid}])) == []
    assert len(play(bot, join_event(gid))) == 1


def test_custom_template_and_silence_switches_control_the_alert(bot):
    gid = fresh_group()
    bot.set(msg_text_sys_group_alert="Added to {group_name} ({group_id}) by {added_by}")
    sent = play(bot, join_event(gid, subject="Alpha", author=MEMBER.jid))
    assert sent[0]["body"]["text"] == f"Added to Alpha ({gid}) by +{MEMBER.phone}"

    bot.set(msg_silent_sys_group_alert="1")
    assert play(bot, join_event(fresh_group())) == []

    bot.set(msg_silent_sys_group_alert="0", msg_silent_all_system="1")
    assert play(bot, join_event(fresh_group())) == []

    bot.set(msg_silent_all_system="0", bot_enabled="0")
    assert play(bot, join_event(fresh_group())) == []


def test_first_message_in_unknown_group_triggers_safety_net_once(bot):
    gid = fresh_group()
    msg1 = bot.message("hello everyone", sender=MEMBER, chat=gid)
    msg1["payload"]["_data"]["chat"] = {"name": "Unseen Group"}
    sent = play(bot, msg1)
    assert len(sent) == 1
    assert sent[0]["body"]["chatId"] == OWNER.jid
    assert "Unseen Group" in sent[0]["body"]["text"]

    assert play(bot, bot.message("second message", sender=OTHER_MEMBER, chat=gid)) == []


def test_message_removal_notification_for_bot_does_not_fire_join_alert(bot):
    gid = fresh_group()
    event = bot.message("", sender=GROUP_ADMIN, chat=gid)
    event["payload"]["subtype"] = "remove"
    event["payload"]["recipientIds"] = [BOT.jid]
    assert play(bot, event) == []


def test_readd_detected_by_safety_net_message_after_bot_was_removed(bot):
    gid = fresh_group()
    assert len(play(bot, join_event(gid, subject="Rejoined Group"))) == 1
    leave = {"event": "group.v2.leave", "session": "default", "me": ME, "payload": {"group": {"id": gid}}}
    assert play(bot, leave) == []

    # Bot is re-added without a join webhook and receives a message in that group.
    sent = play(bot, bot.message("welcome back", sender=MEMBER, chat=gid))
    assert len(sent) == 1
    assert sent[0]["body"]["chatId"] == OWNER.jid


def test_a_new_number_does_not_report_the_groups_it_is_already_in(bot):
    """Somebody links another phone. Its older groups are not news, but being added to a group always is."""
    bot.set(groups_read_for="15559990000")  # the number before
    older_group = fresh_group()
    assert bot.send("hello", chat=older_group) == []
    assert len(play(bot, join_event(fresh_group()))) == 1

    bot.set(groups_read_for=BOT.phone)  # the older groups were read, see app/startup.py
    assert len(bot.send("hello", chat=older_group)) == 1


def number_is_ready(bot):
    """The groups this number was already in have been read, so an unknown group is a new one."""
    bot.set(groups_read_for=BOT.phone)


def test_news_about_others_does_not_hide_a_group_we_were_never_told_about(bot):
    """The bot was added while it was switched off, and the first thing it sees there is another member joining."""
    number_is_ready(bot)
    gid = fresh_group()
    assert play(bot, participants_event(gid, "add", [{"id": OTHER_MEMBER.jid}])) == []
    assert play(bot, {"event": "group.v2.update", "session": "default", "me": ME, "payload": {"group": {"id": gid, "subject": "x"}}}) == []
    alerts = bot.send("hello", sender=MEMBER, chat=gid)
    assert [m["body"]["chatId"] for m in alerts] == [OWNER.jid]
    assert bot.send("hello again", sender=MEMBER, chat=gid) == []


def test_a_group_left_while_another_worker_was_looking_is_new_again(bot):
    number_is_ready(bot)
    gid = fresh_group()
    assert len(bot.send("hello", sender=MEMBER, chat=gid)) == 1
    assert bot.send("hello", sender=MEMBER, chat=gid) == []
    with sqlite3.connect(os.environ["BOT_DB_PATH"]) as another_worker:
        another_worker.execute("UPDATE group_alerts SET status = 'left' WHERE group_id = ?", (gid,))
    another_worker.close()
    assert len(bot.send("hello", sender=MEMBER, chat=gid)) == 1
