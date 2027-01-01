"""Focused whole-message tests for matching and identity edge cases.

These cover gaps left by the main flow files: multiple every_message rules,
quoting a bot message that WhatsApp reports through the bot's LID, and kicks
aimed at members by raw or structured LID mentions.
"""


from tests.flows.harness import (
    BOT, DM, MEMBER, OTHER_MEMBER, OWNER,
)


# ---------------------------------------------------------------- every_message rules

def test_each_every_message_command_serves_its_own_allowed_sender(bot):
    bot.add_command(triggers="*", match_type="every_message", response_text="for other",
                    allowed_numbers=OTHER_MEMBER.phone)
    bot.add_command(triggers="*", match_type="every_message", response_text="for member",
                    allowed_numbers=MEMBER.phone)
    assert bot.say("random text", sender=MEMBER) == ["for member"]
    assert bot.say("random text", sender=OTHER_MEMBER) == ["for other"]


def test_single_every_message_rule_answers_only_its_allowed_number(bot):
    bot.add_command(triggers="*", match_type="every_message", response_text="watched",
                    allowed_numbers=MEMBER.phone)
    assert bot.say("anything", sender=MEMBER) == ["watched"]
    assert bot.say("anything", sender=MEMBER, chat=DM) == ["watched"]
    assert bot.say("anything", sender=OWNER) == []
    assert bot.say("anything", sender=OTHER_MEMBER) == []


# ---------------------------------------------------------------- quoting the bot via its LID

def _quote_bot_with_lid(event: dict) -> dict:
    """Make the quoted message look like WAHA reporting the bot's hidden LID."""
    event["payload"]["replyTo"]["participant"] = BOT.lid_jid
    event["payload"]["_data"]["quotedParticipant"] = BOT.lid_jid
    return event


def test_replying_to_bot_with_phone_jid_counts_as_bot_mention(bot):
    bot.add_command(triggers="check", match_type="bot_mention", response_text="checked")
    assert bot.say("check", sender=MEMBER, reply_to=BOT) == ["checked"]


def test_replying_to_bot_message_with_lid_counts_as_bot_mention(bot):
    bot.add_command(triggers="check", match_type="bot_mention", response_text="checked")
    event = _quote_bot_with_lid(bot.message("check", sender=MEMBER, reply_to=BOT))
    before = len(bot.whatsapp.sent)
    bot.play(event)
    replies = [m["body"]["text"] for m in bot.whatsapp.sent[before:]]
    assert replies == ["checked"]


# ---------------------------------------------------------------- kicking someone by LID

def test_kick_with_structured_lid_mention_removes_the_real_member(bot):
    event = bot.message("-kick @member", sender=OWNER)
    event["payload"]["_data"]["mentionedJidList"] = [OTHER_MEMBER.lid_jid]
    before = len(bot.whatsapp.sent)
    bot.play(event)
    assert bot.removed_members() == [OTHER_MEMBER.jid]
    replies = [m["body"]["text"] for m in bot.whatsapp.sent[before:]]
    assert replies == [f"@{OTHER_MEMBER.phone} kicked"]


def test_kick_with_typed_raw_lid_digits_removes_the_real_member(bot):
    replies = bot.say(f"-kick @{OTHER_MEMBER.lid}", sender=OWNER)
    assert replies == [f"@{OTHER_MEMBER.phone} kicked"]
    assert bot.removed_members() == [OTHER_MEMBER.jid]
