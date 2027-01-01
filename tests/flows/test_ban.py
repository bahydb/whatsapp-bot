"""Whole-message tests for banning and unbanning users: ban, unban."""

import pytest

import app.database
from tests.flows import app_adapter
from tests.flows.harness import (
    BANNED,
    BOT,
    DM,
    GROUP,
    GROUP_ADMIN,
    MEMBER,
    OTHER_MEMBER,
    OWNER,
    RIGHT_HAND,
)


@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND])
@pytest.mark.parametrize("ban_word,unban_word", [("-ban", "-unban"), ("- ban", "- unban"), ("-BAN", "-UNBAN")])
def test_owner_and_right_hand_can_ban_and_unban_by_reply(bot, sender, ban_word, unban_word):
    bot.add_command(triggers="hello", response_text="hi")
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    replies = bot.say(ban_word, sender=sender, reply_to=MEMBER)
    assert replies == [f"@{MEMBER.phone} banned"]
    sent = bot.whatsapp.sent[-1]["body"]
    assert MEMBER.jid in sent["mentions"]
    assert sent["reply_to"].startswith("false_" + GROUP)
    # Banned user is ignored across group, hidden ID, and private chat
    assert bot.say("-hello", sender=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER, use_lid=True) == []
    assert bot.say("hello", sender=MEMBER, chat=DM) == []
    replies = bot.say(unban_word, sender=sender, reply_to=MEMBER)
    assert replies == [f"@{MEMBER.phone} unbanned"]
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    assert bot.say("-hello", sender=MEMBER, use_lid=True) == ["hi"]


def test_ban_and_unban_work_by_mention_and_with_hidden_id(bot):
    bot.add_command(triggers="hello", response_text="hi")
    assert bot.say("-ban", sender=OWNER, use_lid=True, mentions=(MEMBER,)) == [f"@{MEMBER.phone} banned"]
    assert bot.say("-hello", sender=MEMBER) == []
    assert bot.say("-unban", sender=RIGHT_HAND, use_lid=True, mentions=(MEMBER,)) == [f"@{MEMBER.phone} unbanned"]
    assert bot.say("-hello", sender=MEMBER) == ["hi"]


def test_ban_and_unban_work_in_private_chat(bot):
    bot.add_command(triggers="hello", response_text="hi")
    assert bot.say("ban", sender=OWNER, chat=DM, reply_to=MEMBER) == [f"@{MEMBER.phone} banned"]
    assert bot.say("hello", sender=MEMBER, chat=DM) == []
    assert bot.say("-hello", sender=MEMBER, chat=GROUP) == []
    assert bot.say("unban", sender=OWNER, chat=DM, reply_to=MEMBER) == [f"@{MEMBER.phone} unbanned"]
    assert bot.say("hello", sender=MEMBER, chat=DM) == ["hi"]
    assert bot.say("-hello", sender=MEMBER, chat=GROUP) == ["hi"]


@pytest.mark.parametrize("sender", [GROUP_ADMIN, MEMBER, BANNED])
def test_non_bot_admins_cannot_ban_or_unban(bot, sender):
    bot.add_command(triggers="hello", response_text="hi")
    bot.ban(BANNED)
    for word in ("ban", "-ban", "unban", "-unban"):
        bot.say(word, sender=sender, reply_to=OTHER_MEMBER)
        bot.say(word, sender=sender, mentions=(BANNED,))
    assert bot.whatsapp.sent == []
    assert bot.say("-hello", sender=OTHER_MEMBER) == ["hi"]
    assert bot.say("-hello", sender=BANNED) == []


def test_owner_can_never_be_banned(bot):
    bot.add_command(triggers="hello", response_text="hi")
    for sender in (OWNER, RIGHT_HAND):
        bot.say("-ban", sender=sender, reply_to=OWNER)
        bot.say("-ban", sender=sender, mentions=(OWNER,))
        bot.say("-ban", sender=sender, use_lid=True, reply_to=OWNER)
    assert bot.whatsapp.sent == []
    assert bot.say("-hello", sender=OWNER) == ["hi"]


def test_the_bot_can_not_ban_itself(bot):
    for hidden in (False, True):
        assert bot.say("-ban", sender=OWNER, reply_to=BOT, hide_others=hidden) == []
    assert app.database.list_blacklist() == []


