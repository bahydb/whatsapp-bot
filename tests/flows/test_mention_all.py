"""Whole-message tests for mention-all (-all, -everyone, -منشن الكل).

In groups, authorized users can tag every group member (except the bot) with an
optional announcement. By default only the owner, right hands, and the bot itself
may use it; turning on `mention_all_allow_all_members` opens it to regular members.
"""

import pytest

from tests.flows.harness import (
    BANNED,
    BOT,
    DM,
    GROUP,
    GROUP_ADMIN,
    GROUP_WITHOUT_ADMIN_BOT,
    MEMBER,
    OTHER_MEMBER,
    OWNER,
    RIGHT_HAND,
)

GROUP_MEMBERS = (OWNER, RIGHT_HAND, GROUP_ADMIN, MEMBER, OTHER_MEMBER)


@pytest.mark.parametrize(
    "trigger",
    ["-all", "-ALL", "-everyone", "-mention all", "-منشن الكل", "-منشن_الكل", "-منشن للكل"],
)
def test_english_and_arabic_triggers_mention_every_member_except_bot(bot, trigger):
    sent = bot.send(trigger, sender=OWNER)
    assert len(sent) == 1
    body = sent[0]["body"]
    assert body["chatId"] == GROUP
    assert body["reply_to"].startswith("false_" + GROUP)
    assert body["text"].startswith("📢 *@all*")
    for person in GROUP_MEMBERS:
        assert f"@{person.phone}" in body["text"]
        assert person.jid in body["mentions"]
    assert f"@{BOT.phone}" not in body["text"]
    assert BOT.jid not in body["mentions"]


@pytest.mark.parametrize(
    "message,expected_note",
    [
        ("-all meeting at 5", "meeting at 5"),
        ("-everyone: please check pinned", "please check pinned"),
        ("-منشن الكل: اجتماع الآن", "اجتماع الآن"),
        ("-منشن_الكل، تذكير مهم", "تذكير مهم"),
        ("-all\nline two", "line two"),
    ],
)
def test_optional_announcement_is_included_with_all_mentions(bot, message, expected_note):
    sent = bot.send(message, sender=OWNER)
    assert len(sent) == 1
    text = sent[0]["body"]["text"]
    assert expected_note in text
    for person in GROUP_MEMBERS:
        assert f"@{person.phone}" in text


def test_replying_to_a_message_quotes_that_older_message(bot):
    sent = bot.send("-all read this", sender=OWNER, reply_to=MEMBER, reply_text="important news")
    assert len(sent) == 1
    assert "3AOLD" in sent[0]["body"]["reply_to"]
    assert "read this" in sent[0]["body"]["text"]


@pytest.mark.parametrize(
    "sender,use_lid",
    [
        (OWNER, False),
        (OWNER, True),
        (RIGHT_HAND, False),
        (RIGHT_HAND, True),
        (BOT, False),
    ],
)
def test_owner_right_hand_and_bot_can_use_mention_all(bot, sender, use_lid):
    sent = bot.send("-all", sender=sender, use_lid=use_lid)
    assert len(sent) == 1
    assert len(sent[0]["body"]["mentions"]) == len(GROUP_MEMBERS)


@pytest.mark.parametrize("sender", [GROUP_ADMIN, MEMBER, BANNED])
def test_group_admin_member_and_banned_cannot_use_mention_all_by_default(bot, sender):
    bot.ban(BANNED)
    assert bot.send("-all", sender=sender) == []
    assert bot.send("-منشن الكل", sender=sender) == []


def test_allow_all_members_setting_opens_mention_all_except_for_banned(bot):
    bot.set(mention_all_allow_all_members="1")
    bot.ban(BANNED)
    bot.ban(OWNER)
    assert len(bot.send("-all", sender=MEMBER)) == 1
    assert len(bot.send("-منشن الكل", sender=GROUP_ADMIN)) == 1
    assert len(bot.send("-all", sender=OWNER)) == 1
    assert bot.send("-all", sender=BANNED) == []


def test_mention_all_works_when_bot_is_not_group_admin(bot):
    sent = bot.send("-everyone", sender=OWNER, chat=GROUP_WITHOUT_ADMIN_BOT)
    assert len(sent) == 1
    assert sent[0]["body"]["chatId"] == GROUP_WITHOUT_ADMIN_BOT
    assert len(sent[0]["body"]["mentions"]) == len(GROUP_MEMBERS)


@pytest.mark.parametrize(
    "text,chat",
    [
        ("-all", DM),
        ("-everyone", DM),
        ("-منشن الكل", DM),
        ("all", GROUP),
        ("everyone", GROUP),
        ("منشن الكل", GROUP),
        ("-alligator", GROUP),
        ("-everyoneelse", GROUP),
    ],
)
def test_wrong_place_missing_dash_or_partial_word_does_nothing(bot, text, chat):
    assert bot.send(text, sender=OWNER, chat=chat) == []


def test_bot_disabled_stops_mention_all(bot):
    bot.set(bot_enabled="0")
    assert bot.send("-all", sender=OWNER) == []


def test_disabling_mention_all_in_dashboard_stops_it(bot):
    bot.set(cmd_enabled_mention_all="0")
    assert bot.send("-all", sender=OWNER) == []
