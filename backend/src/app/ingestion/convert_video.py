"""Cuts a video into parts of about 30 seconds and prints them as JSON. Runs as a program of
its own.

    python -I -m app.ingestion.convert_video <file> <limits as JSON>

For each part: its sound, and pictures that differ from each other. The models for speech
do not tell us when a word was said. But we know where we cut, so each text gets its time.

ffmpeg reads the file of a stranger here. It inherits our limits and our empty environment,
and gives its output only to us.
"""

from __future__ import annotations  # array[int] works only in annotations before Python 3.12

import json
import os
import shutil
import subprocess
import sys
import wave
from array import array
from base64 import b64encode
from collections.abc import Iterator, Sequence
from io import BytesIO
from math import ceil
from pathlib import Path
from typing import Any, BinaryIO

from PIL import Image

from app.ingestion.limits import VideoLimits, limit_resources

# For ffmpeg and ffprobe, before "-i". A file can ask for other files or addresses.
ONLY_THIS_MP4 = (
    *("-protocol_whitelist", "file"),  # no network
    *("-f", "mov"),  # read it as MP4 only, never as a playlist of other files
    *("-enable_drefs", "0", "-use_absolute_path", "0"),  # no tracks from other files
)

# Without this, each step uses one thread per processor core, and all of them need memory.
_FEW_THREADS = ("-filter_threads", "1", "-threads", "2")  # "-threads" is for the next "-i"

SAMPLE_RATE = 16_000  # per second. Enough for speech
# We measure loudness and cut in steps of a tenth of a second.
STEPS = 10
_STEP_SAMPLES = SAMPLE_RATE // STEPS
# A cut may move this far from its place to find a pause, so that no word is cut in two.
_CUT_MOVES = 2 * STEPS
# Of 32767. Below it there is only the noise of a quiet room.
_SILENCE = 100
_SHORTEST_SOUND = SAMPLE_RATE // 2

# Pictures are compared as miniatures of 64 x 64 grey fields.
_MINIATURE_SIDE = 64
# Of 255. The same picture, compressed again, differed by 14 at most in our tests, and two
# slides with one other number by 18 at least.
_SAME_PICTURE = 16


class UnusableVideoError(Exception):
    """`problem` is the answer for our caller."""

    def __init__(self, problem: str) -> None:
        super().__init__(problem)
        self.problem = problem


