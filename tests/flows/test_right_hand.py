"""Whole-message tests for Right Hand assistant admin commands.

"-add @x right hand" and "-remove @x right hand" (or replying with "-add right hand" /
"-remove right hand") let the bot owner pick assistant admins. Only the owner may use
them, and a new right hand gets admin commands like kick, ban and admin-only rules.
"""

import pytest

from tests.flows.harness import (
    BANNED,
    DM,
    GROUP,
    GROUP_ADMIN,
    MEMBER,
    OTHER_MEMBER,
    OWNER,
    RIGHT_HAND,
)


def test_owner_adds_a_member_as_right_hand_by_mention(bot):
    replies = bot.say("-add @x right hand", sender=OWNER, mentions=(MEMBER,))
    assert replies == [f"✅ Added @{MEMBER.phone} to Right Hand"]
    sent = bot.whatsapp.sent[-1]["body"]
    assert MEMBER.jid in sent["mentions"]
    assert sent["reply_to"].startswith("false_" + GROUP)
    # The new right hand can now use admin commands
    replies = bot.say("-kick", sender=MEMBER, mentions=(OTHER_MEMBER,))
    assert replies == [f"@{OTHER_MEMBER.phone} kicked"]
    assert bot.removed_members() == [OTHER_MEMBER.jid]


@pytest.mark.parametrize("command", ["-add right hand", "-ADD RIGHT HAND"])
def test_owner_adds_a_right_hand_by_replying(bot, command):
    replies = bot.say(command, sender=OWNER, reply_to=MEMBER)
    assert replies == [f"✅ Added @{MEMBER.phone} to Right Hand"]
    assert bot.say("-ban", sender=MEMBER, reply_to=GROUP_ADMIN) == [f"@{GROUP_ADMIN.phone} banned"]


def test_mention_written_in_the_message_text_also_works(bot):
    replies = bot.say(f"-add @{MEMBER.phone} right hand", sender=OWNER)
    assert replies == [f"✅ Added @{MEMBER.phone} to Right Hand"]
    assert bot.say("-kick", sender=MEMBER, mentions=(OTHER_MEMBER,)) == [f"@{OTHER_MEMBER.phone} kicked"]


def test_mentioning_someone_by_hidden_id_works(bot):
    event = bot.message("-add @x right hand", sender=OWNER)
    event["payload"]["_data"]["mentionedJidList"] = [MEMBER.lid_jid]
    before = len(bot.whatsapp.sent)
    bot.play(event)
    replies = [m["body"]["text"] for m in bot.whatsapp.sent[before:]]
    assert replies == [f"✅ Added @{MEMBER.phone} to Right Hand"]
    assert bot.say("-kick", sender=MEMBER, mentions=(OTHER_MEMBER,)) == [f"@{OTHER_MEMBER.phone} kicked"]


def test_owner_removes_right_hand_by_mention_and_by_reply(bot):
    bot.set(right_hand_numbers=f"{RIGHT_HAND.phone}, {OTHER_MEMBER.phone}")
    replies = bot.say("-remove @x right hand", sender=OWNER, mentions=(OTHER_MEMBER,))
    assert replies == [f"✅ Removed @{OTHER_MEMBER.phone} from Right Hand"]
    # The removed person is an ordinary member again
    assert bot.say("-kick", sender=OTHER_MEMBER, mentions=(MEMBER,)) == []
    assert bot.removed_members() == []
    replies = bot.say("-remove right hand", sender=OWNER, reply_to=RIGHT_HAND)
    assert replies == [f"✅ Removed @{RIGHT_HAND.phone} from Right Hand"]
    assert bot.say("-ban", sender=RIGHT_HAND, reply_to=MEMBER) == []


def test_adding_twice_and_removing_someone_not_in_the_list(bot):
    already = bot.say("-add @x right hand", sender=OWNER, mentions=(RIGHT_HAND,))
    assert already == [f"@{RIGHT_HAND.phone} is already a Right Hand"]
    not_found = bot.say("-remove @x right hand", sender=OWNER, mentions=(MEMBER,))
    assert not_found == [f"@{MEMBER.phone} is not in Right Hand"]


def test_owner_can_add_and_remove_several_people_in_one_message(bot):
    added = bot.say("-add @a @b right hand", sender=OWNER, mentions=(MEMBER, OTHER_MEMBER))
    assert added == [f"✅ Added @{MEMBER.phone} @{OTHER_MEMBER.phone} to Right Hand"]
    removed = bot.say("-remove @a @b right hand", sender=OWNER, mentions=(MEMBER, OTHER_MEMBER))
    assert removed == [f"✅ Removed @{MEMBER.phone} @{OTHER_MEMBER.phone} from Right Hand"]


