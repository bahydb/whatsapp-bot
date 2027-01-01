"""Instagram posts with pictures or with several parts. Instagram is replaced by a small pretend website."""

import io
import os

import pytest
from PIL import Image

from app.features.downloads import instagram
from app.features.downloads.common import read_video_link
from app.features.downloads.instagram_login import as_cookie_file

POST = "https://www.instagram.com/p/BsOGulcndj-/"
REEL = "https://www.instagram.com/reel/BsOGulcndj-/"
STORY = "https://www.instagram.com/stories/some.one_1/3412345678901234567/"
MP4 = b"\x00\x00\x00\x20ftypmp42" + b"\x00" * 4000


def picture(kind):
    file = io.BytesIO()
    Image.effect_noise((80, 80), 90).convert("RGB").save(file, kind)
    return file.getvalue()


def picture_part(name):
    sizes = ((320, "small"), (1080, name), (640, "medium"))
    return {"image_versions2": {"candidates": [{"url": url, "width": w, "height": w} for w, url in sizes]}}


def video_part(name, seconds=20.0):
    versions = [{"url": "small", "width": 320, "height": 640}, {"url": name, "width": 720, "height": 1280}]
    return {**picture_part("its cover"), "video_versions": versions, "video_duration": seconds}


class Answer:
    def __init__(self, content=None, post=None, leads_to=None):
        self.status_code = 200 if content or post else 404
        self.headers = {"location": leads_to} if leads_to else {}
        self.content, self.post = content, post

    def json(self):
        return {"items": [self.post]}

    def iter_content(self, chunk_size):
        return [self.content[:1000], self.content[1000:]]


@pytest.fixture
def web(monkeypatch):
    """The pretend Instagram: web["post"] is the post, web["files"] its files, web["ytdlp"] what yt-dlp finds,
    web["seconds"] how long a finished video is, web["links"] where a share link leads to,
    web["blocked"] the logins Instagram does not accept."""
    site = {"post": None, "files": {}, "ytdlp": None, "seconds": 20.0, "links": {}, "blocked": [], "asked": [], "addresses": []}

    class Session:
        def __init__(self, cookies, folder):
            self.web, self.login = self, cookies

        def headers(self, page):
            return {}

        def cookies(self):
            return ""

        def get(self, url, **options):
            site["addresses"].append(url)
            if "/share/" in url and site["links"] == "offline":
                raise ConnectionError("no answer")
            if "/share/" in url and self.login in site["blocked"]:
                return Answer(leads_to="/challenge/")
            if "/share/" in url:
                return Answer(leads_to=site["links"].get(url))
            if "/api/v1/media/" in url and self.login in site["blocked"]:
                return Answer()
            if "/api/v1/media/" in url:
                site["asked"].append("website")
                return Answer(post=site["post"])
            return Answer(content=site["files"].get(url))

    def run_ytdlp(url, folder, **options):
        site["asked"].append("yt-dlp")
        return site["ytdlp"]

    monkeypatch.setattr(instagram, "InstagramSession", Session)
    monkeypatch.setattr(instagram.ytdlp, "run", run_ytdlp)
    monkeypatch.setattr(instagram, "_with_embedded_page", lambda shortcode, folder: site["asked"].append("page"))
    monkeypatch.setattr(instagram, "ensure_whatsapp_compatible_mp4", lambda path, folder: path)
    monkeypatch.setattr(instagram, "video_seconds", lambda path: site["seconds"])
    monkeypatch.setattr(instagram, "get_residential_proxy_url", lambda: None)
    monkeypatch.setattr(instagram, "read_instagram_cookies", lambda: "")
    monkeypatch.setattr(instagram, "refresh_instagram_cookies", lambda: None)
    return site


def names(paths, folder):
    return [os.path.relpath(path, folder).replace(os.sep, "/") for path in paths]


def test_a_post_with_one_picture(web, tmp_path):
    web.update(post=picture_part("large"), files={"large": picture("WEBP"), "small": picture("JPEG")})
    files = instagram.download_instagram(POST, str(tmp_path))
    assert names(files, tmp_path) == ["1/picture.jpg"]
    assert Image.open(files[0]).format == "JPEG"
    assert web["asked"] == ["website"]  # yt-dlp cannot read pictures


