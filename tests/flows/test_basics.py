"""The everyday basics: who gets an answer, and where."""

from tests.flows.harness import BANNED, BOT, DM, GROUP, MEMBER, OWNER


def test_custom_command_answers_and_quotes_the_message(bot):
    bot.add_command(triggers="hello", response_text="hi there")
    answer = bot.send("-hello")[0]["body"]
    assert answer["text"] == "hi there"
    assert answer["chatId"] == GROUP
    assert answer["reply_to"].startswith("false_" + GROUP)


def test_private_chat_needs_no_dash(bot):
    bot.add_command(triggers="hello", response_text="hi there")
    assert bot.say("hello", chat=DM) == ["hi there"]


def test_banned_person_gets_no_answer_but_the_owner_always_does(bot):
    bot.add_command(triggers="hello", response_text="hi there")
    bot.ban(BANNED)
    bot.ban(OWNER)
    assert bot.say("-hello", sender=BANNED) == []
    assert bot.say("-hello", sender=OWNER) == ["hi there"]


def test_bot_switched_off_says_nothing(bot):
    bot.add_command(triggers="hello", response_text="hi there")
    bot.set(bot_enabled="0")
    assert bot.say("-hello") == []


def test_anyone_can_delete_a_message_of_the_bot(bot):
    bot.send("-delete", sender=MEMBER, reply_to=BOT)
    assert len(bot.deleted_messages()) == 2  # the bot's message, and the command itself


def test_hidden_whatsapp_id_is_recognised_as_the_owner(bot):
    bot.send("-ban", sender=OWNER, use_lid=True, reply_to=MEMBER)
    assert bot.whatsapp.sent[-1]["body"]["text"].endswith("banned")
    bot.add_command(triggers="hello", response_text="hi there")
    assert bot.say("-hello", sender=MEMBER) == []


def test_reply_uses_the_session_from_the_incoming_event(bot):
    bot.add_command(triggers="hello", response_text="hi there")
    event = bot.message("-hello")
    event["session"] = "mybot"
    bot.play(event)
    assert bot.whatsapp.sent[-1]["body"]["session"] == "mybot"


def test_event_without_session_uses_configured_waha_session(bot, monkeypatch):
    from app.messages import router

    bot.add_command(triggers="hello", response_text="hi there")
    monkeypatch.setattr(router, "WAHA_SESSION", "mybot", raising=False)
    event = bot.message("-hello")
    event.pop("session", None)
    bot.play(event)
    assert bot.whatsapp.sent[-1]["body"]["session"] == "mybot"
