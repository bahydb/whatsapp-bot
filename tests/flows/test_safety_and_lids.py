"""Cross-cutting safety switches, blacklist enforcement, and hidden WhatsApp ID (LID) tests."""


from tests.flows.fake_whatsapp import Person
from tests.flows.harness import (
    BANNED, BOT, DM, GROUP, GROUP_ADMIN, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND,
)


def test_bot_disabled_stops_builtin_commands_custom_commands_and_group_alerts(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.set(bot_enabled="0")

    assert bot.say("-hello", sender=OWNER) == []
    assert bot.say("-help", sender=OWNER) == []
    assert bot.say("-all", sender=OWNER) == []
    assert bot.say("-sticker", sender=MEMBER) == []
    assert bot.say("-transcribe", sender=MEMBER) == []
    assert bot.say("-summarize", sender=MEMBER) == []
    assert bot.say("-ban", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-saveit", sender=OWNER) == []
    bot.send("-delete", sender=OWNER, reply_to=BOT)
    bot.send("-kick", sender=OWNER, reply_to=MEMBER)
    assert bot.deleted_messages() == []
    assert bot.removed_members() == []

    bot.play({
        "event": "group.v2.join",
        "session": "default",
        "me": {"id": BOT.jid, "lid": BOT.lid_jid, "pushName": BOT.name},
        "payload": {"group": {"id": "120363000000000099@g.us", "subject": "New Group"}},
    })
    assert bot.whatsapp.sent == []


def test_reply_in_groups_off_blocks_member_custom_commands_but_keeps_exemptions(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.set(reply_in_groups="0")

    assert bot.say("-hello", sender=MEMBER, chat=GROUP) == []
    assert bot.say("hello", sender=MEMBER, chat=DM) == ["hi"]
    assert bot.say("-hello", sender=OWNER, chat=GROUP) == ["hi"]
    assert bot.say("-hello", sender=RIGHT_HAND, chat=GROUP) == ["hi"]
    assert bot.say("-hello", sender=MEMBER, chat=GROUP, mentions=(BOT,)) == ["hi"]
    assert bot.say("-hello", sender=MEMBER, chat=GROUP, reply_to=BOT) == ["hi"]


def test_banned_user_and_banned_right_hand_are_blocked_even_via_lid(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.ban(BANNED)
    bot.ban(RIGHT_HAND)

    for person in (BANNED, RIGHT_HAND):
        for use_lid in (False, True):
            assert bot.say("-hello", sender=person, use_lid=use_lid) == []
            assert bot.say("-help", sender=person, use_lid=use_lid) == []
            assert bot.say("-all", sender=person, use_lid=use_lid) == []
            assert bot.say("-ban", sender=person, use_lid=use_lid, reply_to=MEMBER) == []
            assert bot.say("-saveit", sender=person, use_lid=use_lid) == []
            bot.send("-delete", sender=person, use_lid=use_lid, reply_to=BOT)
    assert bot.deleted_messages() == []


def test_privileged_roles_work_when_identified_by_hidden_lid(bot):
    # Right hand acting via LID can ban and mention-all
    assert "banned" in bot.say("-ban", sender=RIGHT_HAND, use_lid=True, reply_to=OTHER_MEMBER)[0]
    assert "@all" in bot.say("-all", sender=RIGHT_HAND, use_lid=True)[0]
    assert "unbanned" in bot.say("-unban", sender=RIGHT_HAND, use_lid=True, reply_to=OTHER_MEMBER)[0]

    # Group admin acting via LID can delete a member's message and kick a member
    bot.send("-delete", sender=GROUP_ADMIN, use_lid=True, reply_to=MEMBER)
    assert len(bot.deleted_messages()) == 2
    bot.send("-kick", sender=GROUP_ADMIN, use_lid=True, reply_to=OTHER_MEMBER)
    assert OTHER_MEMBER.jid in bot.removed_members()


def test_owner_cannot_be_kicked_even_when_targeted_by_raw_lid(bot):
    bot.send(f"-kick @{OWNER.lid}", sender=GROUP_ADMIN, use_lid=True)
    assert bot.removed_members() == []


def test_mention_list_remove_raw_lid_digits_resolves_the_added_member(bot):
    # Adding the member with an explicit @lid suffix resolves the LID and stores the phone JID.
    created = bot.say(f"-add @{MEMBER.lid_jid} squad", sender=OWNER)[0]
    assert "تم إنشاء" in created
    assert f"@{MEMBER.phone}" in bot.say("-squad", sender=MEMBER)[0]

    # Removing the same member using the raw LID digits (no @lid suffix) should also resolve it.
    removed = bot.say(f"-remove @{MEMBER.lid} squad", sender=OWNER)[0]
    assert "تمت إزالة" in removed
    assert bot.say("-squad", sender=MEMBER) == []


def test_typed_raw_lid_in_add_mention_list_is_resolved_to_the_phone(bot):
    reply = bot.say(f"-add @{MEMBER.lid} team", sender=OWNER)
    assert "تم إنشاء" in reply[0]

    sent = bot.send("-team", sender=OTHER_MEMBER)
    assert len(sent) == 1
    body = sent[0]["body"]
    assert f"@{MEMBER.phone}" in body["text"]
    assert MEMBER.jid in body["mentions"]
    assert MEMBER.lid not in body["text"]


def test_typed_raw_lid_in_right_hand_add_resolves_to_the_real_member(bot):
    added = bot.say(f"-add @{MEMBER.lid} right hand", sender=OWNER)
    assert added == [f"✅ Added @{MEMBER.phone} to Right Hand"]

    # Only the real member received admin rights.
    kicked = bot.say("-kick", sender=MEMBER, mentions=(OTHER_MEMBER,))
    assert kicked == [f"@{OTHER_MEMBER.phone} kicked"]
    assert bot.removed_members() == [OTHER_MEMBER.jid]


def test_typed_raw_lid_in_right_hand_remove_resolves_to_the_real_member(bot):
    bot.set(right_hand_numbers=f"{RIGHT_HAND.phone}, {MEMBER.phone}")
    removed = bot.say(f"-remove @{MEMBER.lid} right hand", sender=OWNER)
    assert removed == [f"✅ Removed @{MEMBER.phone} from Right Hand"]

    # The removed member is an ordinary member again.
    assert bot.say("-kick", sender=MEMBER, mentions=(OTHER_MEMBER,)) == []
    assert bot.removed_members() == []


def test_private_reply_to_an_unknown_hidden_id_goes_to_that_same_chat(bot):
    # WhatsApp can show a person only by their hidden id, and the phone behind it is unknown.
    stranger = Person("77", "Stranger")
    bot.add_command(triggers="hello", response_text="hi")
    sent = bot.send("hello", sender=stranger, chat=DM, use_lid=True)
    assert [m["body"]["text"] for m in sent] == ["hi"]
    assert sent[0]["body"]["chatId"] == stranger.lid_jid
