"""Opening yt-dlp, the program behind most downloads."""

import time
from concurrent.futures import ThreadPoolExecutor

from app.features.downloads.ytdlp import open_ytdlp


def test_downloads_that_start_together_open_ytdlp_one_after_the_other(monkeypatch):
    """At the same time, its plugins would be loaded twice, and some of them would be missing afterwards."""
    opening, most = [], []

    class YoutubeDL:
        def __init__(self, options):
            opening.append(self)
            most.append(len(opening))
            time.sleep(0.02)
            opening.remove(self)

    monkeypatch.setattr("yt_dlp.YoutubeDL", YoutubeDL)
    with ThreadPoolExecutor(5) as people:
        list(people.map(open_ytdlp, [{}] * 5))
    assert most == [1] * 5
