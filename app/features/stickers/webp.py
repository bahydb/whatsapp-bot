"""
Reads and writes the WebP file format.

A WebP file is a row of blocks. Each block has a name of 4 letters, a size and its content:
ANMF is one frame of an animation, EXIF holds the sticker's name, VP8X says what is inside.
"""

from typing import Iterable, Iterator, Tuple

Block = Tuple[bytes, bytes]


def read_blocks(webp: bytes) -> Iterator[Block]:
    if webp[:4] != b"RIFF" or webp[8:12] != b"WEBP":
        return
    position = 12
    while position + 8 <= len(webp):
        size = int.from_bytes(webp[position + 4:position + 8], "little")
        yield webp[position:position + 4], webp[position + 8:position + 8 + size]
        position += 8 + size + size % 2


def join_blocks(blocks: Iterable[Block]) -> bytes:
    body = b"".join(
        name + len(content).to_bytes(4, "little") + content + b"\0" * (len(content) % 2) for name, content in blocks
    )
    return b"RIFF" + (4 + len(body)).to_bytes(4, "little") + b"WEBP" + body
