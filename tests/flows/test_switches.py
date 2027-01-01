"""Whole-message tests for the dashboard switches.

`cmd_enabled_<key>` turns a built-in command off, `cmd_triggers_<key>` (a JSON list)
replaces its words, and `msg_silent_<key>` / `msg_silent_all_error` /
`msg_silent_all_system` silence bot messages. Keys come from BUILTIN_COMMANDS_REGISTRY
and BOT_MESSAGES_REGISTRY in app/core/bot_messages.py. (help_menu and ping switches
are in test_help_and_ping.py, mention_all's off switch in test_mention_all.py.)
"""

import pytest

from app.bot_texts import BUILTIN_COMMANDS_REGISTRY, get_command_triggers
from tests.flows.harness import (
    BOT, GROUP_WITHOUT_ADMIN_BOT, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND, as_json,
)


def test_delete_message_switches(bot):
    bot.set(cmd_enabled_delete_message="0")
    bot.send("-delete", sender=OWNER, reply_to=BOT)
    assert bot.deleted_messages() == []
    bot.set(cmd_enabled_delete_message="1", cmd_triggers_delete_message=as_json(["-erase"]))
    bot.send("-delete", sender=OWNER, reply_to=BOT)
    assert bot.deleted_messages() == []
    bot.send("-erase", sender=OWNER, reply_to=BOT)
    assert len(bot.deleted_messages()) == 2


def test_kick_member_switches(bot):
    bot.set(cmd_enabled_kick_member="0")
    assert bot.say("-kick", sender=OWNER, mentions=(MEMBER,)) == []
    assert bot.removed_members() == []
    bot.set(cmd_enabled_kick_member="1", cmd_triggers_kick_member=as_json(["-boot"]))
    assert bot.say("-kick", sender=OWNER, mentions=(MEMBER,)) == []
    assert bot.removed_members() == []
    assert bot.say("-boot", sender=RIGHT_HAND, mentions=(MEMBER,)) == [f"@{MEMBER.phone} kicked"]
    assert bot.removed_members() == [MEMBER.jid]


@pytest.mark.parametrize("key,text,extra", [
    ("sticker_maker", "-sticker", {}),
    ("voice_transcribe", "-اكتبها", {}),
    ("summarize", "-لخصها", {}),
])
def test_switching_off_a_command_stops_it_and_turning_it_back_on_restores_it(bot, key, text, extra):
    bot.set(**extra, **{f"cmd_enabled_{key}": "0"})
    assert bot.say(text, sender=MEMBER) == []
    bot.set(**{f"cmd_enabled_{key}": "1"})
    assert bot.say(text, sender=MEMBER) != []


@pytest.mark.parametrize("key,new_word,extra", [
    ("sticker_maker", "-stk", {}),
    ("voice_transcribe", "-writeit", {}),
    ("summarize", "-brief", {}),
])
def test_new_command_words_set_in_the_dashboard_work(bot, key, new_word, extra):
    bot.set(**extra, **{f"cmd_triggers_{key}": as_json([new_word])})
    assert bot.say(new_word, sender=MEMBER) != []


@pytest.mark.parametrize("key,old_word,extra", [
    pytest.param("sticker_maker", "-sticker", {}, id="sticker"),
    pytest.param("voice_transcribe", "-transcribe", {}, id="transcribe"),
])
def test_changing_command_words_replace_the_old_ones(bot, key, old_word, extra):
    bot.set(**extra, **{f"cmd_triggers_{key}": as_json(["-newword"])})
    assert bot.say("-newword", sender=MEMBER) != []
    assert bot.say(old_word, sender=OTHER_MEMBER) == []


def test_changing_mention_all_words_replaces_the_old_ones(bot):
    bot.set(cmd_triggers_mention_all=as_json(["-pingall"]))
    assert bot.send("-pingall", sender=OWNER) != []
    assert bot.send("-all", sender=OWNER) == []


def test_mention_list_command_follows_its_switches(bot):
    bot.set(cmd_enabled_group_mention_lists="0")
    assert bot.say(f"-add @{MEMBER.phone} team", sender=OWNER, mentions=(MEMBER,)) == []
    assert bot.say("-delete team", sender=OWNER) == []
    # -add, -remove and -delete each mean something else, so their words are fixed
    bot.set(cmd_enabled_group_mention_lists="1", cmd_triggers_group_mention_lists=as_json(["-listadd"]))
    assert bot.say(f"-listadd @{MEMBER.phone} team", sender=OWNER, mentions=(MEMBER,)) == []
    assert len(bot.say(f"-add @{MEMBER.phone} team", sender=OWNER, mentions=(MEMBER,))) == 1


def test_save_command_follows_its_switches(bot):
    bot.set(cmd_enabled_save_it="0")
    assert bot.say("-saveit", sender=OWNER) == []
    assert bot.say("حفظ", sender=RIGHT_HAND) == []
    bot.set(cmd_enabled_save_it="1", cmd_triggers_save_it=as_json(["-savemedia"]))
    assert len(bot.say("-savemedia", sender=OWNER)) == 1
    assert bot.say("-saveit", sender=OWNER) == []


