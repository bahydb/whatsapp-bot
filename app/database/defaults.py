"""What a new database contains: the usual settings. There are no custom commands and no files in it."""

from app.core.config import DEFAULT_ADMIN_PHONE, DEFAULT_STICKER_PACK_AUTHOR, DEFAULT_WAHA_DASHBOARD_URL

# Words of the Hijazi dialect, so the transcription writes them the way they are spoken.
DEFAULT_HIJAZI_STARTER_VOCAB = (
    "دحين, ايش, إيش, حق مين, يا واد, مرّه, مره, عشانه, عشان كذا, سوي كذا, كيفك, تمام, "
    "دقيقة, بالله, ترى, خلينا, دوبي, دوبك, اشبك, إشبك, اشفيكم, ماني, من جد, ابغا, ابغى, "
    "ما ابغى, مو كذا, ولا يهمك, على بالي, هرجة, يهرج, افهمك, روّق, سيبك, يا غالي, هلا والله, "
    "يسعدك, يعطيك العافية, ما تقصر, وشلونك, وش مسوي, ابشر, أبشر, تكفى, ودي, يا سيدي, "
    "يا شيخ, قوام, دغري, حقنا, حقهم, ليه كذا, ايش الهرجة, يا قلبي, حياك الله, سم, "
    "طال عمرك, فداك, تسلم, الله يسلمك, ما عليك زود, لا تشيل هم, اصبر, اسمعني, الله يهديك, "
    "ساهر, يقولون, متوقعين, أمطار, يالله بالخير, يا الله بالخير, أقول لك, وش عندك, ما دريت, "
    "السالفة, علومك, أخبارك, شايف كيف, قاعد, تتوقع, يتوقعون, عسى خير, الله يستر, "
    "ما شاء الله, تبارك الله, إن شاء الله"
)

DEFAULT_SETTINGS = {
    "waha_dashboard_url": DEFAULT_WAHA_DASHBOARD_URL,
    "bot_enabled": "1",
    "cooldown_seconds": "3",
    "admin_phone_number": DEFAULT_ADMIN_PHONE,
    "group_addition_alert": "1",
    "right_hand_numbers": "",
    # Downloads
    "download_platform_tiktok": "1",
    "download_platform_instagram": "1",
    "download_platform_youtube": "1",
    "download_platform_twitter": "1",
    "video_download_admin_only": "0",
    "twitter_translate_model": "gemini-3-flash-preview",
    "youtube_cookie_status": "missing",
    "youtube_consecutive_failures": "0",
    # Texts that can be changed in the dashboard
    "kick_response_template": "@{mention} kicked",
    "ban_response_template": "@{mention} banned",
    "unban_response_template": "@{mention} unbanned",
    # Stickers
    "sticker_pack_name": "",
    "sticker_pack_author": DEFAULT_STICKER_PACK_AUTHOR,
    "sticker_sound_flag": "ص",
    "sticker_rights_flag": "ح",
    "sticker_cutout_flag": "ش",
    "sticker_quality": "80",
    "sticker_blur_enabled": "1",
    "sticker_max_duration": "60",
    "sticker_max_bytes": "980000",
    # Transcription and summaries (Gemini)
    "gemini_api_key": "",
    "gemini_transcribe_model": "gemini-3-flash-preview",
    "gemini_merge_model": "gemini-3-flash-preview",
    "gemini_max_rpm": "15",
    "transcribe_admin_only": "0",
    "transcribe_max_audio_seconds": "600",
    "transcribe_single_max_seconds": "60",
    "transcribe_chunk_seconds": "55",
    "transcribe_max_concurrency": "3",
    "transcribe_dual_mode": "triple",
    "transcribe_judge_model": "gemini-3-flash-preview",
    "transcribe_judge_audio_enabled": "1",
    "transcribe_judge_max_audio_sec": "90",
    "transcribe_similarity_threshold": "0.90",
    "transcribe_dialect_vocab": DEFAULT_HIJAZI_STARTER_VOCAB,
    "summary_admin_only": "0",
    "summary_max_media_seconds": "1800",
    "summary_user_limit": "1",
    "summary_user_window_minutes": "10",
    # Alerts about new support tickets
    "ticket_alerts_enabled": "1",
    "ticket_alert_numbers": "",
}
