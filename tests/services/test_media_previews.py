"""The small copies of pictures that the dashboard shows instead of the full-size files."""

import io
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.auth import require_auth
from app.features.media_storage import library
from app.features.media_storage.previews import get_preview, preview_path
from app.main import app


def picture(size=(1600, 1200), mode="RGB", kind="JPEG", **options):
    file = io.BytesIO()
    Image.new(mode, size, "orange").save(file, kind, **options)
    return file.getvalue()


@pytest.fixture
def add_file(bot):
    added = []

    def add(content, name, kind):
        added.append(library.add_file(content, name, kind))
        return added[-1]

    yield add
    for file in added:
        if library.get_file(file["id"]):
            library.delete_file(file["id"])


def test_a_preview_is_small_and_made_only_once(add_file):
    file = add_file(picture(), "photo.jpg", "image/jpeg")
    preview = get_preview(file["filename"])
    with Image.open(preview) as small:
        assert (small.format, small.size) == ("WEBP", (320, 240))
    made_at = preview.stat().st_mtime_ns
    assert get_preview(file["filename"]) == preview and preview.stat().st_mtime_ns == made_at

    library.delete_file(file["id"])
    assert not preview.exists()


def test_a_see_through_background_and_a_turned_photo(add_file):
    sticker = add_file(picture((512, 512), "RGBA", "WEBP"), "sticker.webp", "image/webp")
    with Image.open(get_preview(sticker["filename"])) as small:
        assert small.mode == "RGB"  # nothing is see-through here
    with io.BytesIO() as hole:
        Image.new("RGBA", (512, 512), (0, 0, 0, 0)).save(hole, "PNG")
        cutout = add_file(hole.getvalue(), "cutout.png", "image/png")
    with Image.open(get_preview(cutout["filename"])) as small:
        assert small.mode == "RGBA"

    turned = Image.Exif()
    turned[0x0112] = 6  # "turn me to the right", as phones write it
    portrait = add_file(picture((800, 600), exif=turned), "portrait.jpg", "image/jpeg")
    with Image.open(get_preview(portrait["filename"])) as small:
        assert small.size == (240, 320)


def test_the_same_preview_is_asked_for_many_times_at_once(add_file):
    file = add_file(picture(), "photo.jpg", "image/jpeg")
    everybody_is_here = Barrier(8)

    def ask(_):
        everybody_is_here.wait()
        with Image.open(get_preview(file["filename"])) as small:
            small.load()  # the whole picture is there
            return small.size

    with ThreadPoolExecutor(8) as people:
        assert set(people.map(ask, range(8))) == {(320, 240)}
    assert list(preview_path("x").parent.glob("*.part")) == []


def test_no_preview_for_other_files(add_file):
    broken = add_file(b"not a picture", "broken.png", "image/png")
    assert get_preview(broken["filename"]) is None
    assert list(preview_path("x").parent.glob("*.part")) == []
    assert get_preview("missing.jpg") is None and get_preview("../bot_database.db") is None


def test_only_for_somebody_who_is_logged_in(add_file):
    file = add_file(picture((40, 40)), "small.jpg", "image/jpeg")
    page, address = TestClient(app), f"/api/media/previews/{file['filename']}"
    assert page.get(address).status_code == 401
    app.dependency_overrides[require_auth] = lambda: "admin"
    try:
        answer = page.get(address)
        assert (answer.status_code, answer.headers["content-type"]) == (200, "image/webp")
        assert "immutable" in answer.headers["cache-control"]
        assert page.get("/api/media/previews/missing.jpg").status_code == 404
    finally:
        app.dependency_overrides.clear()
