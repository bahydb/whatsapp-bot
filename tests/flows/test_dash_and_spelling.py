"""
How people really type commands: with a space after the "-", with another kind of dash, with ه for ة.

In groups a main command needs the "-", so that normal sentences never start one.
"""

import pytest

from app.database import db_session, init_db
from app.features.downloads.common import is_video_download_trigger
from app.features.stickers.command import parse_sticker_command
from tests.flows.harness import BOT, DM, GROUP_ADMIN, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND

LINK = "https://www.tiktok.com/@a/video/7123456789012345678"
DASHES = ("-", "- ", "-  ", "–", "— ", "−", "\u2011", "ـ", "ـ ", "\u200f-\u200f ", "-\n", "-\u00a0", "--")


def calls_of(bot, text, **options):
    before = len(bot.whatsapp.calls)
    bot.send(text, **options)
    return [call for call in bot.whatsapp.calls[before:] if call["method"] != "GET"]


@pytest.mark.parametrize("dash", DASHES, ids=ascii)
@pytest.mark.parametrize("word", ["المساعدة", "ping", "ستكرها", "اكتبها", "لخصها", "sticker", "منشن الكل", "saveit", "ban", "حظر"])
def test_every_dash_works_in_groups_also_with_a_space(bot, dash, word):
    assert bot.send(f"{dash}{word}", sender=OWNER) != []


@pytest.mark.parametrize("word", [
    "المساعدة", "ping", "ستكرها", "اكتبها", "لخصها", "sticker", "منشن الكل", "all", "saveit", "حفظ", "ban", "unban", "حظر",
    "فك الحظر", "add right hand", "remove right hand", "احذفها", "اطرد", "kick", f"حملها {LINK}", f"{LINK} حملها",
])
@pytest.mark.parametrize("sender", [OWNER, RIGHT_HAND, GROUP_ADMIN], ids=lambda person: person.name)
def test_without_the_dash_nothing_happens_in_groups(bot, word, sender):
    assert calls_of(bot, word, sender=sender, reply_to=MEMBER) == []


@pytest.mark.parametrize("text, is_command", [
    ("مين حملها؟", False), ("حملها هي", False), ("والله حملها ثقيل", False), ("-حملها", True), ("- حملها", True),
    ("شوف\n- حملها", True), ("-حملهااا", False), ("-وحملها", False), ("-DL", True), ("dl", False), ("– download!", True),
])
def test_a_normal_sentence_about_a_video_downloads_nothing(bot, text, is_command):
    assert is_video_download_trigger(text, is_group=True, quoted_text=LINK) is is_command


def test_private_chats_still_need_no_dash(bot):
    assert bot.say("ping", sender=MEMBER, chat=DM) != []
    assert is_video_download_trigger(f"حملها {LINK}", is_group=False)


def test_a_mention_may_stand_before_the_command(bot):
    assert bot.say("@966500000077 - ping", sender=MEMBER) != []
    assert bot.say("@966500000077 ping", sender=MEMBER) == []


@pytest.mark.parametrize("saved", ["المكافأة", "المكافاه", "-المكافأة", "- المكافأه"])
@pytest.mark.parametrize("match_type", ["exact", "starts_with", "contains"])
def test_letters_that_look_alike_are_the_same_in_custom_commands(bot, saved, match_type):
    bot.add_command(triggers=saved, match_type=match_type, response_text="soon")
    dash = "- " if "-" in saved else ""
    for typed in ("المكافأة", "المكافاة", "المكافأه", "المكافاه", "المكافإة", "المكافآه", "المكافا\u0654ة", "ٱلمكافاۃ", "المكافاە"):
        assert bot.say(dash + typed, sender=MEMBER) == ["soon"], typed
        assert bot.say("-" + typed, sender=MEMBER) == ["soon"], typed


def test_a_custom_word_saved_with_a_dash_needs_it(bot):
    bot.add_command(triggers="متى رمضان, -رمضان", match_type="contains", response_text="soon")
    for typed in ("-رمضان", "- رمضان", "–رمضان", "ـ رمضان", "متى رمضان", "-  رمضان"):
        assert bot.say(typed, sender=MEMBER) == ["soon"], typed
    assert bot.say("رمضان كريم", sender=MEMBER) == []


