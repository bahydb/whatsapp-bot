import io
import json
import os
import sys
import tempfile
import urllib.error
import types
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.features.downloads.handler import handle_video_download_command
from app.features.downloads.twitter import download_twitter_videos_with_caption
from app.features.downloads.twitter_caption import (
    clean_tweet_caption,
    is_pure_arabic_text,
    prepare_twitter_caption,
)
from app.features.downloads.twitter_media import _check_and_fetch_twitter_all_media_variants_with_text


class TestTwitterCaptions:
    def test_clean_tweet_caption_strips_tco_and_unescapes(self):
        raw = "Check this clip &amp; more! https://t.co/abc123XYZ   \nhttps://t.co/tail999"
        assert clean_tweet_caption(raw) == "Check this clip & more!"
        assert clean_tweet_caption("https://t.co/onlylink") is None

    def test_pure_arabic_fast_path(self):
        assert is_pure_arabic_text("مقطع جميل جداً ٢٠٢٦") is True
        assert is_pure_arabic_text("Hello world") is False
        assert is_pure_arabic_text("سلام دوستان گلم") is False

    @pytest.mark.anyio
    async def test_prepare_arabic_caption_keeps_original_without_gemini(self):
        with patch("app.features.transcription.gemini.create_gemini_client") as mock_cli:
            out = await prepare_twitter_caption("شاهد هذا الفيديو الرائع https://t.co/xyz123")
        assert out == "شاهد هذا الفيديو الرائع"
        mock_cli.assert_not_called()

    @pytest.mark.anyio
    async def test_prepare_non_arabic_non_english_translates_to_english_only(self):
        fake_resp = MagicMock()
        fake_resp.text = "Look at this amazing goal!"

        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = fake_resp

        class FakeLimiter:
            async def execute_with_retry(self, fn, **kwargs):
                return fn()

        fake_types = types.SimpleNamespace(GenerateContentConfig=lambda **kw: kw)
        fake_genai = types.SimpleNamespace(types=fake_types)

        with patch.dict(sys.modules, {"google": types.SimpleNamespace(genai=fake_genai), "google.genai": fake_genai}), \
             patch("app.features.transcription.gemini.create_gemini_client", return_value=fake_client), \
             patch("app.features.transcription.limits.get_rate_limiter", return_value=FakeLimiter()):
            out = await prepare_twitter_caption("Mira este golazo increible! https://t.co/123")

        assert out == "Look at this amazing goal!"

    @pytest.mark.anyio
    async def test_prepare_english_keep_original(self):
        fake_resp = MagicMock()
        fake_resp.text = "KEEP_ORIGINAL"

        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = fake_resp

        class FakeLimiter:
            async def execute_with_retry(self, fn, **kwargs):
                return fn()

        fake_types = types.SimpleNamespace(GenerateContentConfig=lambda **kw: kw)
        fake_genai = types.SimpleNamespace(types=fake_types)

        with patch.dict(sys.modules, {"google": types.SimpleNamespace(genai=fake_genai), "google.genai": fake_genai}), \
             patch("app.features.transcription.gemini.create_gemini_client", return_value=fake_client), \
             patch("app.features.transcription.limits.get_rate_limiter", return_value=FakeLimiter()):
            out = await prepare_twitter_caption("What a clean pass today https://t.co/abc")

        assert out == "What a clean pass today"

    @pytest.mark.anyio
    async def test_prepare_twitter_caption_404_model_fallback_succeeds(self):
        calls = []

        def fake_generate_content(model, contents, config):
            calls.append(model)
            if len(calls) == 1:
                raise RuntimeError("404 NOT_FOUND. This model is no longer available.")
            resp = MagicMock()
            resp.text = "Look at that goal from yesterday!"
            return resp

        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = fake_generate_content

        class FakeLimiter:
            async def execute_with_retry(self, fn, **kwargs):
                return fn()

        fake_types = types.SimpleNamespace(GenerateContentConfig=lambda **kw: kw)
        fake_genai = types.SimpleNamespace(types=fake_types)

        with patch.dict(sys.modules, {"google": types.SimpleNamespace(genai=fake_genai), "google.genai": fake_genai}), \
             patch("app.features.transcription.gemini.create_gemini_client", return_value=fake_client), \
             patch("app.features.transcription.limits.get_rate_limiter", return_value=FakeLimiter()):
            out = await prepare_twitter_caption("Mira este golazo de ayer! https://t.co/xyz")

        assert out == "Look at that goal from yesterday!"
        assert len(calls) >= 2

    @pytest.mark.anyio
    async def test_prepare_twitter_caption_all_models_fail_returns_original(self):
        def fake_generate_content(model, contents, config):
            raise RuntimeError("404 NOT_FOUND")

        fake_client = MagicMock()
        fake_client.models.generate_content.side_effect = fake_generate_content

        class FakeLimiter:
            async def execute_with_retry(self, fn, **kwargs):
                return fn()

        fake_types = types.SimpleNamespace(GenerateContentConfig=lambda **kw: kw)
        fake_genai = types.SimpleNamespace(types=fake_types)

        with patch.dict(sys.modules, {"google": types.SimpleNamespace(genai=fake_genai), "google.genai": fake_genai}), \
             patch("app.features.transcription.gemini.create_gemini_client", return_value=fake_client), \
             patch("app.features.transcription.limits.get_rate_limiter", return_value=FakeLimiter()):
            out = await prepare_twitter_caption("Bugün harika bir maçtı! https://t.co/tr")

        assert out == "Bugün harika bir maçtı!"


