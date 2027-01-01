"""Videos that WhatsApp cannot play are converted with the real ffmpeg. All others stay as they are."""

import json
import shutil
import subprocess

import pytest

from app.features.downloads import common
from app.features.downloads.common import ensure_whatsapp_compatible_mp4

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def make_video(path, size, *codec, sound=True):
    """A short test picture with a beep."""
    beep = ["-f", "lavfi", "-i", "sine=frequency=440:duration=0.5"] if sound else []
    picture = ["-f", "lavfi", "-i", f"testsrc=size={size}:rate=10:duration=0.5"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *picture, *beep, *codec, str(path)], check=True)
    return str(path)


def look(path):
    """Returns (codec, width, height) of the picture and the codec of the sound."""
    command = ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height", "-of", "json"]
    parts = json.loads(subprocess.run([*command, path], capture_output=True, check=True).stdout)["streams"]
    picture = next(part for part in parts if part["codec_type"] == "video")
    sound = next((part["codec_name"] for part in parts if part["codec_type"] == "audio"), None)
    return (picture["codec_name"], picture["width"], picture["height"]), sound


@pytest.mark.parametrize("size, becomes", [
    ("1080x1920", (720, 1280)),  # a phone video: at most 720 wide
    ("1920x1080", (1280, 720)),  # the same, but wide
    ("1080x2340", (590, 1280)),  # a very tall one
    ("320x240", (320, 240)),  # a small one is not blown up
    ("577x1023", (576, 1022)),  # H.264 needs even numbers
])
def test_other_kinds_of_video_become_h264_of_at_most_720p(tmp_path, size, becomes):
    raw = make_video(tmp_path / "raw.mkv", size, "-c:v", "ffv1", "-c:a", "libopus")
    result = ensure_whatsapp_compatible_mp4(raw, str(tmp_path))
    assert result.endswith("whatsapp_compatible.mp4")
    assert look(result) == (("h264", *becomes), "aac")


@pytest.mark.parametrize("sound", [True, False])
def test_a_video_that_whatsapp_can_play_is_not_converted(tmp_path, monkeypatch, sound):
    raw = make_video(tmp_path / "raw.mp4", "1080x1920", "-c:v", "libx264", "-pix_fmt", "yuv420p", sound=sound)
    asked = []
    real = common._run_ffmpeg
    monkeypatch.setattr(common, "_run_ffmpeg", lambda *a, **kw: asked.append(a[2:]) or real(*a, **kw))
    result = ensure_whatsapp_compatible_mp4(raw, str(tmp_path))
    assert asked == [("-c", "copy")]
    assert look(result) == (("h264", 1080, 1920), "aac" if sound else None)
    # The beginning ("moov") comes before the pictures ("mdat"), so WhatsApp can show the video at once.
    content = open(result, "rb").read()
    assert 0 < content.index(b"moov") < content.index(b"mdat")


def test_a_very_big_video_is_always_made_smaller(tmp_path, monkeypatch):
    raw = make_video(tmp_path / "raw.mp4", "1080x1920", "-c:v", "libx264", "-pix_fmt", "yuv420p")
    monkeypatch.setattr(common, "MAX_WITHOUT_CONVERTING", 1000)
    assert look(ensure_whatsapp_compatible_mp4(raw, str(tmp_path))) == (("h264", 720, 1280), "aac")


def test_a_broken_file_comes_back_unchanged(tmp_path):
    broken = tmp_path / "raw.mp4"
    broken.write_bytes(b"this is not a video " * 100)
    assert ensure_whatsapp_compatible_mp4(str(broken), str(tmp_path)) == str(broken)
    assert ensure_whatsapp_compatible_mp4(str(tmp_path / "missing.mp4"), str(tmp_path)).endswith("missing.mp4")
