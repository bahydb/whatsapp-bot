"""What the bot says when a video or a voice message cannot be fetched, and the switches for that in the dashboard."""

import pytest

from app.features.downloads import handler
from app.features.downloads.instagram import VideoTooLongError
from tests.flows.harness import GROUP, MEMBER, OTHER_MEMBER, OWNER

LINKS = {
    "youtube": "https://youtube.com/shorts/abc123",
    "instagram": "https://www.instagram.com/reel/abc123/",
    "x": "https://x.com/someone/status/123456789",
    "tiktok": "https://www.tiktok.com/@someone/video/123456789",
}


@pytest.mark.parametrize("site", LINKS)
def test_only_the_owner_hears_that_a_download_failed(bot, monkeypatch, site):
    monkeypatch.setattr(handler, "_download", lambda url, folder: ([], None))
    text = f"-download {LINKS[site]}"
    assert bot.say(text, sender=MEMBER) == []
    assert len(bot.say(text, sender=OWNER)) == 1

    bot.set(**{f"msg_text_err_video_{site}": "Not today"})
    assert bot.say(text, sender=OWNER) == ["Not today"]
    bot.set(msg_silent_all_error="1")
    assert bot.say(text, sender=OWNER) == []
    bot.set(**{"msg_silent_all_error": "0", f"msg_silent_err_video_{site}": "1"})
    assert bot.say(text, sender=OWNER) == []


def test_everybody_hears_that_an_instagram_video_is_too_long(bot, monkeypatch, tmp_path):
    files = []

    def download(url, folder):
        raise VideoTooLongError(files)

    monkeypatch.setattr(handler, "_download", download)
    arabic, english = (f"{word} {LINKS['instagram']}" for word in ("-حملها", "-download"))
    assert bot.say(arabic, sender=MEMBER) == ["⚠️ هذا الفيديو أطول من 3 دقائق، لذلك لا يمكن تحميله."]
    for sender in (MEMBER, OWNER):
        assert bot.say(english, sender=sender) == ["⚠️ This video is longer than 3 minutes, so it cannot be downloaded."]

    picture = tmp_path / "picture.jpg"
    picture.write_bytes(b"a picture")
    files.append(str(picture))
    sent = [message["path"].rsplit("/", 1)[-1] for message in bot.send(english, sender=MEMBER)]
    assert sorted(sent) == ["sendImage", "sendText"]


def test_a_voice_message_that_is_gone(bot):
    def ask():
        event = bot.message("-transcribe", sender=MEMBER, chat=GROUP, reply_to=OTHER_MEMBER, reply_text="")
        event["payload"]["_data"]["quotedMsg"].update(type="ptt", mimetype="audio/ogg; codecs=opus")
        before = len(bot.whatsapp.sent)
        bot.play(event)
        return [sent["body"].get("text") for sent in bot.whatsapp.sent[before:] if sent["path"].endswith("sendText")]

    bot.set(gemini_api_key="test-fake-key")
    assert len(ask()) == 1
    bot.set(msg_text_err_transcribe_download="It is gone")
    assert ask() == ["It is gone"]
    bot.set(msg_silent_err_transcribe_download="1")
    assert ask() == []