def test_all_parts_of_a_post_come_in_their_order(web, tmp_path):
    parts = [picture_part("one"), video_part("two"), picture_part("missing"), {}, picture_part("five")]
    web.update(post={"carousel_media": parts}, files={"one": picture("JPEG"), "two": MP4, "five": picture("JPEG")})
    files = instagram.download_instagram(POST, str(tmp_path))
    assert names(files, tmp_path) == ["1/picture.jpg", "2/video.mp4", "5/picture.jpg"]


def test_a_part_that_is_too_big_or_broken_is_left_out(web, tmp_path, monkeypatch):
    monkeypatch.setattr(instagram, "MAX_VIDEO_BYTES", 30_000)
    parts = [video_part("huge"), picture_part("broken"), picture_part("good")]
    web.update(post={"carousel_media": parts}, files={"huge": MP4 * 10, "broken": MP4, "good": picture("JPEG")})
    assert names(instagram.download_instagram(POST, str(tmp_path)), tmp_path) == ["3/picture.jpg"]


def test_a_reel_starts_with_ytdlp(web, tmp_path):
    web["ytdlp"] = "reel.mp4"
    assert instagram.download_instagram(REEL, str(tmp_path)) == ["reel.mp4"]
    assert web["asked"] == ["yt-dlp"]


def test_the_other_ways_are_tried_when_the_first_one_fails(web, tmp_path):
    assert instagram.download_instagram(REEL, str(tmp_path)) == []
    assert instagram.download_instagram(POST, str(tmp_path)) == []
    assert web["asked"] == ["yt-dlp", "website", "page", "website", "yt-dlp", "page"]


def test_the_log_says_when_instagram_refuses_a_post(web, tmp_path, caplog):
    assert instagram.download_instagram(POST, str(tmp_path)) == []
    assert web["asked"] == ["website", "yt-dlp", "page"]
    assert "Instagram did not show the post (404). It often wants a login" in caplog.text


def test_what_the_login_cannot_see_is_tried_once_more_as_a_guest(web, tmp_path, monkeypatch):
    """Instagram shows nothing to an account that it has blocked, but most reels to a guest."""
    tries = []

    def run_ytdlp(url, folder, cookiefile, **options):
        tries.append("logged in" if cookiefile else "guest")
        if cookiefile:
            raise RuntimeError("Instagram sent an empty answer")
        return web["ytdlp"]

    monkeypatch.setattr(instagram.ytdlp, "run", run_ytdlp)
    monkeypatch.setattr(instagram, "read_instagram_cookies", lambda: as_cookie_file("sessionid=1110001%3Agood%3A1"))
    monkeypatch.setattr(instagram, "refresh_instagram_cookies", lambda: tries.append("check the login") or "ended")
    assert instagram.download_instagram(REEL, str(tmp_path)) == []
    web["ytdlp"] = "reel.mp4"
    assert instagram.download_instagram(REEL, str(tmp_path)) == ["reel.mp4"]
    assert tries == ["logged in", "check the login", "guest"] * 2


@pytest.mark.parametrize("path, clean", [
    ("p/BsOGulcndj-/?igsh=abc", "p/BsOGulcndj-/"),
    ("some.one/p/BsOGulcndj-/", "some.one/p/BsOGulcndj-/"),
    ("share/p/BAabc_1-x/?igsh=abc", "share/p/BAabc_1-x/"),
    ("share/reel/BAabc1", "share/reel/BAabc1"),
    ("share/BAabc1", "share/BAabc1"),
    ("stories/some.one_1/3412345678901234567?utm=1", "stories/some.one_1/3412345678901234567"),
])
def test_links_of_posts_shares_and_stories(path, clean):
    assert read_video_link(f"https://www.instagram.com/{path}") == ("instagram", f"https://www.instagram.com/{clean}")


@pytest.mark.parametrize("path", ["some.one/", "stories/some.one/", "stories/highlights/17900000000000000/", "share/", "explore/"])
def test_links_that_are_not_one_post(path):
    assert read_video_link(f"https://www.instagram.com/{path}") == ("", "")


def test_a_story_is_asked_for_with_the_number_in_its_link(web, tmp_path):
    web.update(post=picture_part("large"), files={"large": picture("JPEG")})
    assert names(instagram.download_instagram(STORY, str(tmp_path)), tmp_path) == ["1/picture.jpg"]
    assert "https://www.instagram.com/api/v1/media/3412345678901234567/info/" in web["addresses"]
    web["post"] = None
    assert instagram.download_instagram(STORY, str(tmp_path)) == []
    assert web["asked"] == ["website", "website"]  # nobody else can open a story


