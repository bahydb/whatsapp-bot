"""
Reads the public data that X (Twitter) shows to websites that embed a post.
Finds the MP4 links of every video in the linked post, best quality first.
"""

import json
import logging
import math
import re
import subprocess
import urllib.request
from typing import List, Optional, Tuple

from app.features.downloads.twitter_caption import clean_tweet_caption

logger = logging.getLogger("video_downloader.twitter")


def get_twitter_token(tweet_id: str) -> str:
    """
    Computes syndication token for Twitter's public tweet-result API.
    Uses Node.js if available, with pure-Python float base-36 fallback.
    """
    try:
        res = subprocess.run(
            ["node", "-e", f'console.log(((Number("{tweet_id}") / 1e15) * Math.PI).toString(36).replace(/(0+|\\.)/g, ""))'],
            capture_output=True, text=True, timeout=3
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass

    # Pure Python base-36 fallback
    try:
        val = (float(tweet_id) / 1e15) * math.pi
        int_p = int(val)
        frac_p = val - int_p
        chars = '0123456789abcdefghijklmnopqrstuvwxyz'
        s = ''
        while int_p > 0:
            s = chars[int_p % 36] + s
            int_p //= 36
        if not s:
            s = '0'
        s += '.'
        for _ in range(16):
            frac_p *= 36
            d = int(frac_p)
            s += chars[d]
            frac_p -= d
        return re.sub(r'(0+|\.)', '', s)
    except Exception:
        return ""


def _ordered_mp4_urls(variants: List[dict]) -> List[str]:
    """Returns the MP4 links of one video, highest bitrate first, without duplicates."""
    mp4s = [
        v for v in variants
        if v.get('content_type') == 'video/mp4' and v.get('url')
    ]
    mp4s.sort(key=lambda x: x.get('bitrate', 0), reverse=True)
    ordered_urls: List[str] = []
    for v in mp4s:
        url = v.get('url')
        if url and url not in ordered_urls:
            ordered_urls.append(url)
    return ordered_urls


def _check_and_fetch_twitter_all_media_variants_with_text(url: str) -> Tuple[bool, List[List[str]], Optional[str]]:
    """
    Inspects tweet via Twitter Syndication API (strictly the linked tweet's mediaDetails,
    ignoring quoted tweets):
    Returns (has_video_media, mp4_variants_per_video, cleaned_tweet_text), where each item in
    mp4_variants_per_video is ordered highest-bitrate first so oversized variants can fall back cleanly.
    If tweet is text-only or photo-only, returns (False, [], None).
    """
    m = re.search(r'/status/(\d+)', url)
    if not m:
        return False, [], None
    tweet_id = m.group(1)

    token = get_twitter_token(tweet_id)
    features = ';'.join([
        'tfw_timeline_list:',
        'tfw_follower_count_sunset:true',
        'tfw_tweet_edit_backend:on',
        'tfw_refsrc_session:on',
        'tfw_fosnr_soft_interventions_enabled:on',
        'tfw_show_birdwatch_pivots_enabled:on',
        'tfw_show_business_verified_badge:on',
        'tfw_duplicate_scribes_to_settings:on',
        'tfw_use_profile_image_shape_enabled:on',
        'tfw_show_blue_verified_badge:on',
        'tfw_legacy_timeline_sunset:true',
        'tfw_show_gov_verified_badge:on',
        'tfw_show_business_affiliate_badge:on',
        'tfw_tweet_edit_frontend:on',
    ])
    api_url = f"https://cdn.syndication.twimg.com/tweet-result?id={tweet_id}&lang=en&token={token}&features={features}"

    try:
        req = urllib.request.Request(api_url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            if not data:
                return False, [], None
            cleaned_text = clean_tweet_caption(data.get('text'))
            media_details = data.get('mediaDetails', [])
            has_media = False
            media_variants: List[List[str]] = []
            seen_first_urls = set()
            for item in media_details:
                if 'video_info' in item and 'variants' in item['video_info']:
                    has_media = True
                    ordered_urls = _ordered_mp4_urls(item['video_info']['variants'])
                    if ordered_urls and ordered_urls[0] not in seen_first_urls:
                        seen_first_urls.add(ordered_urls[0])
                        media_variants.append(ordered_urls)
            if has_media and media_variants:
                return True, media_variants, cleaned_text
            if 'text' in data:
                return False, [], None
    except Exception as e:
        logger.warning(f"Syndication check failed for tweet {tweet_id}: {e}")

    # Indeterminate (e.g. syndication blocked)
    return True, [], None