def test_owner_can_ban_and_unban_right_hand_and_group_admin(bot):
    bot.add_command(triggers="hello", response_text="hi")
    assert bot.say("-ban", sender=OWNER, reply_to=RIGHT_HAND) == [f"@{RIGHT_HAND.phone} banned"]
    assert bot.say("-hello", sender=RIGHT_HAND) == []
    # A banned right hand also loses the ability to ban others
    assert bot.say("-ban", sender=RIGHT_HAND, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    assert bot.say("-unban", sender=OWNER, reply_to=RIGHT_HAND) == [f"@{RIGHT_HAND.phone} unbanned"]
    assert bot.say("-hello", sender=RIGHT_HAND) == ["hi"]
    assert bot.say("-ban", sender=RIGHT_HAND, reply_to=GROUP_ADMIN) == [f"@{GROUP_ADMIN.phone} banned"]
    assert bot.say("-hello", sender=GROUP_ADMIN) == []
    assert bot.say("-unban", sender=RIGHT_HAND, reply_to=GROUP_ADMIN) == [f"@{GROUP_ADMIN.phone} unbanned"]
    assert bot.say("-hello", sender=GROUP_ADMIN) == ["hi"]


def test_right_hand_cannot_ban_or_unban_another_right_hand(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.set(right_hand_numbers=f"{RIGHT_HAND.phone},{OTHER_MEMBER.phone}")
    assert bot.say("-ban", sender=RIGHT_HAND, reply_to=OTHER_MEMBER) == []
    assert bot.say("-ban", sender=RIGHT_HAND, reply_to=RIGHT_HAND) == []
    assert bot.say("-hello", sender=OTHER_MEMBER) == ["hi"]
    assert bot.say("-ban", sender=OWNER, reply_to=OTHER_MEMBER) == [f"@{OTHER_MEMBER.phone} banned"]
    assert bot.say("-hello", sender=OTHER_MEMBER) == []
    # Right hand cannot lift a ban on another right hand; only owner can
    assert bot.say("-unban", sender=RIGHT_HAND, reply_to=OTHER_MEMBER) == []
    assert bot.say("-hello", sender=OTHER_MEMBER) == []
    assert bot.say("-unban", sender=OWNER, reply_to=OTHER_MEMBER) == [f"@{OTHER_MEMBER.phone} unbanned"]
    assert bot.say("-hello", sender=OTHER_MEMBER) == ["hi"]


@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND])
@pytest.mark.parametrize("chat", [GROUP, DM])
def test_ban_and_unban_without_target_reply_with_helpful_error(bot, sender, chat):
    ban_reply = bot.say("-ban", sender=sender, chat=chat)
    unban_reply = bot.say("-unban", sender=sender, chat=chat)
    assert len(ban_reply) == 1 and "يرجى الرد" in ban_reply[0] and "ban" in ban_reply[0].lower()
    assert len(unban_reply) == 1 and "يرجى الرد" in unban_reply[0] and "unban" in unban_reply[0].lower()


@pytest.mark.parametrize("word", ["banana", "-banner", "unbanned"])
def test_unrelated_words_do_not_trigger_ban_or_unban(bot, word):
    bot.add_command(triggers="hello", response_text="hi")
    assert bot.say(word, sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == ["hi"]


@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND])
@pytest.mark.parametrize("ban_word,unban_word", [("-حظر", "-فك الحظر"), ("- حظر", "– فك الحظر")])
def test_dashboard_advertised_arabic_ban_and_unban_words(bot, sender, ban_word, unban_word):
    bot.add_command(triggers="hello", response_text="hi")
    assert bot.say(ban_word, sender=sender, reply_to=MEMBER) == [f"@{MEMBER.phone} banned"]
    assert bot.say("-hello", sender=MEMBER) == []
    assert bot.say(unban_word, sender=sender, reply_to=MEMBER) == [f"@{MEMBER.phone} unbanned"]
    assert bot.say("-hello", sender=MEMBER) == ["hi"]