def test_arabic_digits_are_the_same_digits(bot):
    bot.add_command(triggers="67, GTA 6", match_type="exact", response_text="yes")
    for typed in ("67", "٦٧", "۶۷", "gta ٦", "- GTA 6"):
        assert bot.say(typed, sender=MEMBER) == ["yes"], typed
    assert bot.say("٦٧٨", sender=MEMBER) == []


def test_lists_saved_before_the_new_spelling_are_still_found(bot):
    bot.say("-add @x بف٦", sender=OWNER, mentions=(MEMBER,))
    with db_session() as conn:
        conn.execute("UPDATE group_mention_lists SET name_norm = 'بف٦'")  # as it was saved until 1 January 2027
    init_db()
    for typed in ("-بف٦", "- بف6"):
        assert MEMBER.phone in bot.say(typed, sender=MEMBER)[0]


def test_two_lists_with_the_same_name_in_the_new_spelling_both_stay(bot):
    bot.say("-add @x بف6", sender=OWNER, mentions=(MEMBER,))
    bot.say("-add @x other", sender=OWNER, mentions=(OWNER,))
    with db_session() as conn:
        conn.execute("UPDATE group_mention_lists SET name_norm = 'بف٦', name_display = 'بف٦' WHERE name_norm = 'other'")
    init_db()
    init_db()
    assert MEMBER.phone in bot.say("-بف6", sender=MEMBER)[0]
    assert OWNER.phone in bot.say("-بف6 2", sender=MEMBER)[0]


def test_one_word_for_everybody_and_one_only_with_a_mention(bot):
    bot.add_command(triggers="hello, (bot mention) secret", match_type="exact", response_text="yes")
    assert bot.say("hello", sender=MEMBER) == ["yes"]
    assert bot.say("secret", sender=MEMBER) == []
    assert bot.say("@bot secret", sender=MEMBER, mentions=(BOT,)) == ["yes"]


def test_a_sign_after_a_word_with_a_dash(bot):
    bot.add_command(triggers="-رمضان", match_type="exact", response_text="yes")
    for typed in ("-رمضان!", "- رمضان.", "- رمضان؟"):
        assert bot.say(typed, sender=MEMBER) == ["yes"], typed
    assert bot.say("رمضان!", sender=MEMBER) == []


def test_a_sign_at_the_end_does_not_matter(bot):
    bot.add_command(triggers="كنتاكي", match_type="exact", response_text="food")
    bot.add_command(triggers="كنتاكي؟", match_type="exact", response_text="question")
    bot.add_command(triggers="!", match_type="exact", response_text="wow")
    answers = {"كنتاكي": "food", "كنتاكي!": "food", "- كنتاكي.": "food", "كنتاكي؟": "question", "!": "wow"}
    for typed, answer in answers.items():
        assert bot.say(typed, sender=MEMBER) == [answer], typed
    assert bot.say("كنتاكي الان", sender=MEMBER) == []
    bot.say("-add @x family", sender=OWNER, mentions=(MEMBER,))
    for typed in ("-family!", "- family.", "-all!", "- منشن الكل؟"):
        assert MEMBER.phone in bot.say(typed, sender=OWNER)[0], typed


def test_phone_numbers_in_arabic_digits(bot):
    digits = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
    bot.add_command(triggers="vip", response_text="welcome", allowed_numbers=MEMBER.phone.translate(digits))
    assert bot.say("vip", sender=MEMBER) == ["welcome"] and bot.say("vip", sender=OTHER_MEMBER) == []


@pytest.mark.parametrize("text, name", [
    ("-sticker @966500000077", None), ("- ستكرها @966500000077 ص", None), ("-sticker r ‘Pack’", "Pack"), ("-sticker r 'Pack'", "Pack"),
])
def test_sticker_command_with_a_mention_or_phone_quotes(text, name):
    command = parse_sticker_command(text, is_group=True)
    assert command and command.custom_rights == name
