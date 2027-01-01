"""Whole-message tests for the video downloader ('-download' / '-dl' / '-حملها').

The real downloader needs the internet, so these tests swap it with a tiny fake
that only writes down which links the bot tried to download.
"""

import asyncio
import os
import time

import httpx
import pytest

from app.features.downloads import handler
from tests.flows.harness import DM, MEMBER, OTHER_MEMBER, OWNER, RIGHT_HAND, as_json


class FakeDownloader:
    def __init__(self):
        self.urls = []
        self.succeeds = True

    def __call__(self, url, folder):
        self.urls.append(url)
        if not self.succeeds:
            return [], None
        path = os.path.join(folder, "fake.mp4")
        with open(path, "wb") as file:
            file.write(b"\x00\x00\x00\x18ftypmp42" + b"0" * 32)
        return [path], None


@pytest.fixture
def downloader(monkeypatch):
    fake = FakeDownloader()
    monkeypatch.setattr(handler, "_download", fake)
    return fake


def test_english_trigger_downloads_cleaned_youtube_link_and_sends_video(bot, downloader):
    bot.send("-download https://youtube.com/shorts/abc123?si=tracking", sender=MEMBER)
    assert downloader.urls == ["https://youtube.com/shorts/abc123"]
    sent = bot.whatsapp.sent[-1]
    assert sent["path"].endswith("/sendVideo")
    assert sent["body"]["file"]["filename"] == "video.mp4"
    assert sent["body"]["reply_to"]


def test_private_chat_accepts_link_before_the_word_without_dash(bot, downloader):
    bot.send("https://www.tiktok.com/@someone/video/123456?is_from=1 download", sender=MEMBER, chat=DM)
    assert downloader.urls == ["https://www.tiktok.com/@someone/video/123456"]
    assert bot.whatsapp.sent[-1]["path"].endswith("/sendVideo")


def test_arabic_trigger_downloads_link_from_the_replied_message(bot, downloader):
    bot.send("-حملها", sender=RIGHT_HAND, reply_to=OTHER_MEMBER, reply_text="شوف https://youtu.be/shorts/xyz789")
    assert downloader.urls == ["https://youtu.be/shorts/xyz789"]
    assert bot.whatsapp.sent[-1]["path"].endswith("/sendVideo")


def test_wrong_usage_or_unsupported_links_do_nothing(bot, downloader):
    for text in (
        "-download",
        "-download https://example.com/video/1",
        "-download https://youtube.com/watch?v=abc",
        "-download https://www.tiktok.com/@user",
        "https://youtube.com/shorts/abc",
        "download https://youtube.com/shorts/abc",
    ):
        bot.send(text, sender=OWNER)
    assert downloader.urls == []
    assert bot.whatsapp.sent == []


def test_switching_video_downloader_off_in_dashboard_stops_it(bot, downloader):
    bot.set(cmd_enabled_video_downloader="0")
    bot.send("-download https://youtube.com/shorts/abc", sender=OWNER)
    bot.send("-حملها https://youtube.com/shorts/abc", sender=OWNER)
    assert downloader.urls == []
    assert bot.whatsapp.sent == []


def test_members_fail_silently_but_the_owner_is_told_about_download_and_send_errors(bot, downloader):
    downloader.succeeds = False
    assert bot.say("-download https://youtube.com/shorts/abc", sender=MEMBER) == []
    replies = bot.say("-download https://youtube.com/shorts/abc", sender=OWNER)
    assert len(replies) == 1 and "Failed to download YouTube video" in replies[0]
    arabic = bot.say("-حملها https://youtube.com/shorts/abc", sender=OWNER)
    assert len(arabic) == 1 and "تعذر تحميل فيديو يوتيوب" in arabic[0]

    downloader.succeeds = True
    bot.whatsapp.broken.add("sendVideo")
    assert bot.say("-dl https://youtube.com/shorts/def", sender=MEMBER) == []
    failed = bot.say("-dl https://youtube.com/shorts/def", sender=OWNER)
    assert len(failed) == 1 and "Failed to send downloaded video via WhatsApp" in failed[0]


