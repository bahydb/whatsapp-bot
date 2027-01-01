"""
Runs as its own process (see background.py): reads a picture from stdin and writes its main subject
to stdout as a transparent PNG, already cropped and scaled for a sticker. Writes nothing when the
picture has no clear subject.

There are two ways to find the subject:
- Drawings and logos on one plain colour: only that colour is removed (find_drawing).
- Everything else: an AI model (find_subject). It was made for photos and leaves holes in drawings.

Model: ISNet general-use by Xuebin Qin et al. (https://github.com/xuebinqin/DIS, an Apache-2.0
project). It runs on this server, so pictures are never sent to another company.
"""

import io
import sys
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image, ImageChops, ImageFilter, ImageOps

MODEL_PATH = Path(__file__).resolve().parents[3] / "models" / "isnet-general-use.onnx"
MODEL_SIZE = 1024
STICKER_SIZE = 512
MAX_SOURCE_SIZE = 2048
MIN_SUBJECT_SHARE = 0.005  # of the picture; less than this means nothing clear was found
NOISE = 16  # of 255; saving as JPEG makes a plain colour this uneven


def find_subject(picture: Image.Image) -> np.ndarray:
    """Returns a 1024x1024 map of how surely each point belongs to the main subject, from 0 to 1."""
    import onnxruntime as ort

    options = ort.SessionOptions()
    # The model runs once per process, so its memory pool would only waste memory.
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    session = ort.InferenceSession(str(MODEL_PATH), options, providers=["CPUExecutionProvider"])
    small = picture.resize((MODEL_SIZE, MODEL_SIZE), Image.Resampling.BILINEAR)
    pixels = np.asarray(small, np.float32) / 255 - 0.5
    return session.run(None, {session.get_inputs()[0].name: pixels.transpose(2, 0, 1)[None]})[0][0, 0]


def _widen(points: np.ndarray, distance: int) -> np.ndarray:
    """Adds all points up to `distance` away from the given ones."""
    while distance > 0:
        step = min(distance, 10)  # a wider blur would round single points down to nothing
        blurred = Image.fromarray(points.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(step))
        points = np.asarray(blurred) > 0
        distance -= step
    return points


def _spread(start: np.ndarray, free: np.ndarray) -> np.ndarray:
    """Returns the free points that connect to a start point through other free points."""
    reached = start & free
    for _ in range(100):  # normal pictures need about 5 rounds; the limit is for mazes
        before = np.count_nonzero(reached)
        for _ in range(2):
            for step in (1, -1):
                rows, free_rows = reached[::step], free[::step]
                for i in range(1, len(rows)):
                    rows[i] |= rows[i - 1] & free_rows[i]
            # Turned on its side, so that the next pass goes along the columns.
            reached, free = np.ascontiguousarray(reached.T), np.ascontiguousarray(free.T)
        if np.count_nonzero(reached) == before:
            break
    return reached


def _border(points: np.ndarray) -> np.ndarray:
    """Returns the points along the four sides of the picture."""
    return np.concatenate((points[0], points[-1], points[:, 0], points[:, -1]))


