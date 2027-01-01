"""Whole-message tests for kicking members: -kick and -اطرد."""

import base64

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

TARGET_PHONE = OTHER_MEMBER.phone
TARGET_JID = OTHER_MEMBER.jid


@pytest.mark.parametrize("trigger", ["-kick", "-اطرد", "-أطرد", "-KICK"])
@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND, GROUP_ADMIN])
def test_authorized_people_can_kick_by_mention_with_any_trigger(bot, sender, trigger):
    replies = bot.say(trigger, sender=sender, mentions=(OTHER_MEMBER,))
    assert bot.removed_members() == [TARGET_JID]
    assert replies == [f"@{TARGET_PHONE} kicked"]
    sent = bot.whatsapp.sent[-1]["body"]
    assert TARGET_JID in sent["mentions"]
    assert sent["reply_to"].startswith("false_" + GROUP)


@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND, GROUP_ADMIN])
def test_authorized_people_can_kick_by_replying(bot, sender):
    replies = bot.say("-اطرد", sender=sender, reply_to=OTHER_MEMBER)
    assert bot.removed_members() == [TARGET_JID]
    assert replies == [f"@{TARGET_PHONE} kicked"]


@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND, GROUP_ADMIN])
def test_hidden_whatsapp_id_still_works_for_authorized_people(bot, sender):
    bot.say("-kick", sender=sender, use_lid=True, mentions=(OTHER_MEMBER,))
    assert bot.removed_members() == [TARGET_JID]


def test_mention_written_in_the_message_text_also_works(bot):
    replies = bot.say(f"-kick @{TARGET_PHONE}", sender=OWNER)
    assert bot.removed_members() == [TARGET_JID]
    assert replies == [f"@{TARGET_PHONE} kicked"]


def test_two_mentions_kick_both_people(bot):
    replies = bot.say("-kick", sender=OWNER, mentions=(MEMBER, OTHER_MEMBER))
    assert sorted(bot.removed_members()) == sorted([MEMBER.jid, OTHER_MEMBER.jid])
    assert len(replies) == 1
    assert MEMBER.phone in replies[0] and TARGET_PHONE in replies[0]


@pytest.mark.parametrize("sender", [MEMBER, BANNED])
@pytest.mark.parametrize("word", ["-kick", "-اطرد"])
def test_ordinary_members_cannot_kick_even_by_lid(bot, sender, word):
    bot.ban(BANNED)
    bot.say(word, sender=sender, mentions=(OTHER_MEMBER,))
    bot.say(word, sender=sender, use_lid=True, reply_to=OTHER_MEMBER)
    assert bot.removed_members() == []
    assert bot.whatsapp.sent == []


def test_owner_is_never_kicked(bot):
    for sender in (OWNER, RIGHT_HAND, GROUP_ADMIN, MEMBER):
        bot.say("-اطرد", sender=sender, mentions=(OWNER,))
    bot.say("-kick", sender=GROUP_ADMIN, reply_to=OWNER)
    assert bot.removed_members() == []
    assert bot.whatsapp.sent == []


def test_owner_protection_sticker_is_sent_when_owner_is_targeted(bot):
    sticker = base64.b64encode(b"RIFF-not-a-real-webp").decode()
    bot.set(owner_protect_sticker="data:image/webp;base64," + sticker)
    bot.say("-kick", sender=GROUP_ADMIN, mentions=(OWNER,))
    assert bot.removed_members() == []
    sent = bot.whatsapp.sent
    assert len(sent) == 1
    assert sent[0]["path"].endswith("sendSticker")


def test_bot_itself_is_never_kicked(bot):
    bot.say("-kick", sender=OWNER, mentions=(BOT,))
    assert bot.removed_members() == []
    assert bot.whatsapp.sent == []


def test_owner_can_kick_a_group_admin(bot):
    bot.say("-kick", sender=OWNER, mentions=(GROUP_ADMIN,))
    assert bot.removed_members() == [GROUP_ADMIN.jid]


@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND, GROUP_ADMIN])
def test_bot_not_being_admin_gets_a_clear_error(bot, sender):
    replies = bot.say("-kick", sender=sender, chat=GROUP_WITHOUT_ADMIN_BOT, mentions=(OTHER_MEMBER,))
    assert replies == ["the bot is not an admin"]
    assert bot.removed_members() == []


def test_bot_not_being_admin_stays_silent_for_ordinary_member(bot):
    replies = bot.say("-kick", sender=MEMBER, chat=GROUP_WITHOUT_ADMIN_BOT, mentions=(OTHER_MEMBER,))
    assert replies == []
    assert bot.removed_members() == []


@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND, GROUP_ADMIN])
def test_kick_without_a_person_stays_silent(bot, sender):
    assert bot.say("-kick", sender=sender) == []
    assert bot.removed_members() == []


@pytest.mark.parametrize(
    "text,chat,media",
    [
        ("-kick", DM, None),
        ("-اطرد", DM, None),
        ("kick", GROUP, None),
        ("اطرد", GROUP, None),
        ("-kick please", GROUP, None),
        ("-kickoff", GROUP, None),
        ("-kick", GROUP, b"fake-image-bytes"),
    ],
)
def test_wrong_use_of_kick_does_nothing(bot, text, chat, media):
    bot.say(text, sender=OWNER, chat=chat, media=media, mentions=(OTHER_MEMBER,))
    bot.say(text, sender=OWNER, chat=chat, media=media, reply_to=OTHER_MEMBER)
    assert bot.removed_members() == []
    assert bot.whatsapp.sent == []


@pytest.mark.parametrize("hidden", [False, True])
@pytest.mark.parametrize("how", ["reply_to", "mentions"])
def test_nobody_can_kick_the_owner_even_when_whatsapp_hides_the_number(bot, how, hidden):
    bot.whatsapp.broken.add("check-exists")  # so the bot could not learn the owner's hidden id earlier
    bot.set(owner_protect_sticker="data:image/webp;base64," + base64.b64encode(b"RIFF-not-a-real-webp").decode())
    for sender in (GROUP_ADMIN, RIGHT_HAND):
        answers = bot.send("-kick", sender=sender, hide_others=hidden, **{how: OWNER if how == "reply_to" else (OWNER,)})
        assert [a["path"].rsplit("/", 1)[-1] for a in answers] == ["sendSticker"]
    assert bot.removed_members() == []


def test_kick_works_for_members_with_a_hidden_number(bot):
    assert bot.say("-kick", sender=OWNER, reply_to=OTHER_MEMBER, hide_others=True) == [f"@{TARGET_PHONE} kicked"]
    assert bot.removed_members() == [TARGET_JID]
