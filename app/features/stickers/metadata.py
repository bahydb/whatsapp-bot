"""Writes the pack name and the author inside a sticker. WhatsApp shows them when you tap on it."""

import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from typing import Optional

from PIL import Image

from app.features.stickers.webp import join_blocks, read_blocks

logger = logging.getLogger("stickers")

# Invisible, but not empty: with an empty name WhatsApp would show the old name of the sticker.
BLANK = "\u200B"


def has_whatsapp_metadata(webp: bytes) -> bool:
    return any(name == b"EXIF" and b"sticker-pack-id" in content for name, content in read_blocks(webp))


def webp_has_sound_metadata(webp: bytes) -> bool:
    """Does the sticker say that a sound belongs to it?"""
    return any(name == b"EXIF" and re.search(rb'"sound-sha256"\s*:\s*"\s*[^"\s]', content) for name, content in read_blocks(webp))


def build_whatsapp_exif(pack_name: str = "", author: str = "", sound_sha256: Optional[str] = None) -> bytes:
    """Returns the block in which WhatsApp looks for the name of a sticker."""
    pack_name, author = (pack_name or "").strip(), (author or "").strip()
    pack_id = re.sub(r"[^a-zA-Z0-9]", "", pack_name).lower() or "sticker"
    details = {
        "sticker-pack-id": f"com.{pack_id}.{uuid.uuid4().hex[:12]}",
        "sticker-pack-name": pack_name or BLANK,
        "sticker-pack-publisher": author or BLANK,
        "emojis": ["🤖"],
    }
    if sound_sha256:
        details["sound-sha256"] = sound_sha256
    text = json.dumps(details, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # A tiny TIFF file with one entry (0x5741, used by WhatsApp) whose content starts at byte 22.
    header = b"II*\0" + b"\x08\0\0\0" + b"\x01\0" + b"\x41\x57" + b"\x07\0"
    return header + len(text).to_bytes(4, "little") + b"\x16\0\0\0" + text


def _write_with_webpmux(webpmux: str, webp: bytes, exif: bytes) -> bytes:
    """Lets Google's own tool write the block."""
    with tempfile.TemporaryDirectory() as folder:
        source, clean, block, target = (os.path.join(folder, n) for n in ("in.webp", "clean.webp", "exif", "out.webp"))
        for path, content in ((source, webp), (block, exif)):
            with open(path, "wb") as file:
                file.write(content)
        if subprocess.run([webpmux, "-strip", "xmp", source, "-o", clean], capture_output=True).returncode != 0:
            clean = source
        subprocess.run([webpmux, "-set", "exif", block, clean, "-o", target], capture_output=True, check=True)
        with open(target, "rb") as file:
            return file.read()


def _write_ourselves(webp: bytes, exif: bytes) -> bytes:
    """Does the same without any extra tool."""
    blocks = [block for block in read_blocks(webp) if block[0] not in (b"EXIF", b"XMP ")]
    header = dict(blocks).get(b"VP8X")
    if header:
        flags = (header[0] & ~0x04) | 0x08  # no XMP, but EXIF
        header = bytes([flags]) + header[1:]
    else:
        with Image.open(io.BytesIO(webp)) as picture:
            has_alpha = picture.mode in ("RGBA", "LA") or "transparency" in picture.info
            width, height = ((side - 1).to_bytes(3, "little") for side in picture.size)
        header = bytes([0x18 if has_alpha else 0x08, 0, 0, 0]) + width + height
    others = [block for block in blocks if block[0] != b"VP8X"]
    return join_blocks([(b"VP8X", header), *others, (b"EXIF", exif)])


def inject_whatsapp_metadata(webp: bytes, pack_name: str = "", author: str = "", sound_sha256: Optional[str] = None) -> bytes:
    """Returns the sticker with this pack name and author. Any older name inside it is removed."""
    if not webp or webp[:4] != b"RIFF" or webp[8:12] != b"WEBP":
        return webp
    exif = build_whatsapp_exif(pack_name, author, sound_sha256)
    webpmux = shutil.which("webpmux")
    if webpmux:
        try:
            return _write_with_webpmux(webpmux, webp, exif)
        except (OSError, subprocess.SubprocessError) as e:
            logger.warning("webpmux did not work: %s", e)
    try:
        return _write_ourselves(webp, exif)
    except Exception as e:
        logger.warning("Could not write the name inside the sticker: %s", e)
        return webp
