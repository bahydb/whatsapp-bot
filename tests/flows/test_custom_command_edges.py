"""Focused edge-case tests for custom commands: weekly countdowns, mentions of the bot, very long links."""

import re

import pytest

from tests.flows.harness import BOT, MEMBER, OTHER_MEMBER, as_json


def _countdown_days(reply: str) -> str:
    return reply.split(" و")[0]  # "3 أيام" or "يوم"


def test_weekly_countdown_nonzero_weekday_integer_matches_named_day(bot):
    bot.add_command(
        triggers="tue_int",
        response_type="countdown",
        response_text=as_json({"mode": "weekly", "day_of_week": 1, "time": "12:00"}),
    )
    bot.add_command(
        triggers="tue_str",
        response_type="countdown",
        response_text=as_json({"mode": "weekly", "day_of_week": "tuesday", "time": "12:00"}),
    )

    int_reply = bot.say("-tue_int", sender=MEMBER)[0]
    str_reply = bot.say("-tue_str", sender=MEMBER)[0]
    assert _countdown_days(int_reply) == _countdown_days(str_reply)


def test_weekly_countdown_monday_integer_zero_matches_monday(bot):
    bot.add_command(
        triggers="mon_int",
        response_type="countdown",
        response_text=as_json({"mode": "weekly", "day_of_week": 0, "time": "12:00"}),
    )
    bot.add_command(
        triggers="mon_str",
        response_type="countdown",
        response_text=as_json({"mode": "weekly", "day_of_week": "monday", "time": "12:00"}),
    )

    int_reply = bot.say("-mon_int", sender=MEMBER)[0]
    str_reply = bot.say("-mon_str", sender=MEMBER)[0]
    assert _countdown_days(int_reply) == _countdown_days(str_reply)


def test_copy_command_replaces_mention_placeholder_when_replying(bot):
    bot.add_command(
        triggers="cheer",
        response_type="copy_command",
        response_text="hey {mention} {command}!",
        target_quoted=1,
    )

    sent = bot.send("-cheer", sender=MEMBER, reply_to=OTHER_MEMBER)
    assert len(sent) == 1
    body = sent[0]["body"]
    assert OTHER_MEMBER.jid in body.get("mentions", [])
    assert f"@{OTHER_MEMBER.phone}" in body["text"]
    assert "{mention}" not in body["text"]


def test_bot_pushname_mention_triggers_bot_mention_contains_command(bot, monkeypatch):
    monkeypatch.setattr(BOT, "name", "HelperBot")
    bot.add_command(triggers="hello", match_type="bot_mention", response_text="hi")

    assert bot.say("hello", sender=MEMBER) == []
    assert bot.say("@HelperBot hello", sender=MEMBER) == ["hi"]


def test_bot_pushname_mention_triggers_exact_bot_mention_command(bot, monkeypatch):
    monkeypatch.setattr(BOT, "name", "HelperBot")
    bot.add_command(triggers="(bot mention) hello", match_type="exact", response_text="hi")

    assert bot.say("@bot hello", sender=MEMBER) == ["hi"]
    assert bot.say("@HelperBot hello", sender=MEMBER) == ["hi"]


def test_the_typed_hidden_number_of_the_bot_counts_as_a_mention(bot):
    bot.add_command(triggers="check", match_type="bot_mention", response_text="checked")
    for mention in ("@bot", f"@{BOT.phone}", f"@{BOT.lid}"):
        assert bot.say(f"{mention} check", sender=MEMBER) == ["checked"]
    assert bot.say(f"@{BOT.lid}9 check", sender=MEMBER) == []  # another, longer number


def test_a_number_after_the_mention_may_not_go_on(bot):
    bot.add_command(triggers="67", match_type="startswith", response_text="ok", require_bot_mention=1)
    assert bot.say("@bot 67", sender=MEMBER) == ["ok"]
    assert bot.say("@bot 678", sender=MEMBER) == []


def test_synthetic_triggers_show_what_the_sender_typed(bot):
    """'{command}' and 'copy the command' must not show internal labels like '(bot mention)'."""
    bot.add_command(triggers="(bot mention)", match_type="bot_mention", response_text="cmd=[{command}] in=[{input}]")
    bot.add_command(triggers="*", match_type="every_message", response_text="cmd=[{command}] in=[{input}]", allowed_numbers=MEMBER.phone)
    assert bot.say("@bot", sender=MEMBER) == ["cmd=[@bot] in=[@bot]"]
    assert bot.say("hello there", sender=MEMBER) == ["cmd=[hello there] in=[hello there]"]


def test_arabic_trigger_is_echoed_as_the_sender_typed_it(bot):
    bot.add_command(triggers="اهلا", response_type="copy_command", response_text="You said {command}")
    assert bot.say("أَهْلاً", sender=MEMBER) == ["You said أَهْلاً"]
    assert bot.say("اهلا", sender=MEMBER) == ["You said اهلا"]


def test_a_long_link_is_text_and_not_a_preview_picture(bot):
    bot.add_command(triggers="docs.google.com", match_type="contains", response_text="doc link")
    link = "https://docs.google.com/document/d/" + "a" * 80 + "?usp=sharing&pli=1"
    assert bot.say(link, sender=MEMBER) == ["doc link"]


def test_long_text_without_spaces_is_not_taken_for_a_preview_picture(bot):
    """A long word, number or code with no spaces must still reach custom commands."""
    bot.add_command(triggers="*", match_type="every_message", response_text="seen", allowed_numbers=MEMBER.phone)
    assert bot.say("a" * 101, sender=MEMBER) == ["seen"]
    assert bot.say("1234567890" * 12, sender=MEMBER) == ["seen"]


def test_real_preview_pictures_are_still_ignored():
    from app.whatsapp import is_file_data

    preview = "iVBORw0KGgo" + "A" * 120
    binary = "Ab3+/xY9" * 20 + "=="
    assert is_file_data(preview) and is_file_data(binary)
    assert not is_file_data("a" * 101) and not is_file_data("1234567890" * 12)


@pytest.mark.parametrize("template,pattern", [
    ("{title}: {days}d {hours}h", r"Launch: \d+d \d+h"),
    ("{title}: {hours}h {minutes}m", r"Launch: \d+h \d+m"),  # without {days}
    ("{mention} {days}d left", rf"@{OTHER_MEMBER.phone} \d+d left"),
    ("no time in it", r"Launch\n\d+ (يوم|أيام)( و\S.*)?"),
])
def test_a_countdown_with_its_own_text(bot, template, pattern):
    settings = {"mode": "specific", "target_datetime": "2099-01-01T12:00:00", "title": "Launch", "template": template}
    bot.add_command(triggers="launch", response_type="countdown", response_text=as_json(settings), target_quoted=1)
    [reply] = bot.say("-launch", sender=MEMBER, reply_to=OTHER_MEMBER)
    assert re.fullmatch(pattern, reply)
