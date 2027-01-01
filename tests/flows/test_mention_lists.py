"""Whole-message tests for per-group custom mention lists (-add / -remove / -delete / -<name>).

The bot owner and right hands manage named lists inside a group. Any member can
then type "-<name>" to mention everyone saved in that list.
"""

import pytest

from tests.flows.harness import (
    BANNED, DM, GROUP, GROUP_ADMIN, GROUP_WITHOUT_ADMIN_BOT, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND, as_json,
)


def add_list(bot, name, people=(MEMBER,), sender=OWNER, **kwargs):
    tags = " ".join("@" + p.phone for p in people)
    return bot.send(f"-add {tags} {name}", sender=sender, mentions=people, **kwargs)


def text_of(sent):
    return sent[0]["body"]["text"]


def test_owner_creates_list_and_any_member_can_trigger_it(bot):
    reply = add_list(bot, "team")
    assert "تم إنشاء قائمة المنشن" in text_of(reply)
    sent = bot.send("-team", sender=MEMBER)
    assert len(sent) == 1
    body = sent[0]["body"]
    assert body["chatId"] == GROUP
    assert "@" + MEMBER.phone in body["text"]
    assert MEMBER.jid in body["mentions"]
    assert body["reply_to"].startswith("false_" + GROUP)


def test_list_tags_every_saved_member_and_works_for_other_senders(bot):
    add_list(bot, "team", people=(MEMBER, OTHER_MEMBER))
    for sender in (OTHER_MEMBER, RIGHT_HAND):
        body = bot.send("-team", sender=sender)[0]["body"]
        assert "@" + MEMBER.phone in body["text"] and "@" + OTHER_MEMBER.phone in body["text"]
        assert body["mentions"] == [MEMBER.jid, OTHER_MEMBER.jid]


def test_right_hand_can_create_and_delete_lists(bot):
    assert "تم إنشاء قائمة المنشن" in text_of(add_list(bot, "team", sender=RIGHT_HAND))
    assert "تم حذف قائمة المنشن" in text_of(bot.send("-delete team", sender=RIGHT_HAND))
    assert bot.send("-team", sender=MEMBER) == []


@pytest.mark.parametrize("sender", [MEMBER, BANNED])
def test_regular_member_and_banned_cannot_manage_lists(bot, sender):
    bot.ban(BANNED)
    assert add_list(bot, "team", sender=sender) == []
    add_list(bot, "team")
    assert bot.send("-delete team", sender=sender) == []
    assert bot.send(f"-remove @{MEMBER.phone} team", sender=sender, mentions=(MEMBER,)) == []
    assert bot.send("-team", sender=OWNER) != []


def test_group_admin_cannot_manage_lists(bot):
    """Only the bot's owner and right hands may. The dashboard says the same."""
    assert add_list(bot, "team", sender=GROUP_ADMIN) == []


def test_banned_member_cannot_trigger_a_list(bot):
    add_list(bot, "team")
    bot.ban(BANNED)
    assert bot.send("-team", sender=BANNED) == []


def test_add_with_incomplete_input_shows_format_help(bot):
    assert "صيغة الأمر غير مكتملة" in text_of(bot.send("-add team", sender=OWNER))
    assert "صيغة الأمر غير مكتملة" in text_of(
        bot.send("-add @x", sender=OWNER, mentions=(MEMBER,)))
    assert bot.send("-team", sender=MEMBER) == []


def test_add_is_ignored_in_private_chat(bot):
    assert bot.send(f"-add @{MEMBER.phone} team", sender=OWNER, chat=DM, mentions=(MEMBER,)) == []


def test_adding_members_to_existing_list_appends_and_reports_total(bot):
    add_list(bot, "team", people=(MEMBER,))
    reply = add_list(bot, "team", people=(OTHER_MEMBER,))
    assert "تم تحديث قائمة المنشن" in text_of(reply) and "2" in text_of(reply)
    sent = bot.send("-team", sender=MEMBER)
    assert MEMBER.jid in sent[0]["body"]["mentions"] and OTHER_MEMBER.jid in sent[0]["body"]["mentions"]


def test_same_member_added_twice_is_not_duplicated(bot):
    add_list(bot, "team", people=(MEMBER,))
    assert "الإجمالي: 1" in text_of(add_list(bot, "team", people=(MEMBER,)))
    assert bot.send("-team", sender=OTHER_MEMBER)[0]["body"]["mentions"] == [MEMBER.jid]


def test_add_works_with_typed_phone_mention_in_text(bot):
    reply = bot.send(f"-add @{MEMBER.phone} team", sender=OWNER)
    assert "تم إنشاء قائمة المنشن" in text_of(reply)
    assert "@" + MEMBER.phone in bot.send("-team", sender=MEMBER)[0]["body"]["text"]


def test_lid_mention_is_resolved_to_the_phone_number(bot):
    event = bot.message(f"-add @{MEMBER.lid} team", sender=OWNER)
    event["payload"]["_data"]["mentionedJidList"] = [MEMBER.lid_jid]
    bot.play(event)
    body = bot.send("-team", sender=OTHER_MEMBER)[0]["body"]
    assert "@" + MEMBER.phone in body["text"]
    assert f"{MEMBER.phone}@c.us" in body["mentions"]


