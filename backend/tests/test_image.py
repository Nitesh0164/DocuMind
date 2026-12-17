"""Tests for the program that cleans images. The program and the files are real."""

import asyncio
import struct
import sys
import zlib
from io import BytesIO
from pathlib import Path

import pytest
from PIL import ExifTags, Image, PngImagePlugin

from app.ingestion.image import CleanImage, UnreadableImageError, convert_image
from app.ingestion.limits import MEGABYTE, ImageLimits
from tests.conftest import ReadLogs
from tests.files import PNG, make_image, make_pdf

RED, BLUE, WHITE = (255, 0, 0), (0, 0, 255), (255, 255, 255)


async def clean(tmp_path: Path, content: bytes, limits: ImageLimits | None = None) -> CleanImage:
    path = tmp_path / "file"
    path.write_bytes(content)
    return await (convert_image(path, limits) if limits else convert_image(path))


def opened(jpeg: bytes) -> Image.Image:
    image = Image.open(BytesIO(jpeg))
    assert image.format == "JPEG"
    return image


def assert_color(image: Image.Image, place: tuple[int, int], expected: tuple[int, ...]) -> None:
    """About equal, because JPEG changes colors a little."""
    actual = image.convert("RGB").getpixel(place)
    assert isinstance(actual, tuple)
    assert all(abs(a - e) < 12 for a, e in zip(actual, expected, strict=True)), actual


def saved(image: Image.Image) -> bytes:
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


@pytest.mark.parametrize("kind", ["PNG", "JPEG"])
async def test_both_copies_are_shrunk_and_keep_their_shape(tmp_path: Path, kind: str) -> None:
    result = await clean(tmp_path, make_image(kind, (4000, 3000)))

    image, thumbnail = opened(result.image), opened(result.thumbnail)
    assert (result.width, result.height) == image.size == (1536, 1152)
    assert thumbnail.size == (480, 360)
    for copy in (image, thumbnail):
        assert_color(copy, (20, 20), RED)
        assert_color(copy, (copy.width - 20, 20), BLUE)


async def test_small_image_is_not_enlarged(tmp_path: Path) -> None:
    result = await clean(tmp_path, make_image(size=(64, 48)))

    assert opened(result.image).size == opened(result.thumbnail).size == (64, 48)


async def test_hidden_details_are_removed(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "SecretCamera"
    exif.get_ifd(ExifTags.IFD.GPSInfo)[ExifTags.GPS.GPSMapDatum] = "SecretPlace"
    photo = make_image("JPEG", exif=exif, comment=b"SecretComment")
    note = PngImagePlugin.PngInfo()
    note.add_text("Author", "SecretAuthor")
    drawing = make_image("PNG", pnginfo=note, exif=exif)

    for content in (photo, drawing):
        assert content.count(b"Secret") == 3 if content is photo else 2
        result = await clean(tmp_path, content)
        for copy in (result.image, result.thumbnail):
            assert b"Secret" not in copy
            assert not opened(copy).getexif()
            assert "comment" not in opened(copy).info


async def test_photo_is_turned_as_the_camera_says(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6  # turn it to the right by 90 degrees

    result = await clean(tmp_path, make_image("JPEG", (400, 300), exif=exif))

    assert (result.width, result.height) == (300, 400)
    assert_color(opened(result.image), (150, 50), RED)  # left is now above
    assert_color(opened(result.image), (150, 350), BLUE)


async def test_transparent_parts_become_white(tmp_path: Path) -> None:
    content = saved(Image.new("RGBA", (50, 50), (0, 0, 0, 0)))  # black, but invisible

    result = await clean(tmp_path, content)

    assert_color(opened(result.image), (25, 25), WHITE)


async def test_grey_image_with_16_bits_is_not_washed_out(tmp_path: Path) -> None:
    result = await clean(tmp_path, saved(Image.new("I;16", (50, 50), 128 * 256)))

    assert_color(opened(result.image), (25, 25), (128, 128, 128))


@pytest.mark.parametrize("mode", ["1", "L", "LA", "P"])
async def test_other_kinds_of_png(tmp_path: Path, mode: str) -> None:
    white = saved(Image.new("RGB", (50, 50), "white").convert(mode))

    assert_color(opened((await clean(tmp_path, white)).image), (25, 25), WHITE)


# --- Files that are refused ---


def make_bomb(width: int, height: int) -> bytes:
    """A tiny PNG that claims a huge size."""

    def part(name: bytes, content: bytes) -> bytes:
        checksum = zlib.crc32(name + content)
        return struct.pack(">I", len(content)) + name + content + struct.pack(">I", checksum)

    header = struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0)
    pixels = zlib.compress(bytes(1_000_000))
    return PNG[:8] + part(b"IHDR", header) + part(b"IDAT", pixels) + part(b"IEND", b"")


async def test_too_many_pixels(tmp_path: Path, read_logs: ReadLogs) -> None:
    bomb = make_bomb(60_000, 60_000)
    assert len(bomb) < MEGABYTE

    with pytest.raises(UnreadableImageError, match="more than 64 million pixels"):
        await clean(tmp_path, bomb)

    assert read_logs()[-1]["problem"] == "too_many_pixels"


@pytest.mark.parametrize(
    "content",
    [
        make_image("PNG")[:-40],
        make_image("JPEG", (400, 300))[:-300],
        PNG,  # only the beginning is real
        make_image("GIF"),
        make_image("TIFF"),
        make_pdf(["Not an image"]),
        b"",
    ],
    ids=["png", "jpeg", "header", "gif", "tiff", "pdf", "empty"],
)
async def test_damaged_or_disguised_file(tmp_path: Path, content: bytes) -> None:
    with pytest.raises(UnreadableImageError, match="The image is damaged"):
        await clean(tmp_path, content)


async def test_time_is_limited(tmp_path: Path) -> None:
    with pytest.raises(UnreadableImageError, match="took too long"):
        await clean(tmp_path, make_image(), ImageLimits(seconds=0))


@pytest.mark.parametrize(
    "code",
    [
        "import os; os._exit(1)",
        "print('no json')",
        'print(\'{"image": "eA==", "width": 0, "height": 5, "thumbnail": "eA=="}\')',
        "print('x' * 17_000_000)",
    ],
)
async def test_crash_and_nonsense(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    start = asyncio.create_subprocess_exec

    async def start_other(*command: str, **options: object) -> asyncio.subprocess.Process:
        return await start(sys.executable, "-c", code, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start_other)

    with pytest.raises(UnreadableImageError, match="could not be read"):
        await clean(tmp_path, make_image())


def test_pixels_never_reach_a_log() -> None:
    image = CleanImage(image=b"c2VjcmV0", width=1, height=1, thumbnail=b"c2VjcmV0")

    assert image.image == b"secret"
    assert "secret" not in repr(image)
