"""
The id of a group can end with the same 9 digits as somebody's phone number.

That must never give the rights of that person to the members of the group, and never block them.
"""

import app.database
from tests.flows.harness import BANNED, GROUP, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND


def _group_ending_like(person) -> str:
    return "120363000" + person.phone[-9:] + "@g.us"


def test_normal_group_enforces_owner_right_hand_and_allowed_number_gates(bot):
    bot.add_command(triggers="secret", response_text="top-secret", admin_only=1)
    bot.add_command(triggers="vip", response_text="vip-only", allowed_numbers=OTHER_MEMBER.phone)
    bot.ban(BANNED)

    assert bot.say("-secret", sender=MEMBER, chat=GROUP) == []
    assert bot.say("-vip", sender=MEMBER, chat=GROUP) == []
    assert bot.say("-add right hand", sender=MEMBER, chat=GROUP, reply_to=OTHER_MEMBER) == []
    assert bot.say("ban", sender=MEMBER, chat=GROUP, reply_to=OTHER_MEMBER) == []
    assert bot.say("-secret", sender=BANNED, chat=GROUP) == []


def test_group_id_matching_owner_does_not_make_member_primary_admin(bot):
    bot.add_command(triggers="secret", response_text="top-secret", admin_only=1)
    chat = _group_ending_like(OWNER)
    bot.say("hi", sender=OWNER, chat=chat)  # the first message of a new group also tells the owner about it

    assert bot.say("-secret", sender=MEMBER, chat=chat) == []
    assert bot.say("-add right hand", sender=MEMBER, chat=chat, reply_to=OTHER_MEMBER) == []
    assert bot.say("ban", sender=MEMBER, chat=chat, reply_to=OTHER_MEMBER) == []


def test_group_id_matching_owner_does_not_let_banned_user_bypass_blacklist(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.ban(BANNED)
    chat = _group_ending_like(OWNER)
    bot.say("hi", sender=OWNER, chat=chat)  # the first message of a new group also tells the owner about it

    assert bot.say("-hello", sender=BANNED, chat=chat) == []


def test_group_id_matching_right_hand_does_not_grant_admin_rights(bot):
    bot.add_command(triggers="secret", response_text="top-secret", admin_only=1)
    chat = _group_ending_like(RIGHT_HAND)
    bot.say("hi", sender=OWNER, chat=chat)  # the first message of a new group also tells the owner about it

    assert bot.say("-secret", sender=MEMBER, chat=chat) == []
    assert bot.say("ban", sender=MEMBER, chat=chat, reply_to=OTHER_MEMBER) == []


def test_group_id_matching_allowed_number_does_not_bypass_allowed_numbers(bot):
    bot.add_command(triggers="vip", response_text="vip-only", allowed_numbers=OTHER_MEMBER.phone)
    chat = _group_ending_like(OTHER_MEMBER)
    bot.say("hi", sender=OWNER, chat=chat)  # the first message of a new group also tells the owner about it

    assert bot.say("-vip", sender=MEMBER, chat=chat) == []
    assert bot.say("-vip", sender=OTHER_MEMBER, chat=chat) == ["vip-only"]


def test_banning_a_member_does_not_silence_a_group_with_a_similar_id(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.ban(MEMBER)
    chat = _group_ending_like(MEMBER)
    bot.say("hi", sender=OWNER, chat=chat)

    assert bot.say("-hello", sender=MEMBER, chat=chat) == []
    assert bot.say("-hello", sender=OTHER_MEMBER, chat=chat) == ["hi"]
    assert bot.say("-hello", sender=OTHER_MEMBER, chat=GROUP) == ["hi"]


def test_a_whole_group_can_be_on_the_blacklist_or_be_allowed(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.add_command(triggers="club", response_text="club-only", allowed_numbers=GROUP)
    assert bot.say("-club", sender=MEMBER) == ["club-only"]

    app.database.add_phone_to_blacklist(GROUP, reason="test")
    assert bot.say("-hello", sender=MEMBER) == []
    assert bot.say("-hello", sender=OWNER) == ["hi"]
