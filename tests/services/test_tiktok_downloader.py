"""TikTok: videos without the watermark, and photo posts. The internet is replaced by small pretend websites."""

import io
import os

import httpx
import pytest
from PIL import Image

from app.features.downloads import tiktok
from app.features.downloads.common import extract_single_valid_video_url, read_video_link

VIDEO = "https://www.tiktok.com/@user/video/7390011223344556677"
PHOTOS = "https://www.tiktok.com/@user/photo/7390011223344556677"
MP4 = b"\x00\x00\x00\x20ftypmp42" + b"\x00" * 4000


def picture(kind):
    file = io.BytesIO()
    Image.effect_noise((80, 80), 90).convert("RGB").save(file, kind)
    return file.getvalue()


@pytest.fixture
def web(monkeypatch, tmp_path):
    """The pretend tikwm.com: web["answers"] are its answers in their order, web["files"] the files it has."""
    site = {"answers": [], "files": {}, "asked": []}

    def answer(request):
        site["asked"].append(str(request.url))
        if request.url.path == "/api/":
            return httpx.Response(200, json=site["answers"].pop(0))
        content = site["files"].get(str(request.url))
        if content == "no connection":
            raise httpx.ConnectError("no connection")
        return httpx.Response(200, content=content) if content else httpx.Response(404)

    real_client = httpx.Client
    monkeypatch.setattr(tiktok.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(tiktok, "ensure_whatsapp_compatible_mp4", lambda path, folder: path)
    monkeypatch.setattr(tiktok, "get_residential_proxy_url", lambda: None)
    monkeypatch.setattr(tiktok, "TIKWM_WAIT", 0)
    return site


@pytest.fixture
def ytdlp(monkeypatch):
    """The pretend yt-dlp: it finds the format ytdlp["info"], or nothing at all when there is no info."""
    program = {"info": None, "asked": []}

    class YoutubeDL:
        def __init__(self, options):
            self.path = options["outtmpl"].replace("%(ext)s", "mp4")

        def __enter__(self):
            return self

        def __exit__(self, *problem):
            return False

        def extract_info(self, url, download):
            program["asked"].append(url)
            if not program["info"]:
                raise RuntimeError("Unsupported URL")
            with open(self.path, "wb") as file:
                file.write(MP4)
            return program["info"]

    monkeypatch.setattr("yt_dlp.YoutubeDL", YoutubeDL)
    return program


def names(paths):
    return [os.path.basename(path) for path in paths]


@pytest.mark.parametrize("link", [
    "https://www.tiktok.com/@creator/video/7390011223344556677?is_from_webapp=1&sender_device=pc",
    "https://www.tiktok.com/@creator/photo/7390011223344556677?is_from_webapp=1",
    "https://vm.tiktok.com/ZM6abc123/",
    "https://vt.tiktok.com/ZS9xyz789/",
    "https://m.tiktok.com/v/7390011223344556677.html",
    "https://www.tiktok.com/t/ZT8abc123/",
])
def test_links_we_know(link):
    clean = link.split("?")[0].rstrip("/")
    assert read_video_link(link) == ("tiktok", clean)
    for word in ("-download", "-حملها"):
        assert extract_single_valid_video_url(f"{word} {link}", is_group=True) == clean


def test_the_page_of_a_person_is_not_a_video():
    assert read_video_link("https://www.tiktok.com/@creator") == ("", "")


def test_which_formats_have_the_watermark():
    has_watermark = tiktok._is_watermarked_info
    assert has_watermark({"format_note": "Download video with watermark"})
    assert has_watermark({"format_id": "download_addr-0"})
    assert not has_watermark({"format_note": "No Watermark (540p)", "format_id": "h264_540p_0"})
    assert not has_watermark({"format_note": "hd_no_watermark", "format_id": "bytevc1"})


def tiktok_format(name, width, megabytes, codec=None, note=None):
    return {
        "format_id": name, "width": width, "height": width * 16 // 9, "format_note": note, "ext": "mp4",
        "vcodec": codec or ("h264" if "h264" in name else "h265"), "acodec": "aac",
        "filesize": int(megabytes * 1024 * 1024) if megabytes else None, "url": "https://cdn.example/v.mp4",
    }  # fmt: skip


WATERMARKED = tiktok_format("download", 720, None, "h264", "watermarked")
READY = tiktok_format("h264_540p_1071120-0", 576, 3.1)


@pytest.mark.parametrize("formats, chosen", [
    # A short video: 720p. The sharper one takes twice as long, and WhatsApp's own "HD" is not sharper either.
    ([WATERMARKED, READY, ("bytevc1_720p_640712-0", 720, 1.9), ("bytevc1_1080p_1094429-0", 1080, 3.2)], 2),
    # A long one: the version that is ready at once.
    ([WATERMARKED, READY, ("bytevc1_720p_640712-0", 720, 19), ("bytevc1_1080p_1094429-0", 1080, 32)], 1),
    # Both are equally sharp: no work for nothing.
    ([READY, ("bytevc1_540p_668450-0", 576, 1.7)], 0),
    # A sharp version that is ready at once is the best of all.
    ([READY, ("h264_720p_1500000-0", 720, 4), ("bytevc1_720p_640712-0", 720, 1.9)], 1),
    # Too big for WhatsApp.
    ([READY, ("h264_1080p_9000000-0", 1080, 60)], 0),
    # Nothing else is there.
    ([("bytevc1_1080p_1094429-0", 1080, 30)], 0),
    ([WATERMARKED], 0),
])
def test_which_version_of_a_video_is_downloaded(formats, chosen):
    import yt_dlp

    formats = [dict(f) if isinstance(f, dict) else tiktok_format(*f) for f in formats]
    wanted = formats[chosen]["format_id"]
    post = {"id": "1", "title": "x", "extractor": "TikTok", "webpage_url": VIDEO, "formats": formats}
    with yt_dlp.YoutubeDL({"format": tiktok.FORMATS, "quiet": True, "simulate": True}) as program:
        assert program.process_ie_result(post, download=False)["format_id"] == wanted


def test_a_video_without_the_watermark_comes_from_ytdlp(web, ytdlp, tmp_path):
    ytdlp["info"] = {"format_note": "No Watermark", "format_id": "h264_540p"}
    assert names(tiktok.download_tiktok(VIDEO, str(tmp_path))) == ["tiktok_ytdlp.mp4"]
    assert web["asked"] == []


def test_with_the_watermark_the_other_website_is_asked(web, ytdlp, tmp_path):
    ytdlp["info"] = {"format_note": "Watermarked", "format_id": "download_addr-0"}
    web["answers"] = [{"code": 0, "data": {"hdplay": "https://cdn.example/hd.mp4", "wmplay": "https://cdn.example/wm.mp4"}}]
    web["files"] = {"https://cdn.example/hd.mp4": MP4}
    assert names(tiktok.download_tiktok(VIDEO, str(tmp_path))) == ["tiktok_hdplay.mp4"]


def test_a_video_that_is_too_big_is_taken_in_the_smaller_version(web, ytdlp, tmp_path, monkeypatch):
    monkeypatch.setattr(tiktok, "MAX_VIDEO_BYTES", 5000)
    web["answers"] = [{"code": 0, "data": {"hdplay": "/video/hd.mp4", "play": "/video/small.mp4"}}]
    web["files"] = {"https://www.tikwm.com/video/hd.mp4": MP4 * 2, "https://www.tikwm.com/video/small.mp4": MP4}
    assert names(tiktok.download_tiktok(VIDEO, str(tmp_path))) == ["tiktok_play.mp4"]


def test_a_version_that_does_not_arrive_is_replaced_by_the_other_one(web, ytdlp, tmp_path):
    web["answers"] = [{"code": 0, "data": {"hdplay": "/video/hd.mp4", "play": "/video/small.mp4"}}]
    web["files"] = {
        "https://www.tikwm.com/video/hd.mp4": "no connection", "https://www.tikwm.com/video/small.mp4": MP4,
    }  # fmt: skip
    assert names(tiktok.download_tiktok(VIDEO, str(tmp_path))) == ["tiktok_play.mp4"]


def test_a_long_video_is_taken_in_the_version_that_is_ready_at_once(web, ytdlp, tmp_path):
    post = {"hdplay": "/video/hd.mp4", "play": "/video/ready.mp4", "hd_size": 20 * 1024 * 1024}
    web["answers"] = [{"code": 0, "data": post}]
    web["files"] = {f"https://www.tikwm.com/video/{name}.mp4": MP4 for name in ("hd", "ready")}
    assert names(tiktok.download_tiktok(VIDEO, str(tmp_path))) == ["tiktok_play.mp4"]


def test_too_many_questions_at_once_are_repeated(web, ytdlp, tmp_path):
    busy = {"code": -1, "msg": "Free Api Limit: 1 request/second."}
    web["answers"] = [busy, busy, {"code": 0, "data": {"play": "https://cdn.example/v.mp4"}}]
    web["files"] = {"https://cdn.example/v.mp4": MP4}
    assert names(tiktok.download_tiktok(VIDEO, str(tmp_path))) == ["tiktok_play.mp4"]


def test_a_photo_post_gives_its_pictures_and_not_its_music(web, ytdlp, tmp_path):
    links = [f"https://cdn.example/{n}" for n in (1, 2, 3)]
    web["answers"] = [{"code": 0, "data": {"images": links, "play": "https://cdn.example/music.mp3"}}]
    web["files"] = {links[0]: picture("JPEG"), links[2]: picture("WEBP")}  # the second one is missing
    files = tiktok.download_tiktok(PHOTOS, str(tmp_path))
    assert names(files) == ["tiktok_01.jpg", "tiktok_03.jpg"]
    assert [Image.open(path).format for path in files] == ["JPEG", "JPEG"]
    assert ytdlp["asked"] == []  # yt-dlp cannot read photo posts


def test_a_post_that_nobody_can_read(web, ytdlp, tmp_path):
    web["answers"] = [{"code": -1, "msg": "Url parsing is failed! Please check url."}]
    assert tiktok.download_tiktok(VIDEO, str(tmp_path)) == []
    assert len(ytdlp["asked"]) == 1 and len(web["asked"]) == 1
