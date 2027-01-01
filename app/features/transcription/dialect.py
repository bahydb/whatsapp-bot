"""Arabic dialect checks, text comparison, word list loading and reading Gemini answers."""

import difflib
import re
from typing import Any, List

from app.database import DEFAULT_HIJAZI_STARTER_VOCAB, get_setting

KNOWN_HALLUCINATION_INDICATORS = (
    "شاهر",
    "صاهر",
    "تارفين",
    "المسبت",
    "قلونا",
    "تقعينا",
    "مطاره",
    "يخلصلا",
    "هيا قلبي الثل",
)

_SOUND_TAGS = ("[صوت صفير]", "[موسيقى]", "[ضحك]", "[تصفيق]", "[غير واضح]")


def is_suspicious_transcript(text: str, duration: float = 0.0) -> bool:
    """True if the transcript is empty, a sound tag, has known hallucinations or is too short."""
    if not text or not text.strip():
        return True
    stripped = text.strip()
    if re.match(r"^\[.*\]$", stripped) or re.match(r"^\(.*\)$", stripped):
        return True
    if any(tag in stripped for tag in _SOUND_TAGS):
        return True
    if any(bad in stripped for bad in KNOWN_HALLUCINATION_INDICATORS):
        return True
    if duration >= 3.0 and len(stripped) < 4:
        return True
    return False


def normalize_arabic_for_comparison(text: str) -> str:
    """Strips diacritics, punctuation and spelling variants so two Arabic texts can be compared."""
    if not text:
        return ""
    cleaned = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", text)
    cleaned = re.sub(r"[إأآٱ]", "ا", cleaned)
    cleaned = re.sub(r"ة", "ه", cleaned)
    cleaned = re.sub(r"ى", "ي", cleaned)
    cleaned = re.sub(r"[^\w\s]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def calculate_text_similarity(a: str, b: str) -> float:
    """Normalized similarity ratio between two candidate transcripts (0.0 to 1.0)."""
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    norm_a = normalize_arabic_for_comparison(a)
    norm_b = normalize_arabic_for_comparison(b)
    if norm_a == norm_b:
        return 1.0
    return difflib.SequenceMatcher(None, norm_a, norm_b).ratio()


def is_arabic_script(text: str) -> bool:
    """True if the text contains meaningful Arabic speech rather than English or numbers."""
    if not text:
        return False
    arabic_chars = len(re.findall(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]", text))
    if arabic_chars >= 4:
        return True
    latin_chars = len(re.findall(r"[a-zA-Z]", text))
    return arabic_chars >= 2 and arabic_chars >= latin_chars


def get_dialect_vocab_list() -> List[str]:
    """Combines custom dialect terms from settings with the built-in Hijazi starter list."""
    raw = get_setting("transcribe_dialect_vocab", "") or ""
    all_raw = (raw + ", " + DEFAULT_HIJAZI_STARTER_VOCAB) if raw.strip() else DEFAULT_HIJAZI_STARTER_VOCAB
    terms = [t.strip() for t in re.split(r"[\r\n,;]+", all_raw) if t.strip()]
    seen = set()
    clean = []
    for term in terms:
        if term not in seen:
            seen.add(term)
            clean.append(term)
    return clean


def extract_transcript_from_response(resp: Any) -> str:
    """Reads the transcript text out of a Gemini response, including candidate parts."""
    if not resp:
        return ""
    try:
        if hasattr(resp, "text") and resp.text and resp.text.strip():
            return resp.text.strip()
    except Exception:
        pass

    try:
        candidates = getattr(resp, "candidates", []) or []
        for cand in candidates:
            content = getattr(cand, "content", None)
            parts = getattr(content, "parts", []) or []
            texts = []
            for part in parts:
                audio_tx = getattr(part, "audio_transcription", None)
                if audio_tx and hasattr(audio_tx, "text") and audio_tx.text:
                    texts.append(audio_tx.text)
                elif hasattr(part, "text") and part.text:
                    texts.append(part.text)
            if texts:
                return " ".join(texts).strip()
    except Exception:
        pass
    return ""
