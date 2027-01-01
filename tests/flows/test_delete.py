"""Whole-message tests for message deletion: -delete, -del, -احذفها."""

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


@pytest.mark.parametrize("trigger", ["-delete", "-del", "-احذفها", "-DELETE", "-إحذفها"])
def test_member_can_delete_bot_message_with_any_trigger(bot, trigger):
    bot.send(trigger, sender=MEMBER, chat=GROUP, reply_to=BOT)
    assert len(bot.deleted_messages()) == 2  # bot's message + command message
    assert bot.whatsapp.sent == []


@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND, GROUP_ADMIN, MEMBER])
def test_anyone_not_banned_can_delete_bot_message(bot, sender):
    bot.send("-delete", sender=sender, chat=GROUP, reply_to=BOT)
    assert len(bot.deleted_messages()) == 2
    assert bot.whatsapp.sent == []


def test_banned_user_cannot_delete_bot_or_member_message(bot):
    bot.ban(BANNED)
    bot.send("-delete", sender=BANNED, chat=GROUP, reply_to=BOT)
    bot.send("-احذفها", sender=BANNED, chat=GROUP, reply_to=OTHER_MEMBER)
    assert bot.deleted_messages() == []
    assert bot.whatsapp.sent == []


def test_deleting_bot_message_when_bot_is_not_group_admin_keeps_command(bot):
    bot.send("-del", sender=MEMBER, chat=GROUP_WITHOUT_ADMIN_BOT, reply_to=BOT)
    deleted = bot.deleted_messages()
    assert len(deleted) == 1
    assert deleted[0].startswith("true_")
    assert bot.whatsapp.sent == []


@pytest.mark.parametrize(
    "sender,use_lid",
    [(OWNER, False), (OWNER, True), (GROUP_ADMIN, False), (GROUP_ADMIN, True)],
)
def test_owner_and_group_admin_can_delete_others_message(bot, sender, use_lid):
    bot.send("-احذفها", sender=sender, chat=GROUP, use_lid=use_lid, reply_to=OTHER_MEMBER)
    assert len(bot.deleted_messages()) == 2
    assert bot.whatsapp.sent == []


@pytest.mark.parametrize("sender", [RIGHT_HAND, MEMBER])
def test_right_hand_and_member_cannot_delete_others_message(bot, sender):
    bot.send("-delete", sender=sender, chat=GROUP, reply_to=OTHER_MEMBER)
    assert bot.deleted_messages() == []
    assert bot.whatsapp.sent == []


@pytest.mark.parametrize("sender", [OWNER, GROUP_ADMIN])
def test_authorized_caller_gets_error_when_bot_is_not_group_admin(bot, sender):
    replies = bot.say("-delete", sender=sender, chat=GROUP_WITHOUT_ADMIN_BOT, reply_to=OTHER_MEMBER)
    assert replies == ["the bot is not an admin"]
    assert bot.deleted_messages() == []


@pytest.mark.parametrize("sender", [RIGHT_HAND, MEMBER])
def test_unauthorized_caller_is_ignored_when_bot_is_not_group_admin(bot, sender):
    replies = bot.say("-احذفها", sender=sender, chat=GROUP_WITHOUT_ADMIN_BOT, reply_to=OTHER_MEMBER)
    assert replies == []
    assert bot.deleted_messages() == []


@pytest.mark.parametrize("trigger", ["delete", "del", "احذفها", "-delete", "-احذفها"])
def test_private_chat_deletes_only_bot_message_with_or_without_dash(bot, trigger):
    bot.send(trigger, sender=MEMBER, chat=DM, reply_to=BOT)
    deleted = bot.deleted_messages()
    assert len(deleted) == 1
    assert deleted[0].startswith("true_")
    assert bot.whatsapp.sent == []


def test_private_chat_cannot_delete_non_bot_message(bot):
    bot.send("delete", sender=OWNER, chat=DM, reply_to=MEMBER)
    assert bot.deleted_messages() == []
    assert bot.whatsapp.sent == []


@pytest.mark.parametrize("text", ["delete", "del", "احذفها"])
def test_group_requires_leading_dash(bot, text):
    bot.send(text, sender=OWNER, chat=GROUP, reply_to=BOT)
    assert bot.deleted_messages() == []
    assert bot.whatsapp.sent == []


def test_wrong_usage_does_nothing(bot):
    # No reply target
    bot.send("-delete", sender=OWNER, chat=GROUP)
    bot.send("-احذفها", sender=MEMBER, chat=DM)
    # Extra text after trigger
    bot.send("-del please", sender=OWNER, chat=GROUP, reply_to=BOT)
    # Sent as caption on a photo instead of plain text
    bot.send("-delete", sender=OWNER, chat=GROUP, reply_to=BOT, media=b"fake-image-bytes")
    assert bot.deleted_messages() == []
    assert bot.whatsapp.sent == []


def test_member_cannot_delete_others_message_when_disappearing_mode_is_by_bot(bot):
    # disappearingModeInitiatedByMe is about chat settings, not who sent the quoted message.
    event = bot.message("-delete", sender=MEMBER, chat=GROUP, reply_to=OTHER_MEMBER)
    data = event["payload"]["_data"]
    data["quotedMsg"].pop("id", None)
    data["disappearingModeInitiatedByMe"] = True

    bot.play(event)

    assert bot.deleted_messages() == []
    assert bot.whatsapp.sent == []


def test_member_can_still_delete_bot_message_with_short_quoted_id(bot):
    event = bot.message("-delete", sender=MEMBER, chat=GROUP, reply_to=BOT)
    event["payload"]["_data"]["quotedMsg"].pop("id", None)

    bot.play(event)

    deleted = bot.deleted_messages()
    assert len(deleted) == 2
    assert deleted[0].startswith("true_")
    assert bot.whatsapp.sent == []