def run_tool(name: str, *arguments: str) -> bytes:
    program = shutil.which(name)
    if program is None:
        raise RuntimeError(f"{name} is not installed")
    result = subprocess.run(  # noqa: S603 - a list and no shell, so nothing becomes a command
        [program, "-v", "error", *arguments],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode != 0:
        raise UnusableVideoError("damaged")
    return result.stdout


def read_description(path: Path) -> tuple[bool, float]:
    """Return if the file has sound, and how many seconds it claims to have."""
    output = run_tool(
        "ffprobe",
        *ONLY_THIS_MP4,
        *("-show_entries", "stream=codec_type:format=duration", "-of", "json"),
        *("-i", str(path)),
    )
    description = json.loads(output)
    has_sound = any(track.get("codec_type") == "audio" for track in description["streams"])
    return has_sound, float(description["format"].get("duration", 0))


# --- Sound ---


def read_sound(path: Path, limits: VideoLimits) -> array[int]:
    """Return the samples from second 0 of the video on."""
    samples = array("h")
    samples.frombytes(
        run_tool(
            "ffmpeg",
            *ONLY_THIS_MP4,
            *_FEW_THREADS,
            *("-i", str(path), "-map", "0:a:0"),
            # Sound can start later than the picture, or have gaps. Fill them with silence,
            # or all later times would be wrong.
            *("-af", f"aresample={SAMPLE_RATE}:async=1:first_pts=0", "-ac", "1"),
            *("-t", str(limits.max_seconds + 2), "-f", "s16le", "pipe:1"),
        )
    )
    return samples


def measure(samples: array[int]) -> list[float]:
    """Return how loud each tenth of a second is."""
    return [
        sum(map(abs, samples[start : start + _STEP_SAMPLES])) / _STEP_SAMPLES
        for start in range(0, len(samples), _STEP_SAMPLES)
    ]


def to_wav(samples: array[int]) -> bytes:
    output = BytesIO()
    with wave.open(output, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        file.writeframes(samples.tobytes())
    return output.getvalue()


# --- Pictures ---


def split_pictures(stream: bytes) -> Iterator[bytes]:
    """Split what ffmpeg's format "mpjpeg" contains: for each picture a few lines of text,
    one of which names the number of bytes, then an empty line and the picture."""
    position = 0
    while (end := stream.find(b"\r\n\r\n", position)) != -1:
        size = int(stream[position:end].lower().partition(b"content-length:")[2].split()[0])
        position = end + 4 + size
        yield stream[end + 4 : position]


def read_pictures(path: Path, limits: VideoLimits) -> list[bytes]:
    """Return what the video shows at second 0, 5, 10..., as JPEG files."""
    side = limits.max_side
    stream = run_tool(
        "ffmpeg",
        *ONLY_THIS_MP4,
        *_FEW_THREADS,
        *("-max_pixels", str(limits.max_pixels)),
        *("-i", str(path), "-map", "0:V:0"),  # V: a video track that is not a cover picture
        "-vf",
        # "up" takes the picture that can be seen at that second. The default would take one
        # from up to half of the distance later.
        f"fps=1/{limits.frame_seconds}:start_time=0:round=up,"
        f"scale=w='min({side},iw)':h='min({side},ih)'"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2",
        *("-t", str(limits.max_seconds + limits.frame_seconds + 1)),
        *("-c:v", "mjpeg", "-q:v", "3", "-pix_fmt", "yuvj420p"),
        *("-threads", "1", "-bitexact"),
        *("-f", "mpjpeg", "pipe:1"),
    )
    return list(split_pictures(stream))


def make_miniature(picture: Image.Image) -> bytes:
    """Return the average brightness of each field. Noise disappears in the average."""
    side = (_MINIATURE_SIDE, _MINIATURE_SIDE)
    return picture.convert("L").resize(side, Image.Resampling.BOX).tobytes()


def look_same(one: bytes, other: bytes) -> bool:
    """Is there no field that has clearly changed?

    The usual perceptual hashes count how many of 64 fields have changed. They would miss
    that a price on a slide is another one now.
    """
    return max(abs(a - b) for a, b in zip(one, other, strict=True)) <= _SAME_PICTURE


def choose_pictures(pictures: Sequence[tuple[int, bytes]]) -> list[dict[str, Any]]:
    """Leave out pictures that look like an earlier one of the same part."""
    chosen: list[dict[str, Any]] = []
    miniatures: list[bytes] = []
    for second, jpeg in pictures:
        with Image.open(BytesIO(jpeg), formats=("JPEG",)) as picture:
            width, height = picture.size
            miniature = make_miniature(picture)
        if any(look_same(miniature, other) for other in miniatures):
            continue
        miniatures.append(miniature)
        chosen.append(
            {
                "second": second,
                "jpeg": b64encode(jpeg).decode(),
                "width": width,
                "height": height,
            }
        )
    return chosen


# --- Parts ---


def find_cuts(steps: int, loudness: Sequence[float], window: int) -> list[int]:
    """Return where the parts start and end, counted in tenths of a second.

    All parts are about equally long, so there is no tiny rest. Each cut moves to the most
    quiet place nearby.
    """
    parts = ceil(steps / (window * 1.1))  # 62 seconds become two parts, and not three

    def noise_at(step: int) -> float:
        return sum(loudness[max(step - 1, 0) : step + 2])

    cuts = [0]
    for number in range(1, parts):
        planned = round(steps * number / parts)
        near = range(planned - _CUT_MOVES, planned + _CUT_MOVES + 1)
        cuts.append(min(near, key=lambda step: (noise_at(step), abs(step - planned))))
    return [*cuts, steps]


def convert(path: Path, limits: VideoLimits) -> dict[str, Any]:
    has_sound, stated_seconds = read_description(path)
    samples = read_sound(path, limits) if has_sound else array("h")
    pictures = [
        (number * limits.frame_seconds, jpeg)
        for number, jpeg in enumerate(read_pictures(path, limits))
    ]
    if not pictures:
        raise UnusableVideoError("damaged")
    # The stated length can be false. So it only decides where the video ends between the
    # last picture and the next one that would have followed.
    last_picture = pictures[-1][0]
    end = min(max(stated_seconds, last_picture), last_picture + limits.frame_seconds)
    steps = max(ceil(len(samples) / _STEP_SAMPLES), ceil(end * STEPS), 1)
    if stated_seconds > steps / STEPS + limits.frame_seconds:
        raise UnusableVideoError("damaged")  # cut off, so the rest would be missing
    if steps > (limits.max_seconds + 1) * STEPS:
        raise UnusableVideoError("too_long")

    loudness = measure(samples)
    cuts = find_cuts(steps, loudness, limits.window_seconds * STEPS)
    parts = []
    for start, end in zip(cuts, cuts[1:], strict=False):
        sound = samples[start * _STEP_SAMPLES : end * _STEP_SAMPLES]
        is_silent = len(sound) < _SHORTEST_SOUND or max(loudness[start:end], default=0) < _SILENCE
        parts.append(
            {
                "start": start / STEPS,
                "end": end / STEPS,
                "sound": None if is_silent else b64encode(to_wav(sound)).decode(),
                "pictures": choose_pictures(
                    [item for item in pictures if start <= item[0] * STEPS < end]
                ),
            }
        )
    return {"parts": parts}


def run(path: Path, limits: VideoLimits) -> dict[str, Any]:
    try:
        return convert(path, limits)
    except UnusableVideoError as error:
        return {"problem": error.problem}


def main(output: BinaryIO) -> None:
    limits = VideoLimits(**json.loads(sys.argv[2]))
    limit_resources(limits)
    output.write(json.dumps(run(Path(sys.argv[1]), limits)).encode())
    output.flush()


if __name__ == "__main__":
    # Libraries sometimes print. Only our own answer may reach the real output.
    with os.fdopen(os.dup(1), "wb") as real_output:
        os.dup2(2, 1)
        main(real_output)
