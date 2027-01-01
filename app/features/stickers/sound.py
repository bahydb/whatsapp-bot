"""The sound of a sticker: taken from a video, or from somebody else's sound sticker."""

import base64
import hashlib
import hmac
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

import httpx

from app.features.stickers.limits import get_animated_sticker_max_duration
from app.features.stickers.media_info import has_audio_stream

logger = logging.getLogger("stickers")

MAX_SOUND_BYTES = 1_000_000


def sound_hash(ogg: bytes) -> str:
    """WhatsApp compares this value with the one written inside the sticker."""
    return base64.b64encode(hashlib.sha256(ogg).digest()).decode("ascii")


@dataclass
class Sound:
    ogg: bytes
    seconds: float
    sha256: str

    def for_waha(self) -> Dict[str, Any]:
        """Returns the sound the way WAHA wants it when a sticker is sent."""
        return {
            "data": base64.b64encode(self.ogg).decode("ascii"),
            "mimetype": "audio/ogg; codecs=opus",
            "duration": max(1, round(self.seconds or 1)),
        }


def _to_ogg(source: str, seconds: float, bitrate: str) -> Optional[bytes]:
    """Turns the first seconds of a file into the small sound format of WhatsApp."""
    with tempfile.TemporaryDirectory() as folder:
        target = os.path.join(folder, "sound.ogg")
        command = [
            shutil.which("ffmpeg") or "ffmpeg", "-y", "-i", source, "-t", f"{seconds:.2f}",
            "-vn", "-ac", "1", "-ar", "48000", "-c:a", "libopus", "-b:a", bitrate, "-f", "ogg", target,
        ]
        try:
            subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
            with open(target, "rb") as file:
                ogg = file.read()
        except (OSError, subprocess.SubprocessError) as e:
            logger.warning("Could not make the sound of the sticker: %s", e)
            return None
    return ogg if ogg.startswith(b"OggS") and len(ogg) <= MAX_SOUND_BYTES else None


def _playable_seconds(seconds: float) -> float:
    longest = get_animated_sticker_max_duration()
    return max(0.5, min(longest, float(seconds or longest)))


def extract_sticker_audio_ogg(video_path: str, duration_seconds: float) -> Optional[bytes]:
    """Returns the sound of a video, as long as the sticker, or None when it is silent."""
    if not has_audio_stream(video_path):
        return None
    seconds = _playable_seconds(duration_seconds)
    return _to_ogg(video_path, seconds, "24k" if seconds > 30 else "32k")


def trim_sound(sound: Sound, seconds: float) -> Sound:
    """Cuts the end off, for a sticker that became shorter. Keeps the old sound if that fails."""
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "long.ogg")
        with open(source, "wb") as file:
            file.write(sound.ogg)
        ogg = _to_ogg(source, _playable_seconds(seconds), "32k")
    return Sound(ogg, seconds, sound_hash(ogg)) if ogg else sound


def decrypt_whatsapp_sticker_audio(details: Dict[str, Any]) -> Optional[Tuple[bytes, str]]:
    """
    Downloads the sound of a sound sticker from WhatsApp and unlocks it with the key from the
    message. Returns (sound, its hash), or None when it is gone.
    """
    from cryptography.hazmat.primitives import hashes, padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    path = (details.get("directPath") or "").strip()
    url = (details.get("deprecatedMms3Url") or "").strip() or (path and f"https://mmg.whatsapp.net{path}")
    if not url or not details.get("mediaKey"):
        return None
    try:
        keys = HKDF(hashes.SHA256(), 112, None, b"WhatsApp Audio Keys").derive(base64.b64decode(details["mediaKey"]))
        iv, cipher_key, mac_key = keys[:16], keys[16:48], keys[48:80]

        answer = httpx.get(url, timeout=20.0, follow_redirects=True)
        if answer.status_code != 200 or len(answer.content) <= 16:
            return None
        body, mac = answer.content[:-10], answer.content[-10:]
        if not hmac.compare_digest(mac, hmac.new(mac_key, iv + body, hashlib.sha256).digest()[:10]):
            logger.warning("The sound of the sticker is damaged")
            return None

        decryptor = Cipher(algorithms.AES(cipher_key), modes.CBC(iv)).decryptor()
        unpadder = padding.PKCS7(128).unpadder()
        ogg = unpadder.update(decryptor.update(body) + decryptor.finalize()) + unpadder.finalize()
        if details.get("filehash") not in (None, "", sound_hash(ogg)):
            logger.warning("The sound of the sticker is not the expected one")
            return None
        return ogg, sound_hash(ogg)
    except Exception as e:
        logger.warning("Could not unlock the sound of the sticker: %s", e)
        return None