def _is_drawing(contrast: np.ndarray, plain: np.ndarray, outside: np.ndarray) -> bool:
    """Tells drawings and logos from the pictures that need the model."""
    if outside.all():
        return False
    # Without a clean step to the background, it is a soft shadow or something white on white.
    outline = ~outside & _widen(outside, 1)
    if _widen(contrast <= NOISE // 2, 5)[outline].mean() < 0.95:
        return False
    # Drawings have even areas and sharp lines. Photos change a little almost everywhere.
    levels = Image.fromarray(contrast)
    change = np.asarray(levels.filter(ImageFilter.MaxFilter(3))) - np.asarray(levels.filter(ImageFilter.MinFilter(3)))
    if ((change > 4) & (change < 64))[~outside & ~plain].mean() > 0.6:
        return False
    # A full rectangle is a picture with a frame around it.
    left, top, right, bottom = Image.fromarray(~outside).getbbox()
    return bool((~outside)[top:bottom, left:right].mean() <= 0.9)


def find_drawing(picture: Image.Image, alpha: Image.Image) -> Optional[np.ndarray]:
    """Returns a map like find_subject for a drawing or logo on one plain colour, or None for other pictures.

    Only the background around the drawing is removed. The same colour inside it stays, such as the
    white of an eye. `alpha` tells which parts of the picture are already transparent.
    """
    small = picture.copy()
    small.thumbnail((MODEL_SIZE, MODEL_SIZE), Image.Resampling.LANCZOS)
    pixels = np.asarray(small, np.int16)
    border = _border(pixels)
    background = np.median(border, axis=0)
    if (np.abs(border - background).max(axis=1) <= 4).mean() < 0.5:
        return None

    contrast = np.abs(pixels - background).max(axis=2).astype(np.uint8)
    clear = np.asarray(alpha.resize(small.size, Image.Resampling.BILINEAR)) < 250
    if _border(clear).mean() > 0.5:
        # A sticker that is already cut out stays as it is. Only photos and simple shapes, such as a
        # circle, can still have a background inside. Simple shapes have no gap in any row or column.
        framed = np.pad(clear, 1, constant_values=True)
        simple = all((np.count_nonzero(np.diff(framed, axis=i), axis=i) <= 2).mean() > 0.99 for i in (0, 1))
        return None if simple or not _is_drawing(contrast, clear, clear) else np.ones(clear.shape)
    contrast[clear] = 0  # round corners

    # Plain space around the picture connects everything that lies around the drawing. A side where the
    # drawing is cut off gets none, because its white shirt would be connected too. If it also reaches
    # the top, it was probably cropped to its exact size, and then left and right do need the space.
    small_gap, large_gap = max(small.size) // 110, max(small.size) // 28
    space = 2 * large_gap + 1
    drawn = contrast > NOISE
    below = 0 if drawn[-1].any() else space
    left = 0 if drawn[:, 0].any() and not drawn[:3].any() else space
    right = 0 if drawn[:, -1].any() and not drawn[:3].any() else space
    around = (space, below), (left, right)
    contrast = np.pad(contrast, around)
    start = np.pad(np.zeros_like(drawn), around, constant_values=True)
    plain = contrast <= NOISE
    outside = _spread(start, plain)
    if not _is_drawing(contrast, plain, outside):
        return None

    # The edge of a blurry picture reaches its full contrast only further inside. Made smaller, the
    # picture is sharp again, and there is no detail to lose.
    near = far = Image.fromarray(contrast).filter(ImageFilter.MaxFilter(5))
    for _ in range(4):
        far = far.filter(ImageFilter.MaxFilter(5))
    near, far = np.asarray(near), np.asarray(far)
    outline = ~outside & _widen(outside, 1)
    if (near[outline] / far[outline]).mean() < 0.7 and max(small.size) > 200:
        return find_drawing(small.reduce(2), alpha)

    # A white body can leak out through gaps in its outline. Small gaps are always closed. Larger ones
    # only if that brings back a big part, because the space beside an arm can look the same.
    for gap, growth in ((small_gap, 1), (large_gap, 1.25)):
        wide = ~_widen(~plain, gap)
        reached = _spread(start, wide)
        leaked = _spread(wide & ~reached, outside & ~_widen(reached, gap))
        if np.count_nonzero(~outside | leaked) >= growth * np.count_nonzero(~outside):
            outside &= ~leaked
    # Thin slivers of background between two strokes of the outline go away too.
    enclosed = plain & ~outside
    thick = _widen(~_widen(~enclosed, small_gap // 2), small_gap // 2)
    outside |= enclosed & ~thick & _widen(outside, small_gap)

    # Points at the edge are a mix of outline and background, so they become partly transparent. But never
    # more than the points further out: a thin outline protects what is behind it.
    mixed = np.clip((contrast - float(NOISE)) / (np.maximum(near, 2 * NOISE) - float(NOISE)), 0, 1)
    mixed = (mixed * 255).astype(np.uint8)
    subject, done = np.zeros_like(contrast), outside
    for _ in range(2):
        further_out = np.asarray(Image.fromarray(subject).filter(ImageFilter.MaxFilter(3)))
        wider = _widen(done, 1)
        subject = np.where(wider & ~done, np.maximum(mixed, further_out), subject)
        done = wider
    subject[~done] = 255
    return subject[space:space + small.height, left:left + small.width] / 255


def cut_out(image_bytes: bytes) -> bytes:
    """Returns the main subject as a transparent PNG, or b"" if there is no clear subject."""
    with Image.open(io.BytesIO(image_bytes)) as source:
        source.draft("RGB", (MAX_SOURCE_SIZE, MAX_SOURCE_SIZE))
        picture = ImageOps.exif_transpose(source).convert("RGBA")
    box = picture.getbbox()
    if not box:
        return b""
    # Photo stickers can have transparent bars, which would make the whole photo look like an object.
    picture = picture.crop(box)
    picture.thumbnail((MAX_SOURCE_SIZE, MAX_SOURCE_SIZE), Image.Resampling.LANCZOS)

    # Any other transparent part is shown to the model as plain grey.
    colours = Image.new("RGBA", picture.size, (128, 128, 128, 255))
    colours.alpha_composite(picture)
    colours = colours.convert("RGB")

    subject = find_drawing(colours, picture.getchannel("A"))
    if subject is None:
        # Drops faint leftovers of the background (below 0.3) but keeps soft edges such as hair.
        subject = np.clip((find_subject(colours) - 0.3) / 0.4, 0, 1)
    if (subject > 0.5).mean() < MIN_SUBJECT_SHARE:
        return b""

    alpha = Image.fromarray((subject * 255).astype(np.uint8)).resize(picture.size, Image.Resampling.LANCZOS)
    alpha = ImageChops.darker(alpha, picture.getchannel("A"))
    box = alpha.getbbox()
    if not box:
        return b""

    width, height = box[2] - box[0], box[3] - box[1]
    scale = STICKER_SIZE / max(width, height)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    colours = colours.resize(size, Image.Resampling.LANCZOS, box=box)
    alpha = alpha.resize(size, Image.Resampling.LANCZOS, box=box)

    # Soft edges still carry the old background's colour, which shows as an outline on a dark chat.
    # Blend them towards the colour of the subject next to them.
    sticker = colours.copy()
    sticker.putalpha(alpha)
    nearby = sticker.convert("RGBa").filter(ImageFilter.GaussianBlur(3)).convert("RGBA").convert("RGB")
    sticker = Image.composite(colours, nearby, alpha)
    sticker.putalpha(alpha)

    out = io.BytesIO()
    sticker.save(out, "PNG")
    return out.getvalue()


if __name__ == "__main__":
    sys.stdout.buffer.write(cut_out(sys.stdin.buffer.read()))