def test_arabic_ban_and_unban_with_mention_spaces_and_diacritics(bot):
    bot.add_command(triggers="hello", response_text="hi")
    assert bot.say("-حظر @" + MEMBER.phone, sender=OWNER, mentions=(MEMBER,)) == [f"@{MEMBER.phone} banned"]
    assert bot.say("-hello", sender=MEMBER) == []
    assert bot.say("-فك  الحظر", sender=OWNER, reply_to=MEMBER) == [f"@{MEMBER.phone} unbanned"]
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    assert bot.say("-حَظْر", sender=RIGHT_HAND, reply_to=MEMBER) == [f"@{MEMBER.phone} banned"]
    assert bot.say("-فك الحظر @" + MEMBER.phone, sender=OWNER, mentions=(MEMBER,)) == [f"@{MEMBER.phone} unbanned"]
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    # Other Arabic words that only start with the same letters stay ignored.
    assert bot.say("-حظرني", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-حظر فلان", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == ["hi"]


def test_silenced_confirmations_still_ban_and_unban(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.set(msg_silent_sys_ban_confirmation="1", msg_silent_sys_unban_confirmation="1")
    assert bot.say("-ban", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == []
    assert bot.say("-unban", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == ["hi"]


@pytest.mark.parametrize("hidden_first", [True, False])
def test_a_ban_with_the_hidden_id_ends_with_an_unban_by_number(bot, hidden_first):
    bot.add_command(triggers="hello", response_text="hi")
    assert bot.say("-ban", sender=OWNER, reply_to=MEMBER, hide_others=hidden_first) == [f"@{MEMBER.phone} banned"]
    assert bot.say("-hello", sender=MEMBER, use_lid=True) == []
    assert bot.say("-hello", sender=MEMBER) == []

    # The "unban" can arrive in another worker, which knows nothing about the ban.
    app_adapter.forget_everything()
    app_adapter.know_groups([GROUP])
    assert bot.say("-unban", sender=OWNER, reply_to=MEMBER, hide_others=not hidden_first) == [f"@{MEMBER.phone} unbanned"]
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    assert bot.say("-hello", sender=MEMBER, use_lid=True) == ["hi"]


def test_removing_one_entry_on_the_website_frees_the_whole_person(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.say("-ban", sender=OWNER, reply_to=MEMBER, hide_others=True)
    bot.ban(OTHER_MEMBER)
    entry = next(row for row in app.database.list_blacklist() if row["phone_number"] == MEMBER.phone)
    assert app.database.remove_phone_from_blacklist(entry["id"])
    assert [row["phone_number"] for row in app.database.list_blacklist()] == [OTHER_MEMBER.phone]
    assert bot.say("-hello", sender=MEMBER, use_lid=True) == ["hi"]
    assert not app.database.remove_phone_from_blacklist(entry["id"])


def test_a_hidden_id_that_only_another_worker_knows(bot, monkeypatch):
    """The blacklist holds the phone number, the message only the hidden id, and WhatsApp does not say who that is."""
    async def no_answer(*_):
        return ""

    monkeypatch.setattr("app.whatsapp.ids._ask_for_phone", no_answer)
    bot.add_command(triggers="hello", response_text="hi")
    bot.ban(MEMBER)
    assert bot.say("-hello", sender=MEMBER, use_lid=True) == ["hi"]
    app.database.save_hidden_ids({MEMBER.lid: MEMBER.phone})
    assert bot.say("-hello", sender=MEMBER, use_lid=True) == []


def test_ban_with_unresolved_lid_can_be_unbanned_by_phone_later(bot, monkeypatch):
    from app import whatsapp

    bot.add_command(triggers="hello", response_text="hi")

    async def no_lookup(lid, session_name="default"):
        return None

    with monkeypatch.context() as temp:
        temp.setattr(whatsapp, "resolve_lid_to_phone", no_lookup)
        assert bot.say("-ban", sender=OWNER, reply_to=MEMBER, hide_others=True) == [f"@{MEMBER.lid} banned"]
        assert bot.say("-hello", sender=MEMBER, use_lid=True) == []

    # Later, WAHA can resolve the hidden id again and the owner unbans by phone number.
    app_adapter.forget_everything()
    app_adapter.know_groups([GROUP])
    assert bot.say("-unban", sender=OWNER, reply_to=MEMBER) == [f"@{MEMBER.phone} unbanned"]
    assert app.database.list_blacklist() == []
    assert bot.say("-hello", sender=MEMBER, use_lid=True) == ["hi"]
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