def test_trigger_replies_to_the_quoted_message_when_replying(bot):
    add_list(bot, "team")
    sent = bot.send("-team", sender=MEMBER, reply_to=OTHER_MEMBER)
    assert len(sent) == 1 and "3AOLD" in sent[0]["body"]["reply_to"]
    assert MEMBER.jid in sent[0]["body"]["mentions"]


def test_trigger_needs_a_dash_and_stays_inside_its_own_group(bot):
    add_list(bot, "team", people=(MEMBER,))
    assert bot.send("team", sender=MEMBER) == []
    assert bot.send("-team", sender=MEMBER, chat=GROUP_WITHOUT_ADMIN_BOT) == []
    assert bot.send("-team", sender=MEMBER, chat=DM) == []


def test_arabic_list_name_and_spelling_variants(bot):
    assert "تم إنشاء قائمة المنشن" in text_of(add_list(bot, "الفريق الأول", people=(MEMBER,)))
    sent = bot.send("-الفريق الاول", sender=OTHER_MEMBER)
    assert MEMBER.jid in sent[0]["body"]["mentions"]
    assert bot.send("-الفريق الاول", sender=OTHER_MEMBER, chat=GROUP_WITHOUT_ADMIN_BOT) == []


def test_delete_removes_the_list_for_everyone(bot):
    add_list(bot, "team")
    assert "تم حذف قائمة المنشن" in text_of(bot.send("-delete team", sender=OWNER))
    assert bot.send("-team", sender=MEMBER) == []
    assert "لا توجد قائمة منشن" in text_of(bot.send("-delete team", sender=OWNER))


def test_delete_without_name_or_unknown_name_answers_clearly(bot):
    bot.set(cmd_enabled_delete_message="0")
    assert "يرجى تحديد اسم القائمة" in text_of(bot.send("-delete", sender=OWNER))
    assert "لا توجد قائمة منشن" in text_of(bot.send("-delete ghosts", sender=OWNER))


def test_remove_one_member_keeps_the_others(bot):
    add_list(bot, "team", people=(MEMBER, OTHER_MEMBER))
    reply = bot.send(f"-remove @{MEMBER.phone} team", sender=OWNER, mentions=(MEMBER,))
    assert "تمت إزالة 1 عضو" in text_of(reply) and "المتبقي: 1" in text_of(reply)
    mentions = bot.send("-team", sender=MEMBER)[0]["body"]["mentions"]
    assert mentions == [OTHER_MEMBER.jid]


def test_removing_the_last_member_deletes_the_list(bot):
    add_list(bot, "team", people=(MEMBER,))
    reply = bot.send(f"-remove @{MEMBER.phone} team", sender=OWNER, mentions=(MEMBER,))
    assert "تم حذف القائمة تلقائياً" in text_of(reply)
    assert bot.send("-team", sender=MEMBER) == []


def test_remove_errors_for_stranger_or_unknown_list_or_missing_target(bot):
    add_list(bot, "team", people=(MEMBER,))
    reply = bot.send(f"-remove @{OTHER_MEMBER.phone} team", sender=OWNER, mentions=(OTHER_MEMBER,))
    assert "العضو المحدد غير موجود" in text_of(reply)
    reply = bot.send(f"-remove @{MEMBER.phone} ghosts", sender=OWNER, mentions=(MEMBER,))
    assert "لا توجد قائمة منشن" in text_of(reply)
    assert "صيغة الأمر غير مكتملة" in text_of(bot.send("-remove team", sender=OWNER))


@pytest.mark.parametrize("name", ["help", "ping", "delete", "المساعدة", "summarize"])
def test_names_of_builtin_commands_are_reserved(bot, name):
    assert "محجوز لأمر آخر" in text_of(add_list(bot, name))


def test_names_of_active_custom_commands_are_reserved(bot):
    bot.add_command(triggers="secret", response_text="the custom answer")
    assert "محجوز لأمر آخر" in text_of(add_list(bot, "secret"))
    assert bot.say("-secret", sender=MEMBER) == ["the custom answer"]


@pytest.mark.parametrize("name", ["kick", "del", "everyone", "all", "download", "sticker", "transcribe"])
def test_every_builtin_trigger_name_is_reserved(bot, name):
    assert "محجوز لأمر آخر" in text_of(add_list(bot, name))


def test_list_name_matching_changed_builtin_trigger_is_reserved(bot):
    bot.set(cmd_triggers_summarize=as_json(["-brief"]))
    reply = bot.say(f"-add @{MEMBER.phone} brief", sender=OWNER, mentions=(MEMBER,))
    assert len(reply) == 1 and "محجوز لأمر آخر" in reply[0]

    # Even if the list were not created, -brief must not tag MEMBER as a mention list would.
    sent = bot.send("-brief", sender=MEMBER)
    assert all(MEMBER.jid not in (m["body"].get("mentions") or []) for m in sent)
