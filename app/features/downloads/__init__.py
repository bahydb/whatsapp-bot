"""
Downloads videos from YouTube Shorts, and videos and pictures from Instagram, X (Twitter) and TikTok.

- handler.py            answers the command and sends the files
- common.py             which links and words we accept; making a video that WhatsApp can play
- youtube.py, instagram.py, tiktok.py    one file for each site
- twitter.py            downloads the videos of an X (Twitter) post
- twitter_media.py      reads X's public data to find a post's video links
- twitter_pictures.py   downloads the pictures of an X post
- twitter_caption.py    cleans and translates the text of an X post
- ytdlp.py              starts yt-dlp, the program behind most downloads
- ytdlp_update.py       keeps yt-dlp up to date

Logins, because some sites only show videos to people who are logged in:
- youtube_login.py      keeps the YouTube login alive
- youtube_cookies.py    saves the YouTube login
- youtube_health.py     counts failures and tells the owner
- youtube_browser.py    the browser on the dashboard for logging in to YouTube
- browser_processes.py  starts, watches and stops the programs of that browser
- browser_cookies.py    takes the cookies out of that browser
- instagram_login.py    saves the Instagram login and keeps it alive
"""

from app.features.downloads.handler import answer

__all__ = ["answer"]