def test_a_story_of_somebody_called_p(web, tmp_path):
    web.update(post=picture_part("large"), files={"large": picture("JPEG")})
    story = "https://www.instagram.com/stories/p/3790000000000000000/"
    assert names(instagram.download_instagram(story, str(tmp_path)), tmp_path) == ["1/picture.jpg"]


def test_a_share_link_leads_to_the_real_post(web, tmp_path):
    share = "https://www.instagram.com/share/p/BAabc1"
    web.update(post=picture_part("large"), files={"large": picture("JPEG")})
    web["links"] = {share: share + "/", share + "/": POST + "?igsh=abc"}
    assert names(instagram.download_instagram(share, str(tmp_path)), tmp_path) == ["1/picture.jpg"]
    assert f"/media/{instagram.shortcode_to_media_id('BsOGulcndj-')}/info/" in web["addresses"][2]


@pytest.mark.parametrize("target", [None, "http://127.0.0.1/p/abc", "https://other.example/p/abc", "/some.one/"])
def test_a_share_link_never_leads_to_another_website(web, target):
    share = "https://www.instagram.com/share/p/BAabc1"
    web["links"] = {share: target}
    assert instagram._open_share_link(share, "") == share
    assert web["addresses"] == [share]


def test_a_share_link_that_does_not_open_is_a_failed_download(web, tmp_path):
    web["links"] = "offline"
    assert instagram.download_instagram("https://www.instagram.com/share/p/BAabc1", str(tmp_path)) == []


def test_a_share_link_is_opened_as_a_guest_when_the_login_is_blocked(web, tmp_path, monkeypatch):
    share = "https://www.instagram.com/share/p/BAabc1"
    monkeypatch.setattr(instagram, "read_instagram_cookies", lambda: "the login")
    monkeypatch.setattr(instagram, "has_login", bool)
    web.update(post=picture_part("large"), files={"large": picture("JPEG")}, links={share: POST}, blocked=["the login"])
    assert names(instagram.download_instagram(share, str(tmp_path)), tmp_path) == ["1/picture.jpg"]
    assert any(f"/media/{instagram.shortcode_to_media_id('BsOGulcndj-')}/info/" in url for url in web["addresses"])


def test_a_video_over_three_minutes_is_not_downloaded(web, tmp_path):
    web.update(post=video_part("long", seconds=181.5), files={"long": MP4})
    with pytest.raises(instagram.VideoTooLongError) as error:
        instagram.download_instagram(POST, str(tmp_path))
    assert error.value.files == []
    assert web["asked"] == ["website"]
    assert "long" not in web["addresses"]

    web["post"] = video_part("long", seconds=180.6)  # "3 minutes"
    assert names(instagram.download_instagram(POST, str(tmp_path)), tmp_path) == ["1/video.mp4"]


def test_the_short_parts_of_a_post_still_come(web, tmp_path):
    parts = [picture_part("one"), video_part("long", seconds=400), video_part("short")]
    web.update(post={"carousel_media": parts}, files={"one": picture("JPEG"), "long": MP4, "short": MP4})
    with pytest.raises(instagram.VideoTooLongError) as error:
        instagram.download_instagram(POST, str(tmp_path))
    assert names(error.value.files, tmp_path) == ["1/picture.jpg", "3/video.mp4"]


def test_ytdlp_stops_before_it_downloads_a_long_reel(web, tmp_path, monkeypatch):
    def run_ytdlp(url, folder, match_filter, **options):
        match_filter({"duration": web["seconds"]}, incomplete=False)
        return "reel.mp4"

    monkeypatch.setattr(instagram.ytdlp, "run", run_ytdlp)
    assert instagram.download_instagram(REEL, str(tmp_path)) == ["reel.mp4"]
    web["seconds"] = 200
    with pytest.raises(instagram.VideoTooLongError):
        instagram.download_instagram(REEL, str(tmp_path))
    assert web["asked"] == []


def test_the_length_is_checked_afterwards_when_nobody_said_it(web, tmp_path):
    web.update(ytdlp="reel.mp4", seconds=200)
    with pytest.raises(instagram.VideoTooLongError):
        instagram.download_instagram(REEL, str(tmp_path))
    web["seconds"] = 0  # could not be found out
    assert instagram.download_instagram(REEL, str(tmp_path)) == ["reel.mp4"]
