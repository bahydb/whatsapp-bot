"""X posts with pictures. X is replaced by a small pretend website."""

import io
import os

import httpx
import pytest
from PIL import Image

from app.features.downloads import handler, twitter_pictures

POST = "https://x.com/somebody/status/440322224407314432"


def picture(kind):
    file = io.BytesIO()
    Image.effect_noise((80, 80), 90).convert("RGB").save(file, kind)
    return file.getvalue()


@pytest.fixture
def x(monkeypatch):
    """The pretend X: x["media"] is what the post contains, x["files"] are the pictures it has."""
    site = {"media": [], "files": {}, "asked": []}

    def ask(number):
        site["asked"].append(number)
        if site["media"] is None:
            raise ValueError("This post is not there")
        return {"full_text": "Look &amp; see https://t.co/abc123", "extended_entities": {"media": site["media"]}}

    def answer(request):
        content = site["files"].get(request.url.path)
        if content == "no connection":
            raise httpx.ConnectError("no connection")
        return httpx.Response(200, content=content) if content else httpx.Response(404)

    real_client = httpx.Client
    monkeypatch.setattr(twitter_pictures, "_ask_x", ask)
    monkeypatch.setattr(twitter_pictures.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(answer)))
    return site


def photo(name):
    return {"type": "photo", "media_url_https": f"https://pbs.twimg.com/media/{name}"}


def test_the_pictures_and_the_text_of_a_post(x, tmp_path):
    video = {"type": "video", "media_url_https": "https://pbs.twimg.com/the-cover-of-a-video.jpg"}
    x["media"] = [photo("one.jpg"), video, photo("gone.jpg"), photo("three.png"), photo("lost.jpg"), photo("last.jpg")]
    x["files"] = {
        "/media/one.jpg": picture("JPEG"), "/media/three.png": picture("PNG"), "/media/lost.jpg": "no connection",
        "/media/last.jpg": picture("JPEG"),
    }  # fmt: skip
    files, text = twitter_pictures.download_x_pictures(POST, str(tmp_path))
    assert [os.path.basename(file) for file in files] == ["x_1.jpg", "x_3.jpg", "x_5.jpg"]
    assert [Image.open(file).format for file in files] == ["JPEG"] * 3
    assert text == "Look & see"
    assert x["asked"] == ["440322224407314432"]


@pytest.mark.parametrize("media", [[], None, [photo("gone.jpg")]])
def test_a_post_without_pictures_or_that_is_gone(x, tmp_path, media):
    x["media"] = media
    assert twitter_pictures.download_x_pictures(POST, str(tmp_path)) == ([], None)


def test_pictures_are_only_looked_for_when_there_is_no_video(x, monkeypatch, tmp_path):
    x.update(media=[photo("one.jpg")], files={"/media/one.jpg": picture("JPEG")})
    monkeypatch.setattr(handler, "download_twitter_videos_with_caption", lambda url, folder: (["video.mp4"], "text"))
    assert handler._download(POST, str(tmp_path)) == (["video.mp4"], "text")
    assert x["asked"] == []

    monkeypatch.setattr(handler, "download_twitter_videos_with_caption", lambda url, folder: ([], None))
    files, text = handler._download(POST, str(tmp_path))
    assert (len(files), text) == (1, "Look & see")
