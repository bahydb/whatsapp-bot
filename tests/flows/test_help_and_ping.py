"""Whole-message tests for the help menus (-help / -commands / -المساعدة) and ping."""


from tests.flows.harness import (
    BANNED, BOT, DM, GROUP, GROUP_ADMIN, GROUP_WITHOUT_ADMIN_BOT,
    MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND, as_json,
)

ENGLISH_MENU = "Bot Commands Menu"
ARABIC_MENU = "قائمة أوامر البوت"


def test_english_help_replies_in_group_and_quotes_the_message(bot):
    sent = bot.send("-help", sender=MEMBER)
    assert len(sent) == 1
    body = sent[0]["body"]
    assert body["chatId"] == GROUP
    assert body["reply_to"].startswith("false_" + GROUP)
    assert ENGLISH_MENU in body["text"]
    assert "-sticker" in body["text"] and "ping" in body["text"]


def test_english_help_triggers_and_case_or_dash_variants(bot):
    for text in ("-help", "-HELP", "-commands", "-Commands", "–help", "—commands", "- help"):
        assert ENGLISH_MENU in bot.say(text, sender=MEMBER)[0], text


def test_arabic_help_triggers_and_common_spelling_variants(bot):
    for text in ("-المساعدة", "-مساعدة", "-المساعده", "-مساعده", "-المســاعدة", "-المساعَدَة",
                 "-أوامر", "-الأوامر", "-اوامر", "-الاوامر", "—المساعدة", "- المساعدة"):
        assert ARABIC_MENU in bot.say(text, sender=MEMBER)[0], text


def test_help_works_for_every_role_and_even_when_bot_is_not_group_admin(bot):
    for person in (OWNER, RIGHT_HAND, GROUP_ADMIN, MEMBER, OTHER_MEMBER):
        assert ENGLISH_MENU in bot.say("-help", sender=person)[0]
    assert ARABIC_MENU in bot.say("-المساعدة", sender=GROUP_ADMIN, chat=GROUP_WITHOUT_ADMIN_BOT)[0]


def test_banned_sender_is_ignored_but_owner_still_gets_help(bot):
    bot.ban(BANNED)
    bot.ban(OWNER)
    assert bot.say("-help", sender=BANNED) == []
    assert ENGLISH_MENU in bot.say("-help", sender=OWNER)[0]
    assert ARABIC_MENU in bot.say("-المساعدة", sender=OWNER, use_lid=True)[0]


def test_bot_own_messages_and_media_captions_do_not_trigger_help(bot):
    assert bot.say("-help", sender=BOT) == []
    assert bot.send("-help", sender=MEMBER, media=b"fake-jpg") == []
    assert bot.send("-المساعدة", sender=OWNER, media=b"fake-jpg") == []


def test_quoted_message_does_not_change_which_message_help_replies_to(bot):
    sent = bot.send("-help", sender=MEMBER, reply_to=OTHER_MEMBER)
    assert sent[0]["body"]["reply_to"].startswith("false_" + GROUP)


def test_group_needs_exact_command_with_leading_dash(bot):
    for text in ("help", "HELP", "commands", "-help me", "please help", "-commands list", "مساعدة"):
        assert bot.say(text, sender=MEMBER) == [], text


def test_private_chat_help_works_with_or_without_dash(bot):
    for text, menu in (("help", ENGLISH_MENU), ("-help", ENGLISH_MENU), ("commands", ENGLISH_MENU),
                       ("-commands", ENGLISH_MENU), ("المساعدة", ARABIC_MENU), ("-المساعدة", ARABIC_MENU),
                       ("المساعده", ARABIC_MENU), ("أوامر", ARABIC_MENU)):
        sent = bot.send(text, sender=MEMBER, chat=DM)
        assert len(sent) == 1, text
        assert sent[0]["body"]["chatId"] == MEMBER.jid, text
        assert menu in sent[0]["body"]["text"], text


def test_dashboard_disable_and_bot_off_stop_help(bot):
    bot.set(cmd_enabled_help_menu="0")
    assert bot.say("-help", sender=MEMBER) == []
    assert bot.say("-المساعدة", sender=OWNER) == []
    bot.set(cmd_enabled_help_menu="1", bot_enabled="0")
    assert bot.say("-help", sender=OWNER) == []
    bot.set(bot_enabled="1")
    assert ENGLISH_MENU in bot.say("-help", sender=MEMBER)[0]


def test_dashboard_help_triggers_can_be_changed(bot):
    bot.set(cmd_triggers_help_menu=as_json(["-guide", "-دليل"]))
    assert ENGLISH_MENU in bot.say("-guide", sender=MEMBER)[0]
    assert ARABIC_MENU in bot.say("-دليل", sender=MEMBER)[0]
    assert bot.say("-help", sender=MEMBER) == []


def test_custom_help_texts_from_dashboard_are_used(bot):
    bot.set(msg_text_sys_help_en="My English menu", msg_text_sys_help_ar="قائمتي الخاصة")
    assert bot.say("-help", sender=MEMBER) == ["My English menu"]
    assert bot.say("-المساعدة", sender=MEMBER) == ["قائمتي الخاصة"]


def test_legacy_help_template_settings_are_still_used(bot):
    bot.set(help_template_en="Old English template", help_template_ar="قالب عربي قديم")
    assert bot.say("-commands", sender=MEMBER) == ["Old English template"]
    assert bot.say("-المساعدة", sender=MEMBER) == ["قالب عربي قديم"]


def test_muting_one_language_does_not_mute_the_other(bot):
    bot.set(msg_silent_sys_help_en="1")
    assert bot.say("-help", sender=MEMBER) == []
    assert ARABIC_MENU in bot.say("-المساعدة", sender=MEMBER)[0]


def test_help_ar_silence_error_master_and_system_master_switches(bot):
    bot.set(msg_silent_sys_help_ar="1")
    assert bot.say("-المساعدة", sender=MEMBER) == []
    assert ENGLISH_MENU in bot.say("-help", sender=MEMBER)[0]

    bot.set(msg_silent_sys_help_ar="0", msg_silent_all_error="1")
    assert ARABIC_MENU in bot.say("-المساعدة", sender=MEMBER)[0]
    assert ENGLISH_MENU in bot.say("-help", sender=MEMBER)[0]

    bot.set(msg_silent_all_system="1")
    assert bot.say("-help", sender=MEMBER) == []
    assert bot.say("-المساعدة", sender=MEMBER) == []


def test_custom_ping_command_works_in_group_and_private(bot):
    bot.add_command(triggers="ping", response_text="pong")
    assert bot.say("-ping", sender=MEMBER) == ["pong"]
    assert bot.say("ping", sender=OWNER, chat=DM) == ["pong"]
    assert bot.say("-ping", sender=OWNER, chat=DM) == ["pong"]


def test_custom_ping_respects_banned_sender_and_hidden_owner_id(bot):
    bot.add_command(triggers="ping", response_text="pong")
    bot.ban(BANNED)
    assert bot.say("-ping", sender=BANNED) == []
    assert bot.say("-ping", sender=OWNER, use_lid=True) == ["pong"]


def test_builtin_ping_replies_without_any_custom_command(bot):
    assert bot.say("-ping", sender=MEMBER), "-ping should answer from the built-in ping command"


def test_ping_needs_the_dash_only_in_groups(bot):
    assert bot.say("ping") == []
    assert len(bot.say("-ping")) == 1
    assert len(bot.say("ping", chat=DM)) == len(bot.say("-ping", chat=DM)) == 1
