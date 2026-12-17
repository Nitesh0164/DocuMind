"""How a video is cut, and how the answer of the program is checked. Without ffmpeg."""

import asyncio
import json
import sys
from array import array
from base64 import b64encode
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.ingestion.convert_video import choose_pictures, find_cuts, measure, split_pictures
from app.ingestion.limits import VideoLimits
from app.ingestion.video import UnreadableVideoError, split_video

LIMITS = VideoLimits(max_seconds=180)


# --- Cutting ---


@pytest.mark.parametrize(
    ("seconds", "parts"), [(0.1, 1), (30, 1), (33, 1), (34, 2), (62, 2), (70, 3), (180, 6)]
)
def test_parts_are_about_equally_long(seconds: float, parts: int) -> None:
    steps = round(seconds * 10)

    cuts = find_cuts(steps, [], 300)

    assert (cuts[0], cuts[-1], len(cuts)) == (0, steps, parts + 1)
    lengths = [end - start for start, end in zip(cuts, cuts[1:], strict=False)]
    assert max(lengths) - min(lengths) <= 1
    assert max(lengths) <= 330


def test_cut_moves_to_a_pause_nearby() -> None:
    loudness = [1000.0] * 600  # 60 seconds
    loudness[311:314] = [5.0] * 3  # a pause 1.2 seconds after the planned cut
    loudness[340:350] = [0.0] * 10  # quieter, but too far away

    assert find_cuts(600, loudness, 300) == [0, 312, 600]


def test_loudness_of_each_tenth_of_a_second() -> None:
    samples = array("h", [0] * 1600 + [-32768, 32767] * 800 + [100] * 10)

    assert measure(samples) == [0, 32767.5, 1000 / 1600]


# --- Pictures ---


def make_slide(text: str, quality: int = 90) -> bytes:
    slide = Image.new("RGB", (768, 432), "white")
    draw = ImageDraw.Draw(slide)
    for line, words in enumerate(["Travel expenses", text, "Send receipts within 30 days"]):
        draw.text((48, 60 + line * 90), words, font=ImageFont.load_default(24), fill="black")
    output = BytesIO()
    slide.save(output, "JPEG", quality=quality)
    return output.getvalue()


def test_only_pictures_that_show_something_new_are_kept() -> None:
    first, second = make_slide("Hotel: up to 140 euros"), make_slide("Hotel: up to 160 euros")
    pictures = [
        (0, first),
        (5, make_slide("Hotel: up to 140 euros", quality=40)),  # the same, but compressed more
        (10, second),  # only one number is different
        (15, first),  # the speaker goes back
        (20, make_slide("Hotel: up to 160 euros", quality=40)),
    ]

    chosen = choose_pictures(pictures)

    assert [picture["second"] for picture in chosen] == [0, 10]
    assert (chosen[0]["width"], chosen[0]["height"]) == (768, 432)


def test_pictures_are_split_by_their_length() -> None:
    """They may contain anything, also what looks like the start of the next one."""
    files = [b"\xff\xd8\r\n\r\n--ffmpeg\r\nContent-length: 99\r\n\r\n\xff\xd9", b"second"]
    stream = b"--ffmpeg\r\n" + b"".join(
        b"Content-type: image/jpeg\r\nContent-length: %d\r\n\r\n%s\r\n--ffmpeg\r\n" % (len(f), f)
        for f in files
    )

    assert list(split_pictures(stream)) == files


# --- The answer of the program ---


def print_part(**changes: object) -> str:
    """A program that answers with one part."""
    part = {"start": 0, "end": 30, "sound": None, "pictures": []} | changes
    return f"print({json.dumps({'parts': [part]})!r})"


def picture(side: int) -> dict[str, object]:
    return {"second": 0, "jpeg": b64encode(b"x").decode(), "width": side, "height": 1}


@pytest.mark.parametrize(
    ("code", "error", "message"),
    [
        ("import os; os._exit(1)", UnreadableVideoError, "could not be read"),
        ("print('no json')", UnreadableVideoError, "could not be read"),
        ("import sys; sys.stdout.write('x' * 2_000_000)", UnreadableVideoError, "could not be"),
        (print_part(end=0), UnreadableVideoError, "could not be read"),
        ('print(\'{"problem": "damaged"}\')', UnreadableVideoError, "could not be read"),
        ('print(\'{"problem": "too_long"}\')', UnreadableVideoError, "longer than 180 seconds"),
        ("print('{}')", RuntimeError, "impossible"),
        (print_part(end=999), RuntimeError, "impossible"),
        (print_part(pictures=[picture(769)]), RuntimeError, "impossible"),
        ("import time; time.sleep(60)", UnreadableVideoError, "took too long"),
    ],
)
async def test_crash_and_nonsense(
    monkeypatch: pytest.MonkeyPatch, code: str, error: type[Exception], message: str
) -> None:
    start = asyncio.create_subprocess_exec

    async def start_other(*command: str, **options: object) -> asyncio.subprocess.Process:
        return await start(sys.executable, "-c", code, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start_other)
    seconds = 1 if "sleep" in code else 30
    limits = VideoLimits(max_seconds=180, max_output_bytes=1_000_000, seconds=seconds)

    with pytest.raises(error, match=message):
        await split_video(Path("unused"), limits)
