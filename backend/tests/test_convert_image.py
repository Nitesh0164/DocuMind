"""Tests for the steps of the image program, called directly.

tests/test_image.py runs the whole program as the app does: in a process of its own. That
proves the real thing, but the coverage report cannot see into another process. Here the
same functions run inside the test, one step at a time.
"""

import json
import sys
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import ExifTags, Image

from app.ingestion import convert_image
from app.ingestion.convert_image import run, shrink
from app.ingestion.limits import ImageLimits
from tests.files import make_image, make_pdf

LIMITS = ImageLimits(max_side=200, thumbnail_side=50)
WHITE = (255, 255, 255)


@pytest.fixture(autouse=True)
def keep_the_limit_of_the_library(monkeypatch: pytest.MonkeyPatch) -> None:
    """The program switches off Pillow's own limit. That must not reach other tests."""
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", Image.MAX_IMAGE_PIXELS)


def answer_for(tmp_path: Path, content: bytes, limits: ImageLimits = LIMITS) -> dict[str, Any]:
    path = tmp_path / "file"
    path.write_bytes(content)
    return run(path, limits)


def opened(encoded: str) -> Image.Image:
    image = Image.open(BytesIO(b64decode(encoded)))
    assert image.format == "JPEG"
    return image


# --- The answer ---


def test_answer_holds_two_jpeg_copies_and_the_size_of_the_large_one(tmp_path: Path) -> None:
    answer = answer_for(tmp_path, make_image("PNG", (800, 400)))

    assert set(answer) == {"image", "width", "height", "thumbnail"}
    assert (answer["width"], answer["height"]) == opened(answer["image"]).size == (200, 100)
    assert opened(answer["thumbnail"]).size == (50, 25)


def test_photo_is_turned_before_it_is_measured(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6  # turn it to the right by 90 degrees

    answer = answer_for(tmp_path, make_image("JPEG", (400, 200), exif=exif))

    assert (answer["width"], answer["height"]) == (100, 200)
    assert not opened(answer["image"]).getexif()  # the note of the camera is used, not copied


@pytest.mark.parametrize(("max_pixels", "is_accepted"), [(10_000, True), (9_999, False)])
def test_number_of_pixels_is_limited(tmp_path: Path, max_pixels: int, is_accepted: bool) -> None:
    limits = ImageLimits(max_pixels=max_pixels, max_side=200, thumbnail_side=50)

    answer = answer_for(tmp_path, make_image(size=(100, 100)), limits)

    assert ("image" in answer) == is_accepted
    if not is_accepted:
        assert answer == {"problem": "too_many_pixels"}


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not an image",
        make_image()[:100],  # cut off
        make_pdf(["A PDF with the name of an image."]),
        make_image("GIF"),  # a real image, but not one of the two kinds that we read
        make_image("BMP"),
    ],
)
def test_broken_and_other_files_are_damaged(tmp_path: Path, content: bytes) -> None:
    assert answer_for(tmp_path, content) == {"problem": "damaged"}


def test_missing_file_is_damaged_too(tmp_path: Path) -> None:
    assert run(tmp_path / "nothing-here", LIMITS) == {"problem": "damaged"}


# --- The copy ---


def test_copy_is_never_larger_than_the_original() -> None:
    assert shrink(Image.new("RGB", (30, 20), "red"), 200).size == (30, 20)


def test_copy_is_a_new_image_and_the_original_stays_as_it_was() -> None:
    original = Image.new("RGB", (400, 300), "red")

    copy = shrink(original, 100)

    assert copy is not original
    assert original.size == (400, 300)
    assert (copy.mode, copy.size) == ("RGB", (100, 75))
    assert copy.info == {}  # nothing of the old file comes along


@pytest.mark.parametrize("mode", ["RGBA", "LA"])
def test_invisible_black_becomes_white(mode: str) -> None:
    invisible = Image.new(mode, (10, 10), (0,) * len(mode))

    assert shrink(invisible, 100).getpixel((5, 5)) == WHITE


def test_invisible_color_of_a_palette_becomes_white() -> None:
    drawing = Image.new("P", (10, 10), 0)
    drawing.info["transparency"] = 0  # color number 0 cannot be seen

    assert shrink(drawing, 100).getpixel((5, 5)) == WHITE


@pytest.mark.parametrize("mode", ["I;16", "I", "F"])
def test_grey_with_more_than_256_steps_is_not_washed_out(mode: str) -> None:
    half_bright = Image.new(mode, (10, 10), 128 * 256)

    assert shrink(half_bright, 100).getpixel((5, 5)) == (128, 128, 128)


# --- The program ---


def test_program_sets_its_limits_before_it_opens_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Here the limits are only noted. The real ones would also limit the tests."""
    path = tmp_path / "file"
    path.write_bytes(make_image(size=(80, 40)))
    steps: list[object] = []
    convert = convert_image.convert

    def noted_convert(path: Path, limits: ImageLimits) -> dict[str, Any]:
        steps.append("file opened")
        return convert(path, limits)

    monkeypatch.setattr(convert_image, "limit_resources", steps.append)
    monkeypatch.setattr(convert_image, "convert", noted_convert)
    monkeypatch.setattr(sys, "argv", ["convert_image", str(path), json.dumps({"max_side": 20})])
    output = BytesIO()

    convert_image.main(output)

    assert steps == [ImageLimits(max_side=20), "file opened"]
    answer = json.loads(output.getvalue())
    assert (answer["width"], answer["height"]) == (20, 10)
