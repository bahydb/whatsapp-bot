"""
Downloads the videos of an X (Twitter) post.

First it asks the public syndication address for the post's MP4 links and tries them
from best quality down, skipping any file over the WhatsApp size limit. If none of
those links work it asks yt-dlp to download the post instead. (Since December 2026 X often
refuses the first way with "403 Forbidden", so yt-dlp has to know everything too.)
"""

import logging
import os
import urllib.request
from typing import List, Optional, Tuple

from app.features.downloads.common import MAX_VIDEO_BYTES, ensure_whatsapp_compatible_mp4
from app.features.downloads.twitter_caption import clean_tweet_caption
from app.features.downloads.twitter_media import _check_and_fetch_twitter_all_media_variants_with_text
from app.features.downloads.ytdlp import open_ytdlp

logger = logging.getLogger("video_downloader.twitter")


def _probe_content_length(url: str, timeout: int = 6) -> Optional[int]:
    """Probes Content-Length via HTTP HEAD; returns positive byte size or None."""
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = getattr(resp, "headers", None)
            raw_len = headers.get("Content-Length") if headers else None
            if raw_len is not None:
                size = int(raw_len)
                return size if size > 0 else None
    except Exception:
        pass
    return None


def _stream_download_under_limit(url: str, dest_path: str, max_bytes: int, timeout: int = 30) -> Tuple[bool, int]:
    """
    Streams an MP4 download to dest_path, aborting early if written bytes exceed max_bytes.
    Supports both chunked read(n) and zero-arg mocked read().
    Returns (success_under_limit, bytes_written).
    """
    written = 0
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest_path, "wb") as f:
        while True:
            try:
                chunk = r.read(262144)
                single_read = False
            except TypeError:
                # Tests and simple streams may only support read() with no size.
                chunk = r.read()
                single_read = True
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                break
            f.write(chunk)
            if single_read:
                break

    if written > max_bytes or written <= 1000:
        try:
            if os.path.exists(dest_path):
                os.remove(dest_path)
        except OSError:
            pass
        return False, written
    return True, written


def _download_twitter_videos_with_ytdlp(url: str, output_dir: str) -> Tuple[List[str], Optional[str]]:
    """
    yt-dlp fallback that downloads all videos of a post. Returns them together with the text of the post.
    Each video is normalized inside its own subdirectory to avoid filename collisions.
    """
    ytdlp_dir = os.path.join(output_dir, "ytdlp_raw")
    os.makedirs(ytdlp_dir, exist_ok=True)
    out_tpl = os.path.join(ytdlp_dir, "tweet_%(autonumber)02d.%(ext)s")

    ydl_opts = {
        "format": (
            f"bestvideo[vcodec^=avc1][ext=mp4][filesize<={MAX_VIDEO_BYTES}]+bestaudio[ext=m4a]/"
            f"best[ext=mp4][filesize<={MAX_VIDEO_BYTES}]/"
            f"best[ext=mp4][filesize_approx<={MAX_VIDEO_BYTES}]/"
            "bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
        ),
        "merge_output_format": "mp4",
        "outtmpl": out_tpl,
        "max_filesize": MAX_VIDEO_BYTES,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": False,
        "socket_timeout": 20,
        "retries": 2,
    }
    text = None
    try:
        with open_ytdlp(ydl_opts) as ydl:
            post = ydl.extract_info(url, download=True) or {}
        first_video = next(iter(post.get("entries") or []), None) or post
        text = clean_tweet_caption(first_video.get("description"))
    except Exception as e:
        logger.warning(f"Twitter yt-dlp multi-video fallback error for {url}: {e}")

    raw_files = sorted(
        os.path.join(ytdlp_dir, fn)
        for fn in os.listdir(ytdlp_dir)
        if not fn.endswith((".part", ".ytdl", ".tmp"))
        and os.path.getsize(os.path.join(ytdlp_dir, fn)) > 1000
    )
    if not raw_files:
        logger.warning(f"Twitter yt-dlp fallback produced no files for {url}")
    results: List[str] = []
    for idx, raw_path in enumerate(raw_files, start=1):
        compat_dir = os.path.join(output_dir, f"ytdlp_compat_{idx}")
        os.makedirs(compat_dir, exist_ok=True)
        compat_path = ensure_whatsapp_compatible_mp4(raw_path, compat_dir)
        if compat_path and os.path.exists(compat_path) and os.path.getsize(compat_path) > 1000:
            results.append(compat_path)
    return results, text