@pytest.mark.parametrize("sender", [RIGHT_HAND, GROUP_ADMIN, MEMBER, BANNED])
def test_nobody_else_can_add_or_remove_right_hands(bot, sender):
    bot.ban(BANNED)
    assert bot.say("-add @x right hand", sender=sender, mentions=(MEMBER,)) == []
    assert bot.say("-remove @x right hand", sender=sender, mentions=(RIGHT_HAND,)) == []
    assert bot.say("-add right hand", sender=sender, use_lid=True, reply_to=MEMBER) == []
    assert bot.say("-remove right hand", sender=sender, reply_to=RIGHT_HAND) == []
    assert bot.whatsapp.sent == []
    # Nothing changed: MEMBER is still a normal member and RIGHT_HAND still an admin
    assert bot.say("-kick", sender=MEMBER, mentions=(OTHER_MEMBER,)) == []
    assert bot.removed_members() == []
    replies = bot.say("-kick", sender=RIGHT_HAND, mentions=(OTHER_MEMBER,))
    assert replies == [f"@{OTHER_MEMBER.phone} kicked"]


def test_right_hand_status_gives_and_takes_away_admin_only_commands(bot):
    bot.add_command(triggers="secret", response_text="for admins", admin_only=1)
    assert bot.say("-secret", sender=MEMBER) == []
    bot.say("-add @x right hand", sender=OWNER, mentions=(MEMBER,))
    assert bot.say("-secret", sender=MEMBER) == ["for admins"]
    # A right hand still cannot make somebody else a right hand
    assert bot.say("-add @x right hand", sender=MEMBER, mentions=(OTHER_MEMBER,)) == []
    assert bot.say("-kick", sender=OTHER_MEMBER, mentions=(MEMBER,)) == []
    assert bot.removed_members() == []
    bot.say("-remove @x right hand", sender=OWNER, mentions=(MEMBER,))
    assert bot.say("-secret", sender=MEMBER) == []


def test_add_or_remove_right_hand_without_a_target_asks_for_one(bot):
    for command in ("-add right hand", "-remove right hand"):
        replies = bot.say(command, sender=OWNER)
        assert len(replies) == 1
        assert "mention" in replies[0].lower() and "right hand" in replies[0].lower()


@pytest.mark.parametrize(
    "text,chat,media,reply_to",
    [
        ("-add @x right hand", DM, None, None),
        ("-add right hand", DM, None, MEMBER),
        ("-remove @x right hand", DM, None, None),
        ("-remove right hand", DM, None, RIGHT_HAND),
        ("-add @x right hand", GROUP, b"fake-image", None),
        ("-remove @x right hand", GROUP, b"fake-image", None),
    ],
)
def test_right_hand_commands_do_nothing_outside_groups_or_on_media(bot, text, chat, media, reply_to):
    bot.say(text, sender=OWNER, chat=chat, mentions=(MEMBER,), media=media, reply_to=reply_to)
    assert bot.whatsapp.sent == []
    assert bot.say("-kick", sender=MEMBER, mentions=(OTHER_MEMBER,)) == []
    replies = bot.say("-kick", sender=RIGHT_HAND, mentions=(OTHER_MEMBER,))
    assert replies == [f"@{OTHER_MEMBER.phone} kicked"]


def test_custom_right_hand_added_message_is_used(bot):
    bot.set(msg_text_sys_righthand_added="Custom added: {added}")
    replies = bot.say("-add @x right hand", sender=OWNER, mentions=(MEMBER,))
    assert len(replies) == 1
    assert replies[0].startswith("Custom added:")


def test_silencing_the_right_hand_messages_still_changes_the_list(bot):
    bot.add_command(triggers="secret", response_text="for admins", admin_only=1)
    bot.set(
        msg_silent_sys_righthand_added="1",
        msg_silent_sys_righthand_removed="1",
        msg_silent_err_righthand_missing_target="1",
    )
    assert bot.say("-add @x right hand", sender=OWNER, mentions=(MEMBER,)) == []
    assert bot.say("-secret", sender=MEMBER) == ["for admins"]
    assert bot.say("-remove @x right hand", sender=OWNER, mentions=(MEMBER,)) == []
    assert bot.say("-secret", sender=MEMBER) == []
    assert bot.say("-add right hand", sender=OWNER) == []


def test_right_hand_added_with_unresolved_lid_can_be_removed_by_phone_later(bot, monkeypatch):
    import app.database
    from app import whatsapp
    from tests.flows import app_adapter

    bot.add_command(triggers="secret", response_text="for admins", admin_only=1)

    async def no_lookup(lid, session_name="default"):
        return None

    with monkeypatch.context() as temp:
        temp.setattr(whatsapp, "resolve_lid_to_phone", no_lookup)
        assert bot.say("-add right hand", sender=OWNER, reply_to=MEMBER, hide_others=True) == [
            f"✅ Added @{MEMBER.lid} to Right Hand"
        ]
        assert bot.say("-secret", sender=MEMBER, use_lid=True) == ["for admins"]

    # Later, WAHA can resolve the hidden id again and the owner removes them by phone number.
    app_adapter.forget_everything()
    app_adapter.know_groups([GROUP])
    assert bot.say("-remove @x right hand", sender=OWNER, mentions=(MEMBER,)) == [
        f"✅ Removed @{MEMBER.phone} from Right Hand"
    ]
    right_hands = app.database.get_right_hand_numbers_list()
    assert MEMBER.lid not in right_hands and MEMBER.phone not in right_hands
    assert bot.say("-secret", sender=MEMBER, use_lid=True) == []
    assert bot.say("-secret", sender=MEMBER) == []