def test_changing_downloader_words_replaces_the_old_ones(bot, downloader):
    bot.set(cmd_triggers_video_downloader=as_json(["-grab"]))
    bot.send("-grab https://youtube.com/shorts/new1", sender=MEMBER)
    assert downloader.urls == ["https://youtube.com/shorts/new1"]

    bot.send("-download https://youtube.com/shorts/old1", sender=MEMBER)
    bot.send("-dl https://youtube.com/shorts/old2", sender=MEMBER)
    bot.send("-حملها https://youtube.com/shorts/old3", sender=MEMBER)
    assert downloader.urls == ["https://youtube.com/shorts/new1"]


def test_the_pictures_of_a_tiktok_photo_post_are_one_album(bot, monkeypatch, tmp_path):
    pictures = [tmp_path / f"tiktok_0{n}.jpg" for n in (1, 2, 3)]
    for number, picture in enumerate(pictures):
        picture.write_bytes(b"\xff\xd8\xff" + bytes([number]) * 50)
    monkeypatch.setattr(handler, "_download", lambda url, folder: ([str(p) for p in pictures], None))
    before = len(bot.whatsapp.sent)
    bot.send("-حملها https://www.tiktok.com/@user/photo/7390011223344556677", sender=MEMBER)
    sent = bot.whatsapp.sent[before:]
    assert [m["path"].split("/")[-1] for m in sent] == ["sendImage"] * 3
    assert [m["body"]["file"]["mimetype"] for m in sent] == ["image/jpeg"] * 3
    assert [bool(m["body"].get("reply_to")) for m in sent] == [True, False, False]
    assert not any(m["body"].get("caption") for m in sent)


def test_a_post_with_many_parts_is_one_album_and_not_endless(bot, monkeypatch, tmp_path):
    parts = [tmp_path / f"{n}{'.mp4' if n == 2 else '.jpg'}" for n in range(1, 36)]
    for part in parts:
        part.write_bytes(b"content" * 20)
    monkeypatch.setattr(handler, "_download", lambda url, folder: ([str(p) for p in parts], None))
    monkeypatch.setattr(handler, "SEND_NEXT_AFTER_SECONDS", 0)
    bot.set(msg_text_sys_video_caption="Source: {url}")
    before = len(bot.whatsapp.sent)
    bot.send("-حملها https://www.instagram.com/p/BsOGulcndj-/", sender=MEMBER)
    sent = bot.whatsapp.sent[before:]
    assert [m["path"].split("/")[-1] for m in sent] == ["sendImage", "sendVideo"] + ["sendImage"] * 18
    assert [bool(m["body"].get("reply_to")) for m in sent] == [True] + [False] * 19
    assert [m["body"].get("caption") for m in sent] == ["Source: https://www.instagram.com/p/BsOGulcndj-/"] + [None] * 19


def test_one_lost_picture_does_not_stop_the_others(bot, monkeypatch, tmp_path):
    pictures = [tmp_path / f"{n}.jpg" for n in (1, 2, 3)]
    for picture in pictures:
        picture.write_bytes(b"content" * 20)
    monkeypatch.setattr(handler, "_download", lambda url, folder: ([str(p) for p in pictures], None))
    asked, real = [], handler.whatsapp.send_image

    async def send_image(**options):
        asked.append(options["filename"])
        if len(asked) == 1:
            raise httpx.ReadTimeout("WAHA is slow")
        return await real(**options)

    monkeypatch.setattr(handler.whatsapp, "send_image", send_image)
    before = len(bot.whatsapp.sent)
    bot.send("-حملها https://www.instagram.com/p/BsOGulcndj-/", sender=OWNER)
    assert asked == ["picture_1.jpg", "picture_2.jpg", "picture_3.jpg"]
    assert [m["path"].split("/")[-1] for m in bot.whatsapp.sent[before:]] == ["sendImage"] * 2


def test_only_a_few_downloads_run_at_the_same_time(monkeypatch, tmp_path):
    monkeypatch.setattr(handler.tempfile, "tempdir", str(tmp_path))  # locks of our own
    monkeypatch.setattr(handler, "DOWNLOADS_AT_ONCE", 2)
    running, most, done = [], [], []

    def download(url, folder):
        running.append(url)
        most.append(len(running))
        time.sleep(0.05)
        running.remove(url)
        done.append(url)
        return [], None

    monkeypatch.setattr(handler, "_download", download)
    links = [f"-dl https://youtube.com/shorts/video{number}" for number in range(6)]

    async def everybody_at_once():
        await asyncio.gather(*(handler.handle_video_download_command(link, MEMBER, "1") for link in links))

    asyncio.run(everybody_at_once())
    assert len(done) == 6 and max(most) == 2