class TestTwitterMultiVideo:
    def test_syndication_extracts_all_videos_ignoring_photos_and_quoted_tweet(self):
        payload = {
            "text": "Three clips from tonight! https://t.co/abc",
            "mediaDetails": [
                {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/photo1.jpg"},
                {
                    "type": "video",
                    "video_info": {
                        "variants": [
                            {"content_type": "application/x-mpegURL", "url": "https://video.twimg.com/v1.m3u8"},
                            {"content_type": "video/mp4", "bitrate": 432000, "url": "https://video.twimg.com/v1_low.mp4"},
                            {"content_type": "video/mp4", "bitrate": 2176000, "url": "https://video.twimg.com/v1_hd.mp4"},
                        ]
                    },
                },
                {
                    "type": "video",
                    "video_info": {
                        "variants": [
                            {"content_type": "video/mp4", "bitrate": 832000, "url": "https://video.twimg.com/v2_sd.mp4"},
                            {"content_type": "video/mp4", "bitrate": 2176000, "url": "https://video.twimg.com/v2_hd.mp4"},
                        ]
                    },
                },
                {
                    "type": "video",
                    "video_info": {
                        "variants": [
                            {"content_type": "video/mp4", "bitrate": 1500000, "url": "https://video.twimg.com/v3_hd.mp4"},
                        ]
                    },
                },
            ],
            "quoted_tweet": {
                "text": "Quoted tweet",
                "mediaDetails": [
                    {
                        "type": "video",
                        "video_info": {
                            "variants": [
                                {"content_type": "video/mp4", "bitrate": 999999, "url": "https://video.twimg.com/quoted_should_be_ignored.mp4"},
                            ]
                        },
                    }
                ],
            },
        }

        class _FakeResp:
            def __init__(self, body: bytes):
                self._body = body

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("app.features.downloads.twitter_media.get_twitter_token", return_value="tok123"), \
             patch("urllib.request.urlopen", return_value=_FakeResp(json.dumps(payload).encode("utf-8"))):
            has_media, variants, cleaned = _check_and_fetch_twitter_all_media_variants_with_text("https://x.com/user/status/1234567890")

        assert has_media is True
        assert cleaned == "Three clips from tonight!"
        assert variants == [
            [
                "https://video.twimg.com/v1_hd.mp4",
                "https://video.twimg.com/v1_low.mp4",
            ],
            [
                "https://video.twimg.com/v2_hd.mp4",
                "https://video.twimg.com/v2_sd.mp4",
            ],
            [
                "https://video.twimg.com/v3_hd.mp4",
            ],
        ]

    def test_download_twitter_videos_isolates_per_video_subdirectories(self):
        fake_blobs = {
            "https://video.twimg.com/a.mp4": b"VIDEO_ONE_" * 150,
            "https://video.twimg.com/b.mp4": b"VIDEO_TWO_" * 150,
        }

        class _FakeURLResp:
            def __init__(self, url: str):
                self._bio = io.BytesIO(fake_blobs[url])

            def read(self):
                return self._bio.read()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=30):
            url = getattr(req, "full_url", req)
            return _FakeURLResp(url)

        def _fake_compat(raw_path: str, out_dir: str) -> str:
            final = os.path.join(out_dir, "whatsapp_compatible.mp4")
            with open(raw_path, "rb") as rf, open(final, "wb") as wf:
                wf.write(rf.read())
            return final

        with patch(
            "app.features.downloads.twitter._check_and_fetch_twitter_all_media_variants_with_text",
            return_value=(True, [[url] for url in fake_blobs], "Dual clips"),
        ), patch("urllib.request.urlopen", side_effect=_fake_urlopen), \
           patch("app.features.downloads.twitter.ensure_whatsapp_compatible_mp4", side_effect=_fake_compat), \
           tempfile.TemporaryDirectory() as td:
            paths, txt = download_twitter_videos_with_caption("https://x.com/u/status/111", td)
            assert txt == "Dual clips"
            assert len(paths) == 2
            assert paths[0] != paths[1]
            assert open(paths[0], "rb").read() == fake_blobs["https://video.twimg.com/a.mp4"]
            assert open(paths[1], "rb").read() == fake_blobs["https://video.twimg.com/b.mp4"]

    @pytest.mark.anyio
    async def test_handle_multi_video_tweet_sends_all_with_caption_and_counters(self):
        with tempfile.TemporaryDirectory() as td:
            v1 = os.path.join(td, "v1.mp4")
            v2 = os.path.join(td, "v2.mp4")
            v3 = os.path.join(td, "v3.mp4")
            open(v1, "wb").write(b"clip1")
            open(v2, "wb").write(b"clip2")
            open(v3, "wb").write(b"clip3")

            sent_calls = []

            async def _fake_send_video(**kwargs):
                sent_calls.append(kwargs)
                return {"status_code": 201}

            with patch("app.features.downloads.handler.download_twitter_videos_with_caption", return_value=([v1, v2, v3], "مقطع ثلاثي")), \
                 patch("app.whatsapp.send_video", new_callable=AsyncMock, side_effect=_fake_send_video), \
                 patch("app.features.downloads.handler.asyncio.sleep", new_callable=AsyncMock):
                ok = await handle_video_download_command(
                    text="-حملها https://x.com/u/status/222",
                    chat_id="group@g.us",
                    message_id="m222",
                    is_group=True,
                )

        assert ok is True
        assert len(sent_calls) == 3
        assert [c["filename"] for c in sent_calls] == ["video_1.mp4", "video_2.mp4", "video_3.mp4"]
        assert [c["file_bytes"] for c in sent_calls] == [b"clip1", b"clip2", b"clip3"]
        assert [c["caption"] for c in sent_calls] == ["مقطع ثلاثي", "(2/3)", "(3/3)"]

    @pytest.mark.anyio
    async def test_handle_two_video_tweet_without_text_uses_1_of_2_and_2_of_2(self):
        with tempfile.TemporaryDirectory() as td:
            v1 = os.path.join(td, "v1.mp4")
            v2 = os.path.join(td, "v2.mp4")
            open(v1, "wb").write(b"a1")
            open(v2, "wb").write(b"a2")

            sent_calls = []

            async def _fake_send_video(**kwargs):
                sent_calls.append(kwargs)
                return {"status_code": 201}

            with patch("app.features.downloads.handler.download_twitter_videos_with_caption", return_value=([v1, v2], None)), \
                 patch("app.database.get_setting", return_value=""), \
                 patch("app.whatsapp.send_video", new_callable=AsyncMock, side_effect=_fake_send_video), \
                 patch("app.features.downloads.handler.asyncio.sleep", new_callable=AsyncMock):
                ok = await handle_video_download_command(
                    text="-download https://x.com/u/status/333",
                    chat_id="966500000104@c.us",
                    message_id="m333",
                    is_group=False,
                )

        assert ok is True
        assert len(sent_calls) == 2
        assert [c["caption"] for c in sent_calls] == ["(1/2)", "(2/2)"]

    @pytest.mark.anyio
    async def test_handle_single_video_tweet_keeps_original_filename_and_caption(self):
        with tempfile.TemporaryDirectory() as td:
            v1 = os.path.join(td, "v1.mp4")
            open(v1, "wb").write(b"single")

            sent_calls = []

            async def _fake_send_video(**kwargs):
                sent_calls.append(kwargs)
                return {"status_code": 201}

            with patch("app.features.downloads.handler.download_twitter_videos_with_caption", return_value=([v1], "نص التغريدة")), \
                 patch("app.whatsapp.send_video", new_callable=AsyncMock, side_effect=_fake_send_video):
                ok = await handle_video_download_command(
                    text="-حملها https://x.com/u/status/444",
                    chat_id="966500000104@c.us",
                    message_id="m444",
                    is_group=False,
                )

        assert ok is True
        assert len(sent_calls) == 1
        assert sent_calls[0]["filename"] == "video.mp4"
        assert sent_calls[0]["caption"] == "نص التغريدة"

    def test_download_twitter_videos_skips_oversized_variant_and_picks_smaller_mp4(self):
        get_urls = []
        head_urls = []
        sizes = {
            "https://video.twimg.com/v_4k.mp4": 142_500_000,
            "https://video.twimg.com/v_1080.mp4": 54_200_000,
            "https://video.twimg.com/v_720.mp4": 12_800_000,
        }

        class _FakeHeadResp:
            def __init__(self, url: str):
                self.headers = {"Content-Length": str(sizes[url])}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class _FakeGetResp:
            def __init__(self):
                self._bio = io.BytesIO(b"SMALL_720P_MP4_" * 120)

            def read(self, n=-1):
                return self._bio.read(n)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=30):
            url = getattr(req, "full_url", req)
            method = getattr(req, "get_method", lambda: "GET")()
            if method == "HEAD":
                head_urls.append(url)
                return _FakeHeadResp(url)
            get_urls.append(url)
            return _FakeGetResp()

        def _fake_compat(raw_path: str, out_dir: str) -> str:
            final = os.path.join(out_dir, "whatsapp_compatible.mp4")
            with open(raw_path, "rb") as rf, open(final, "wb") as wf:
                wf.write(rf.read())
            return final

        variants = [[
            "https://video.twimg.com/v_4k.mp4",
            "https://video.twimg.com/v_1080.mp4",
            "https://video.twimg.com/v_720.mp4",
        ]]
        with patch(
            "app.features.downloads.twitter._check_and_fetch_twitter_all_media_variants_with_text",
            return_value=(True, variants, "Big 4K clip"),
        ), patch("urllib.request.urlopen", side_effect=_fake_urlopen), \
           patch("app.features.downloads.twitter.ensure_whatsapp_compatible_mp4", side_effect=_fake_compat), \
           tempfile.TemporaryDirectory() as td:
            paths, txt = download_twitter_videos_with_caption("https://x.com/u/status/555", td)
            assert txt == "Big 4K clip"
            assert len(paths) == 1
            assert head_urls == [
                "https://video.twimg.com/v_4k.mp4",
                "https://video.twimg.com/v_1080.mp4",
                "https://video.twimg.com/v_720.mp4",
            ]
            assert get_urls == ["https://video.twimg.com/v_720.mp4"]

    def test_download_twitter_videos_aborts_oversized_stream_and_falls_back(self):
        get_urls = []

        class _FakeHeadNoLen:
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class _FakeGetResp:
            def __init__(self, payload: bytes):
                self._bio = io.BytesIO(payload)

            def read(self, n=-1):
                return self._bio.read(n)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=30):
            url = getattr(req, "full_url", req)
            method = getattr(req, "get_method", lambda: "GET")()
            if method == "HEAD":
                return _FakeHeadNoLen()
            get_urls.append(url)
            if url.endswith("big.mp4"):
                return _FakeGetResp(b"X" * 8000)
            return _FakeGetResp(b"S" * 2000)

        def _fake_compat(raw_path: str, out_dir: str) -> str:
            final = os.path.join(out_dir, "whatsapp_compatible.mp4")
            with open(raw_path, "rb") as rf, open(final, "wb") as wf:
                wf.write(rf.read())
            return final

        variants = [[
            "https://video.twimg.com/big.mp4",
            "https://video.twimg.com/small.mp4",
        ]]
        with patch("app.features.downloads.twitter.MAX_VIDEO_BYTES", 5000), \
             patch(
                 "app.features.downloads.twitter._check_and_fetch_twitter_all_media_variants_with_text",
                 return_value=(True, variants, "Fallback clip"),
             ), \
             patch("urllib.request.urlopen", side_effect=_fake_urlopen), \
             patch("app.features.downloads.twitter.ensure_whatsapp_compatible_mp4", side_effect=_fake_compat), \
             tempfile.TemporaryDirectory() as td:
            paths, txt = download_twitter_videos_with_caption("https://x.com/u/status/666", td)
            assert txt == "Fallback clip"
            assert len(paths) == 1
            assert get_urls == [
                "https://video.twimg.com/big.mp4",
                "https://video.twimg.com/small.mp4",
            ]
            assert open(paths[0], "rb").read() == b"S" * 2000

    def test_the_text_comes_from_ytdlp_when_x_refuses_the_first_way(self):
        """Since December 2026 X answers "403 Forbidden" to the first way."""
        posts = {
            "one video": {"description": "Watch &amp; enjoy https://t.co/abc"},
            "several videos": {"entries": [{"description": "Watch &amp; enjoy https://t.co/abc"}, {"description": "Watch"}]},
        }
        for name, post in posts.items():
            class FakeProgram:
                def __init__(self, options): self.name = options["outtmpl"].replace("%(autonumber)02d.%(ext)s", "01.mp4")
                def __enter__(self): return self
                def __exit__(self, *args): return False
                def extract_info(self, url, download):
                    with open(self.name, "wb") as file:
                        file.write(b"video" * 500)
                    return post

            refused = urllib.error.HTTPError("https://cdn.syndication.twimg.com", 403, "Forbidden", {}, None)
            with patch("urllib.request.urlopen", side_effect=refused), patch("yt_dlp.YoutubeDL", FakeProgram), \
                 patch("app.features.downloads.twitter.ensure_whatsapp_compatible_mp4", side_effect=lambda path, folder: path), \
                 tempfile.TemporaryDirectory() as folder:
                paths, text = download_twitter_videos_with_caption("https://x.com/u/status/777", folder)
                assert (len(paths), text) == (1, "Watch & enjoy"), name

    @pytest.mark.anyio
    async def test_handle_video_download_alerts_admin_on_waha_send_video_error(self):
        with tempfile.TemporaryDirectory() as td:
            v1 = os.path.join(td, "v1.mp4")
            open(v1, "wb").write(b"clip1")

            with patch("app.features.downloads.handler.download_twitter_videos_with_caption", return_value=([v1], "caption")), \
                 patch(
                     "app.whatsapp.send_video",
                     new_callable=AsyncMock,
                     return_value={"status_code": 422, "data": {"message": "Use devlikeapro/waha:chrome"}},
                 ), \
                 patch("app.whatsapp.send_text", new_callable=AsyncMock) as mock_send_text:
                ok = await handle_video_download_command(
                    text="-download https://x.com/u/status/777",
                    chat_id="966500000104@c.us",
                    message_id="m777",
                    is_group=False,
                    is_admin=True,
                )

        assert ok is True
        mock_send_text.assert_awaited_once()
        sent_text = mock_send_text.call_args.kwargs["text"]
        assert "422" in sent_text
        assert "devlikeapro/waha:chrome" in sent_text