def test_individual_error_switches_silence_only_their_own_message(bot):
    checks = [
        ("-sticker", dict(sender=MEMBER), "msg_silent_err_sticker_no_media"),
        ("-kick", dict(sender=OWNER, chat=GROUP_WITHOUT_ADMIN_BOT, mentions=(MEMBER,)), "msg_silent_err_bot_not_admin"),
        ("-ban", dict(sender=OWNER), "msg_silent_err_ban_missing_target"),
        ("-summarize", dict(sender=MEMBER), "msg_silent_err_summary_no_target"),
        ("-transcribe", dict(sender=MEMBER), "msg_silent_err_transcribe_no_media"),
        ("-saveit", dict(sender=OWNER), "msg_silent_err_saveit_no_media"),
    ]
    for text, call, switch in checks:
        assert bot.say(text, **call) != [], switch
        bot.set(**{switch: "1"})
        assert bot.say(text, **call) == [], switch


def test_individual_system_switches_silence_only_their_own_reply(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.set(msg_silent_sys_kick_confirmation="1", msg_silent_sys_ban_confirmation="1",
            msg_silent_sys_unban_confirmation="1", msg_silent_sys_righthand_added="1")
    assert bot.say("-kick", sender=OWNER, mentions=(OTHER_MEMBER,)) == []
    assert bot.removed_members() == [OTHER_MEMBER.jid]
    assert bot.say("-ban", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == []
    assert bot.say("-unban", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    assert bot.say(f"-add @{MEMBER.phone} right hand", sender=OWNER, mentions=(MEMBER,)) == []
    assert bot.say(f"-remove @{MEMBER.phone} right hand", sender=OWNER, mentions=(MEMBER,)) == [
        f"✅ Removed @{MEMBER.phone} from Right Hand"]


def test_master_error_switch_silences_errors_but_not_system_replies(bot):
    bot.set(msg_silent_all_error="1")
    assert bot.say("-sticker", sender=MEMBER) == []
    assert bot.say("-kick", sender=OWNER, chat=GROUP_WITHOUT_ADMIN_BOT, mentions=(MEMBER,)) == []
    assert bot.say("-ban", sender=OWNER) == []
    assert bot.say("-summarize", sender=MEMBER) == []
    assert bot.say("-transcribe", sender=MEMBER) == []
    assert bot.say("-saveit", sender=OWNER) == []
    assert bot.say("-kick", sender=OWNER, mentions=(OTHER_MEMBER,)) == [f"@{OTHER_MEMBER.phone} kicked"]
    assert bot.say("-ban", sender=OWNER, reply_to=MEMBER) == [f"@{MEMBER.phone} banned"]


def test_master_system_switch_silences_system_replies_but_not_errors(bot):
    bot.add_command(triggers="hello", response_text="hi")
    bot.set(msg_silent_all_system="1")
    assert bot.say("-kick", sender=OWNER, mentions=(OTHER_MEMBER,)) == []
    assert bot.removed_members() == [OTHER_MEMBER.jid]
    assert bot.say("-ban", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == []
    assert bot.say("-unban", sender=OWNER, reply_to=MEMBER) == []
    assert bot.say("-hello", sender=MEMBER) == ["hi"]
    assert bot.say("-summarize", sender=OWNER) != []
    assert bot.say("-sticker", sender=OWNER) != []


def test_mention_list_replies_can_be_silenced(bot):
    bot.set(msg_silent_sys_mention_list_created="1")
    assert bot.say(f"-add @{MEMBER.phone} team", sender=OWNER, mentions=(MEMBER,)) == []
    bot.set(msg_silent_sys_mention_list_created="0", msg_silent_all_system="1")
    assert bot.say("-delete team", sender=OWNER) == []


CHANGEABLE = [key for key, command in BUILTIN_COMMANDS_REGISTRY.items() if not command.fixed_words]


@pytest.mark.parametrize("key", CHANGEABLE)
def test_every_command_follows_the_words_from_the_dashboard(bot, monkeypatch, key):
    """Also two words, and letters that people write in different ways. The old words then do nothing."""
    monkeypatch.setattr("app.features.downloads.handler._download", lambda url, folder: ([], None))
    bot.set(gemini_api_key="")
    nobody = []
    if key != "ping":  # "ping" is asked after the custom commands
        bot.add_command("*", "nobody else answered", match_type="every_message", allowed_numbers=OWNER.phone)
        nobody = ["nobody else answered"]
    link = " https://youtube.com/shorts/abc" if key == "video_downloader" else ""
    old_words = set(get_command_triggers(key)) - {"-delete"}  # that one also belongs to the mention lists
    bot.set(**{f"cmd_triggers_{key}": as_json(["-إبدأ الآن", "-Start Now"])})

    for text in ("-إبدأ الآن", "-ابدا الان", "- أبدأ  الأن", "-start now", "-START NOW"):
        assert bot.say(text + link, sender=OWNER, reply_to=MEMBER) != nobody, text
    for text in old_words:
        assert bot.say(text + link, sender=OWNER, reply_to=MEMBER) == nobody, text
