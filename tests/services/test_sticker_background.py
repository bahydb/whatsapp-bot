"""The sticker letter ش: transparent (PNG-style) stickers without the background."""

import hashlib
import io
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from app.bot_texts import DEFAULT_HELP_AR, DEFAULT_HELP_EN
from app.database import create as db_create
from app.database import get_setting, init_db, set_setting
from app.features.stickers import background, background_worker
from app.features.stickers.handler import handle_sticker_command
from app.features.stickers.photo import make_static_sticker
from app.features.stickers.command import parse_sticker_command


def _bytes(image: Image.Image, fmt: str = "PNG", **options) -> bytes:
    out = io.BytesIO()
    image.save(out, fmt, **options)
    return out.getvalue()


def _photo(size=(600, 400)) -> Image.Image:
    """A red ball in front of a noisy green background."""
    noise = np.random.default_rng(1).integers(90, 160, (size[1], size[0], 3), np.uint8)
    noise[..., 0] = noise[..., 2] = 30
    image = Image.fromarray(noise)
    w, h = size
    ImageDraw.Draw(image).ellipse((w // 4, h // 4, w * 3 // 4, h * 3 // 4), fill=(220, 20, 20))
    return image


def _removed(size=(512, 340)) -> bytes:
    """What remove_background returns for _photo(): the ball alone."""
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(image).ellipse((0, 0, size[0] - 1, size[1] - 1), fill=(220, 20, 20, 255))
    return _bytes(image)


def _animated_webp() -> bytes:
    frames = [Image.new("RGBA", (512, 512), (c, 80, 180, 255)) for c in (40, 160)]
    return _bytes(frames[0], "WEBP", save_all=True, append_images=frames[1:], duration=100, loop=0)


def _open(sticker: dict) -> Image.Image:
    return Image.open(io.BytesIO(sticker["file_bytes"])).convert("RGBA")


@pytest.fixture
def chat():
    """Collects what would have been sent to WhatsApp."""
    sent = SimpleNamespace(stickers=[], texts=[])

    async def send_sticker(**kwargs):
        sent.stickers.append(kwargs)
        return {"status_code": 201}

    async def send_text(**kwargs):
        sent.texts.append(kwargs["text"])
        return {"status_code": 201}

    with patch("app.whatsapp.send_sticker", side_effect=send_sticker), \
         patch("app.whatsapp.send_text", side_effect=send_text):
        yield sent


async def _make_sticker(media: bytes, command: str = "-ستكرها ش", mimetype: str = "image/png", removed=None) -> Mock:
    """Replies to `media` with `command`; `removed` is what the background removal returns."""
    remove = Mock(return_value=removed)
    message = {"id": "cmd", "body": command, "replyTo": {"id": "photo", "mimetype": mimetype}}
    with patch("app.whatsapp.fetch_message_media_from_waha", new=AsyncMock(return_value=(media, mimetype))), \
         patch("app.features.stickers.handler.remove_background", remove):
        assert await handle_sticker_command(
            msg_payload=message, chat_id="1@g.us", message_id="cmd", command_text=command, is_group=True
        )
    return remove


class TestLetter:
    @pytest.mark.parametrize("text, sound, rights, custom", [
        ("-ستكرها ش", False, False, None),
        ("-لصقها ش", False, False, None),
        ("-sticker p", False, False, None),
        ("-s PNG", False, False, None),
        ("-ستكرها ش ح", False, True, None),
        ('-ستكرها ح "hello" ش', False, True, "hello"),
        ("-ستكرها ص ش", True, False, None),
    ])
    def test_understood_alone_and_with_the_other_letters(self, text, sound, rights, custom):
        parsed = parse_sticker_command(text, is_group=True)
        assert parsed.want_cutout is True
        assert (parsed.want_sound, parsed.want_rights, parsed.custom_rights) == (sound, rights, custom)

    def test_letter_can_be_changed_in_the_dashboard(self):
        original = get_setting("sticker_cutout_flag", "ش")
        try:
            set_setting("sticker_cutout_flag", "خلفية")
            assert parse_sticker_command("-ستكرها خلفية", is_group=True).want_cutout is True
            assert parse_sticker_command("-ستكرها ش", is_group=True) is None
        finally:
            set_setting("sticker_cutout_flag", original)


class TestStickerCommand:
    @pytest.mark.anyio
    async def test_photo_becomes_a_transparent_sticker(self, chat):
        await _make_sticker(_bytes(_photo()), '-ستكرها ش ح "hello"', removed=_removed())

        assert chat.texts == []
        sticker = _open(chat.stickers[0])
        assert sticker.size == (512, 512)
        assert sticker.getpixel((3, 3))[3] == 0
        assert sticker.getpixel((256, 256))[3] == 255
        assert b"hello" in chat.stickers[0]["file_bytes"]

    @pytest.mark.anyio
    async def test_existing_still_sticker_can_lose_its_background(self, chat):
        sticker = _bytes(_photo((512, 512)), "WEBP")
        remove = await _make_sticker(sticker, mimetype="image/webp", removed=_removed())

        remove.assert_called_once_with(sticker)
        assert _open(chat.stickers[0]).getpixel((3, 3))[3] == 0

    @pytest.mark.anyio
    @pytest.mark.parametrize("command, words", [("-ستكرها ش", "خلفية"), ("-sticker p", "background")])
    async def test_still_sends_a_sticker_when_nothing_can_be_cut_out(self, chat, command, words):
        await _make_sticker(_bytes(_photo((500, 500))), command, removed=None)

        assert len(chat.texts) == 1 and words in chat.texts[0]
        assert _open(chat.stickers[0]).getpixel((3, 3))[3] == 255

    @pytest.mark.anyio
    async def test_animated_sticker_keeps_its_background_with_a_notice(self, chat):
        remove = await _make_sticker(_animated_webp(), mimetype="image/webp", removed=_removed())

        remove.assert_not_called()
        assert len(chat.texts) == 1 and "الثابتة فقط" in chat.texts[0]
        assert Image.open(io.BytesIO(chat.stickers[0]["file_bytes"])).n_frames == 2

    @pytest.mark.anyio
    async def test_video_keeps_its_background_with_a_notice(self, chat):
        made = (_animated_webp(), None, {})
        with patch("app.features.stickers.handler.make_animated_sticker", return_value=made) as make:
            remove = await _make_sticker(b"\x00\x00\x00\x18ftypmp42" + b"0" * 20000, mimetype="video/mp4", removed=_removed())

        remove.assert_not_called()
        make.assert_called_once()
        assert len(chat.texts) == 1 and "الثابتة فقط" in chat.texts[0]
        assert len(chat.stickers) == 1

    @pytest.mark.anyio
    async def test_nothing_is_removed_without_the_letter(self, chat):
        remove = await _make_sticker(_bytes(_photo((500, 500))), "-ستكرها", removed=_removed())

        remove.assert_not_called()
        assert chat.texts == []
        assert _open(chat.stickers[0]).getpixel((3, 3))[3] == 255

    @pytest.mark.anyio
    async def test_cutout_never_gets_the_blurred_fill(self, chat):
        original = get_setting("sticker_blur_enabled", "1")
        try:
            set_setting("sticker_blur_enabled", "1")
            # The subject fills its whole crop, so nothing about it looks transparent.
            await _make_sticker(_bytes(_photo()), removed=_bytes(Image.new("RGBA", (512, 200), (220, 20, 20, 255))))
        finally:
            set_setting("sticker_blur_enabled", original)
        assert _open(chat.stickers[0]).getpixel((256, 20))[3] == 0


def test_soft_edges_keep_their_colour_and_transparency():
    image = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    image.paste((200, 200, 200, 128), (40, 40, 472, 472))

    with Image.open(io.BytesIO(make_static_sticker(_bytes(image), "", ""))) as sticker:
        r, g, b, a = sticker.convert("RGBA").getpixel((256, 256))
    assert a == pytest.approx(128, abs=3)
    assert (r, g, b) == pytest.approx((200, 200, 200), abs=8)


class TestCutOut:
    """The picture work around the AI model; `mask` stands in for the model's answer."""

    @staticmethod
    def _cut_out(image: Image.Image, mask, fmt: str = "PNG", **options):
        with patch.object(background_worker, "find_subject", side_effect=lambda picture: mask) as find:
            result = background_worker.cut_out(_bytes(image, fmt, **options))
        return (Image.open(io.BytesIO(result)) if result else None), find

    @staticmethod
    def _box_mask(left=0.25, top=0.25, right=0.75, bottom=0.75, rest=0.0):
        mask = np.full((1024, 1024), rest, np.float32)
        mask[int(top * 1024):int(bottom * 1024), int(left * 1024):int(right * 1024)] = 1
        return mask

    def test_crops_to_the_subject_at_sticker_size(self):
        cut, _ = self._cut_out(_photo((600, 400)), self._box_mask())
        assert cut.mode == "RGBA"
        assert cut.width == 512 and cut.height == pytest.approx(341, abs=8)
        assert cut.getpixel((256, 170)) == (220, 20, 20, 255)

    def test_faint_leftovers_are_dropped(self):
        cut, _ = self._cut_out(_photo((400, 400)), self._box_mask(rest=0.25))
        assert cut.getchannel("A").getpixel((256, 256)) == 255
        assert cut.size == (512, 512)
        clean, _ = self._cut_out(_photo((400, 400)), self._box_mask(rest=0.0))
        assert cut.tobytes() == clean.tobytes()

    @pytest.mark.parametrize("box, rest", [((0, 0, 0, 0), 0.02), ((0.5, 0.5, 0.52, 0.52), 0)], ids=["nothing", "tiny speck"])
    def test_picture_without_a_clear_subject(self, box, rest):
        cut, _ = self._cut_out(_photo(), self._box_mask(*box, rest=rest))
        assert cut is None

    def test_transparent_bars_are_trimmed_before_the_model_looks(self):
        sticker = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        sticker.paste(_photo((512, 300)), (0, 106))
        _, find = self._cut_out(sticker, self._box_mask())
        assert find.call_args.args[0].size == (512, 300)

    def test_transparent_parts_stay_transparent(self):
        sticker = _photo((512, 512)).convert("RGBA")
        sticker.paste((0, 0, 0, 0), (200, 200, 312, 312))
        cut, _ = self._cut_out(sticker, np.ones((1024, 1024), np.float32))
        assert cut.getpixel((256, 256))[3] == 0
        assert cut.getpixel((100, 256))[3] == 255

    def test_fully_transparent_picture_never_reaches_the_model(self):
        cut, find = self._cut_out(Image.new("RGBA", (100, 100), (0, 0, 0, 0)), self._box_mask())
        assert cut is None
        find.assert_not_called()

    def test_phone_photo_is_turned_upright(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # taken with the phone on its side
        _, find = self._cut_out(_photo((600, 400)), self._box_mask(), "JPEG", exif=exif)
        assert find.call_args.args[0].size == (400, 600)

    def test_soft_edges_lose_the_old_background_colour(self):
        picture = Image.new("RGB", (512, 512), "white")
        picture.paste((20, 20, 20), (0, 0, 256, 512))
        ramp = np.clip((532 - np.arange(1024)) / 40, 0, 1)  # a soft edge, half of it on the white
        cut, _ = self._cut_out(picture, np.tile(ramp, (1024, 1)).astype(np.float32))

        pixels = np.asarray(cut)[256]
        edge = pixels[(pixels[:, 3] > 60) & (pixels[:, 3] < 140)]
        assert len(edge) > 0
        assert edge[:, 0].max() < 200


DARK, ORANGE = (50, 25, 25), (240, 150, 40)


def _canvas(size=(600, 600), background="white"):
    image = Image.new("RGB", size, background)
    return image, ImageDraw.Draw(image)


def _character(background="white", outline_gap=0) -> Image.Image:
    """A round body in the background's colour, with an outline, an eye and two orange ears."""
    image, draw = _canvas(background=background)
    draw.arc((100, 120, 500, 520), outline_gap / 2, 360 - outline_gap / 2, fill=DARK, width=12)
    draw.ellipse((260, 220, 300, 260), outline=DARK, width=8)
    for left in (150, 370):
        draw.rectangle((left, 60, left + 80, 180), fill=ORANGE, outline=DARK, width=8)
    return image


def _ball(shade=lambda pixels, y, x: pixels) -> Image.Image:
    """An orange ball on white; `shade` changes the ball's pixels."""
    y, x = np.mgrid[:600, :600]
    pixels = np.full((600, 600, 3), 255.0)
    ball = (x - 300) ** 2 + (y - 300) ** 2 < 180 ** 2
    pixels[ball] = shade(np.full((600, 600, 3), ORANGE, float), y, x)[ball]
    return Image.fromarray(pixels.clip(0, 255).astype(np.uint8))


def _ball_with_shadow() -> Image.Image:
    image, draw = _canvas()
    draw.ellipse((120, 400, 520, 540), fill=(110, 110, 110))
    image = image.filter(ImageFilter.GaussianBlur(25))
    ImageDraw.Draw(image).ellipse((180, 120, 460, 480), fill=ORANGE)
    return image


def _striped_background() -> Image.Image:
    image, draw = _canvas()
    for x in range(0, 600, 90):
        draw.rectangle((x, 0, x + 29, 599), fill=(120, 200, 160))
        draw.rectangle((x + 30, 0, x + 59, 599), fill=(250, 200, 210))
    draw.ellipse((180, 180, 420, 420), fill=ORANGE, outline=DARK, width=8)
    return image


def _framed_picture() -> Image.Image:
    image, draw = _canvas()
    draw.rectangle((40, 40, 560, 560), fill=(90, 170, 220))
    draw.ellipse((200, 200, 400, 400), fill=ORANGE, outline=DARK, width=8)
    return image


def _find(image: Image.Image):
    """find_drawing for a picture without transparent parts."""
    return background_worker.find_drawing(image, Image.new("L", image.size, 255))


def _cut_out_without_model(image: Image.Image) -> Image.Image:
    with patch.object(background_worker, "find_subject") as find:
        cut = Image.open(io.BytesIO(background_worker.cut_out(_bytes(image))))
    find.assert_not_called()
    return cut


class TestDrawing:
    """Drawings and logos on one plain colour, which are cut out without the AI model."""

    @pytest.mark.parametrize("background", ["white", (205, 225, 240)])
    @pytest.mark.parametrize("fmt, options", [("PNG", {}), ("JPEG", {"quality": 50})])
    def test_only_the_background_around_it_goes_away(self, background, fmt, options):
        image = Image.open(io.BytesIO(_bytes(_character(background), fmt, **options)))
        found = _find(image)

        shape = Image.new("1", (600, 600))
        draw = ImageDraw.Draw(shape)
        draw.ellipse((100, 120, 500, 520), fill=1)
        draw.rectangle((150, 60, 230, 180), fill=1)
        draw.rectangle((370, 60, 450, 180), fill=1)
        assert found.shape == (600, 600)
        assert np.abs(found - np.asarray(shape)).mean() < 0.005
        assert found[400, 300] == found[240, 280] == 1  # body and eye have the background's colour

    def test_the_model_is_not_needed(self):
        cut = _cut_out_without_model(_character())
        assert cut.height == 512
        assert cut.getpixel((3, 3))[3] == 0
        assert cut.getpixel((cut.width // 2, 400)) == (255, 255, 255, 255)

    @pytest.mark.parametrize("make", [
        _striped_background,
        lambda: _ball(lambda p, y, x: p + np.random.default_rng(1).normal(0, 12, p.shape)),
        lambda: _ball(lambda p, y, x: 255 - np.maximum(0, x - 200)[..., None] * [0.5, 0.5, 0.4]),
        _ball_with_shadow,
        _framed_picture,
        lambda: _canvas()[0],
    ], ids=["patterned background", "photo on white", "white on white", "soft shadow", "frame", "empty"])
    def test_other_pictures_go_to_the_model(self, make):
        assert _find(make()) is None

    @pytest.mark.parametrize("gap", [2, 9], ids=["small", "large"])
    def test_body_stays_when_its_outline_has_a_gap(self, gap):
        found = _find(_character(outline_gap=gap))
        assert found[400, 300] == found[200, 180] == 1
        assert found[30, 30] == found[320, 550] == 0

    def test_small_white_part_stays_when_its_outline_has_a_small_gap(self):
        image, draw = _canvas()
        draw.rectangle((100, 100, 400, 500), fill=ORANGE)
        draw.arc((396, 250, 496, 350), 4, 356, fill=DARK, width=8)
        assert _find(image)[300, 446] == 1

    def test_space_beside_an_arm_goes_away(self):
        image, draw = _canvas()
        draw.rectangle((200, 60, 380, 540), fill=ORANGE)
        draw.line([(380, 200), (500, 200), (500, 330), (412, 330)], fill=DARK, width=16)
        found = _find(image)
        assert found[265, 440] == 0
        assert found[265, 300] == 1

    def test_thin_slivers_in_the_outline_go_away(self):
        image, draw = _canvas((1000, 1000))
        draw.ellipse((200, 200, 800, 800), fill=ORANGE, outline=DARK, width=4)
        draw.ellipse((694, 450, 794, 550), fill="white")
        draw.arc((190, 190, 810, 810), 200, 260, fill=DARK, width=4)
        draw.arc((190, 190, 810, 810), 198, 200, fill=DARK, width=12)
        draw.arc((190, 190, 810, 810), 260, 262, fill=DARK, width=12)
        draw.line((400, 500, 600, 500), fill="white", width=4)
        found = _find(image)
        sliver = 500 - round(303 * np.cos(np.radians(40))), 500 - round(303 * np.sin(np.radians(40)))
        assert image.getpixel(sliver[::-1]) == (255, 255, 255)
        assert found[sliver] == 0
        assert found[500, 500] == 1  # a thin white line inside the drawing
        assert found[500, 793] == 1  # the edge of a white spot next to the outline

    @pytest.mark.parametrize("turns, shoulder", [(0, 40), (1, 40), (3, 40), (0, 220)], ids=["bottom", "right", "left", "three sides"])
    def test_white_shirt_stays_when_the_picture_ends_there(self, turns, shoulder):
        image, draw = _canvas()
        draw.ellipse((200, 60, 400, 260), fill=ORANGE, outline=DARK, width=10)
        draw.polygon([(230, 250), (370, 250), (480 + shoulder, 640), (120 - shoulder, 640)], fill="white", outline=DARK, width=10)
        draw.line((300, 300, 300, 600), fill=DARK, width=6)
        found = np.rot90(_find(Image.fromarray(np.rot90(np.asarray(image), turns))), -turns)
        assert found[590, 200] == found[590, 400] == 1
        assert found[30, 30] == found[300, 20] == found[300, 580] == 0

    def test_logo_cropped_to_its_exact_size(self):
        image, draw = _canvas()
        draw.ellipse((0, 0, 599, 599), fill=ORANGE, outline=DARK, width=8)
        found = _find(image)
        assert found[8, 8] == found[8, 591] == found[591, 8] == found[591, 591] == 0
        assert found[300, 300] == 1

    def test_space_between_the_ears_goes_away(self):
        image, draw = _canvas()
        draw.ellipse((150, 150, 450, 450), fill=ORANGE)
        draw.polygon([(160, 0), (170, 300), (290, 170)], fill=ORANGE)
        draw.polygon([(440, 0), (430, 300), (310, 170)], fill=ORANGE)
        assert _find(image)[60, 300] == 0

    def test_space_between_the_legs_goes_away(self):
        image, draw = _canvas()
        draw.rectangle((180, 60, 420, 300), fill=ORANGE)
        draw.rectangle((180, 300, 250, 596), fill=DARK)
        draw.rectangle((350, 300, 420, 596), fill=DARK)
        assert _find(image)[450, 300] == 0

    def test_edges_are_smooth_without_a_white_outline(self):
        image, draw = _canvas((2000, 2000))
        draw.ellipse((300, 300, 1700, 1700), fill=DARK)
        image = image.resize((500, 500), Image.Resampling.LANCZOS)
        pixels = np.asarray(Image.open(io.BytesIO(background_worker.cut_out(_bytes(image)))), int)
        alpha = pixels[..., 3]
        assert ((alpha > 60) & (alpha < 200)).any()
        assert pixels[alpha > 60][:, :3].max() < 140

    def test_light_parts_are_solid_up_to_the_edge(self):
        image, draw = _canvas()
        draw.ellipse((150, 150, 450, 450), fill=(222, 222, 222))
        draw.ellipse((250, 250, 350, 350), fill=DARK)
        found = _find(image)
        assert (found[300, 150:451] == 1).all()
        assert found[300, 149] == found[300, 451] == 0

    @pytest.mark.parametrize("blur", [2, 4])
    def test_blurry_picture_gets_a_wide_edge_without_a_pale_rim(self, blur):
        image, draw = _canvas()
        draw.ellipse((150, 150, 450, 450), fill=DARK)
        pixels = np.asarray(_cut_out_without_model(image.filter(ImageFilter.GaussianBlur(blur))), int)
        assert ((pixels[..., 3] > 30) & (pixels[..., 3] < 200)).sum() > 1000 * blur
        assert pixels[pixels[..., 3] > 200][:, :3].max() < 140

    def test_thin_outline_protects_what_is_behind_it(self):
        image, draw = _canvas()
        draw.ellipse((100, 100, 500, 500), fill="white", outline=DARK, width=1)
        assert (_find(image)[300, 100:501] == 1).all()

    @pytest.mark.parametrize("body", ["white", (128, 128, 128)], ids=["white", "grey"])
    def test_transparent_sticker_keeps_its_shape(self, body):
        image = _character(body).convert("RGBA")
        ImageDraw.floodfill(image, (0, 0), (0, 0, 0, 0))
        cut = _cut_out_without_model(image)
        shape = image.getchannel("A").crop(image.getbbox()).resize(cut.size)
        assert np.abs(np.asarray(cut.getchannel("A"), int) - np.asarray(shape, int)).mean() < 2

    def test_sticker_with_round_corners_loses_its_background(self):
        image = _character()
        corners = Image.new("L", (2400, 2400))
        ImageDraw.Draw(corners).rounded_rectangle((0, 0, 2399, 2399), 400, fill=255)
        image.putalpha(corners.resize(image.size))
        assert _cut_out_without_model(image).size == _cut_out_without_model(_character()).size

    @pytest.mark.parametrize("make, points", [
        (_character, None),
        (lambda: Image.fromarray(np.random.default_rng(1).normal(150, 12, (600, 600, 3)).astype(np.uint8)),
         [(0, 0), (300, 200), (599, 0), (450, 599), (150, 599)]),
    ], ids=["circle", "photo"])
    def test_other_transparent_stickers_go_to_the_model(self, make, points):
        alpha = Image.new("L", (600, 600))
        draw = ImageDraw.Draw(alpha)
        draw.polygon(points, fill=255) if points else draw.ellipse((0, 0, 599, 599), fill=255)
        colours = Image.composite(make(), Image.new("RGB", (600, 600), (128, 128, 128)), alpha)
        assert background_worker.find_drawing(colours, alpha) is None

    def test_see_through_picture_goes_to_the_model(self):
        assert background_worker.find_drawing(_character(), Image.new("L", (600, 600), 200)) is None

    @pytest.mark.parametrize("size", [(3, 400), (400, 1), (12, 9), (20, 3000)])
    def test_unusual_sizes(self, size):
        w, h = size
        image, draw = _canvas(size)
        for x, y in ((w // 4, h // 4), (w * 3 // 4, h * 3 // 4)):
            draw.rectangle((x, y, x + w // 20, y + h // 20), fill=DARK)
        found = _find(image)
        assert found.shape == (min(h, 1024), min(w, max(1, round(w * 1024 / h))))
        assert found.max() == 1 and found[0, 0] == 0

    @pytest.mark.parametrize("size", [(1, 1), (1, 400)])
    def test_a_single_point(self, size):
        image, draw = _canvas(size)
        draw.point((0, size[1] // 2), fill=DARK)
        with patch.object(background_worker, "find_subject", return_value=np.ones((1024, 1024), np.float32)):
            assert background_worker.cut_out(_bytes(image))

    @pytest.mark.parametrize("distance", [1, 10, 25])
    def test_widen(self, distance):
        points = np.zeros((99, 80), bool)
        points[50, 40] = True
        expected = np.zeros_like(points)
        expected[50 - distance:51 + distance, 40 - distance:41 + distance] = True
        assert (background_worker._widen(points, distance) == expected).all()

    def test_spread_finds_every_way(self):
        # A spiral corridor: one way in, and every turn has to be found.
        free = np.ones((41, 41), bool)
        for ring in range(1, 20, 2):
            free[ring, ring:41 - ring] = free[40 - ring, ring:41 - ring] = False
            free[ring:41 - ring, ring] = free[ring:41 - ring, 40 - ring] = False
            free[ring + 1 if ring % 4 == 1 else 39 - ring, ring] = True
        start = np.zeros_like(free)
        start[0] = True
        assert (background_worker._spread(start, free) == free).all()
        free[2, 1] = False
        assert not background_worker._spread(start, free)[20, 20]


class TestSeparateProcess:
    @pytest.fixture
    def worker(self, tmp_path, monkeypatch):
        def install(code: str):
            script = tmp_path / "worker.py"
            script.write_text(code, encoding="utf-8")
            monkeypatch.setattr(background, "WORKER", script)
        return install

    def test_picture_goes_in_and_comes_back(self, worker):
        worker("import sys\nsys.stdout.buffer.write(sys.stdin.buffer.read()[::-1])")
        assert background.remove_background(bytes(range(256)) * 500) == (bytes(range(256)) * 500)[::-1]

    def test_real_worker_cuts_out_a_drawing(self):
        cut = Image.open(io.BytesIO(background.remove_background(_bytes(_character()))))
        assert cut.height == 512 and cut.getpixel((3, 3))[3] == 0

    @pytest.mark.parametrize("code", [
        "import sys\nsys.stdin.buffer.read()",  # no clear subject
        "raise SystemExit('the model file is missing')",
        "print('half a picture', flush=True)\nraise SystemExit(1)",
        "import time\ntime.sleep(30)",
    ])
    def test_none_when_there_is_no_result(self, worker, monkeypatch, code):
        monkeypatch.setattr(background, "TIMEOUT_SECONDS", 2)
        worker(code)
        assert background.remove_background(b"picture") is None

    @pytest.mark.skipif(sys.version_info < (3, 11), reason="Python 3.10 has no safe path option")
    def test_files_next_to_the_worker_cannot_replace_libraries(self, worker, tmp_path):
        (tmp_path / "json.py").write_text("raise RuntimeError('wrong json')", encoding="utf-8")
        worker("import json, sys\nsys.stdout.write(json.dumps('ok'))")
        assert background.remove_background(b"picture") == b'"ok"'


@pytest.mark.skipif(not background_worker.MODEL_PATH.exists(), reason="the AI model is not on this computer")
def test_real_model_cuts_out_the_ball():
    cut = Image.open(io.BytesIO(background.remove_background(_bytes(_photo((800, 600))))))
    assert max(cut.size) == 512
    assert cut.getpixel((2, 2))[3] == 0
    assert cut.getpixel((cut.width // 2, cut.height // 2)) == pytest.approx((220, 20, 20, 255), abs=6)


class TestHelpText:
    def test_both_languages_explain_the_letter(self):
        assert "`ش`" in DEFAULT_HELP_AR and "PNG" in DEFAULT_HELP_AR
        assert "`ش`" in DEFAULT_HELP_EN and "`png`" in DEFAULT_HELP_EN

    def test_a_changed_help_text_reaches_the_bots_that_have_saved_the_old_one(self):
        """This fails when a help text was changed: add the OLD fingerprint to OLD_HELP_TEXTS, and the new one here."""
        texts = (DEFAULT_HELP_AR, DEFAULT_HELP_EN)
        assert [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in texts] == [
            "5eac0a2a0c5efb0c426701e4633172a66eb36183c1f135e5bacf8a4919ff9df8",
            "c224d311dca67b6bda42d3e2e50ce2e3c681fdad909a4e91e7bb918cfd96ec11",
        ]
        assert not {hashlib.sha256(text.encode("utf-8")).hexdigest() for text in texts} & db_create.OLD_HELP_TEXTS

    def test_untouched_help_is_updated_and_edited_help_is_kept(self, monkeypatch):
        old_default = DEFAULT_HELP_AR.replace("`ش`", "`؟`")
        edited = old_default + "\nنص أضافه المالك"
        monkeypatch.setattr(
            db_create, "OLD_HELP_TEXTS", {hashlib.sha256(old_default.encode("utf-8")).hexdigest()}
        )
        originals = {key: get_setting(key) for key in ("help_template_ar", "msg_text_sys_help_ar")}
        try:
            set_setting("help_template_ar", old_default)
            set_setting("msg_text_sys_help_ar", edited)
            init_db()
            assert get_setting("help_template_ar") == DEFAULT_HELP_AR
            assert get_setting("msg_text_sys_help_ar") == edited
        finally:
            for key, value in originals.items():
                set_setting(key, value if value is not None else DEFAULT_HELP_AR)