def _download_twitter_variant(
    idx: int,
    total_items: int,
    v_idx: int,
    variant_urls: List[str],
    direct_url: str,
    vid_dir: str,
) -> Optional[str]:
    """Downloads one MP4 variant, returning the playable file path or None."""
    try:
        if len(variant_urls) > 1:
            cl = _probe_content_length(direct_url)
            if cl is not None and cl > MAX_VIDEO_BYTES:
                logger.info(
                    f"Skipping Twitter video {idx}/{total_items} variant {v_idx}/{len(variant_urls)} "
                    f"({cl / (1024 * 1024):.1f} MB > {MAX_VIDEO_BYTES / (1024 * 1024):.0f} MB limit), trying lower quality..."
                )
                return None

        logger.info(
            f"Downloading Twitter video {idx}/{total_items} (variant {v_idx}/{len(variant_urls)}) from CDN: {direct_url[:60]}..."
        )
        raw_path = os.path.join(vid_dir, f"twitter_direct_{idx}.mp4")
        ok, written = _stream_download_under_limit(direct_url, raw_path, MAX_VIDEO_BYTES)
        if not ok:
            if written > MAX_VIDEO_BYTES:
                logger.info(
                    f"Twitter video {idx}/{total_items} variant {v_idx}/{len(variant_urls)} exceeded "
                    f"{MAX_VIDEO_BYTES / (1024 * 1024):.0f} MB limit during stream, trying lower quality..."
                )
            else:
                logger.warning(
                    f"Twitter video {idx}/{total_items} variant {v_idx}/{len(variant_urls)} downloaded {written} bytes (invalid size)"
                )
            return None

        compat_path = ensure_whatsapp_compatible_mp4(raw_path, vid_dir)
        if compat_path and os.path.exists(compat_path):
            csize = os.path.getsize(compat_path)
            if 1000 < csize <= MAX_VIDEO_BYTES:
                return compat_path
            logger.warning(
                f"Transcoded Twitter video {idx}/{total_items} variant {v_idx}/{len(variant_urls)} "
                f"size {csize} invalid/over limit"
            )
    except Exception as e:
        logger.error(
            f"Failed direct download of Twitter video {idx}/{total_items} variant {v_idx}/{len(variant_urls)}: {e}"
        )
    return None


def download_twitter_videos_with_caption(url: str, output_dir: str) -> Tuple[List[str], Optional[str]]:
    """
    Downloads every video attached to an X (Twitter) post.
    Returns (video_paths, cleaned tweet text); ([], None) when the post has no video.
    """
    has_media, variant_lists, tweet_text = _check_and_fetch_twitter_all_media_variants_with_text(url)
    if not has_media:
        logger.info(f"Twitter status {url} has NO video media. Staying silent.")
        return [], None

    video_paths: List[str] = []
    total_items = len(variant_lists)
    for idx, variant_urls in enumerate(variant_lists, start=1):
        vid_dir = os.path.join(output_dir, f"vid_{idx}")
        os.makedirs(vid_dir, exist_ok=True)
        for v_idx, direct_url in enumerate(variant_urls, start=1):
            path = _download_twitter_variant(idx, total_items, v_idx, variant_urls, direct_url, vid_dir)
            if path:
                video_paths.append(path)
                break
        else:
            logger.warning(f"All {len(variant_urls)} CDN variants failed for Twitter video {idx}/{total_items}")

    if video_paths:
        return video_paths, tweet_text

    # No direct link worked, so let yt-dlp try.
    video_paths, text = _download_twitter_videos_with_ytdlp(url, output_dir)
    return video_paths, tweet_text or text
