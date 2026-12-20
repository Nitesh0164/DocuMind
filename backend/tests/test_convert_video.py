"""Tests for the video program with made-up answers of ffmpeg, so they run everywhere.

tests/integration/test_video_program.py uses the real ffmpeg and real films. Here the two
tools answer what a test wants. That also covers what a real film can hardly be made to
say, such as a false length, and it checks the commands that we give to the tools.
"""

from __future__ import annotations  # array[int] works only in annotations before Python 3.12

import json
import shutil
import subprocess
import sys
import wave
from array import array
from base64 import b64decode, b64encode
from collections.abc import Sequence
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app.ingestion import convert_video
from app.ingestion.convert_video import (
    ONLY_THIS_MP4,
    SAMPLE_RATE,
    UnusableVideoError,
    run,
    run_tool,
)
from app.ingestion.limits import VideoLimits

LIMITS = VideoLimits(max_seconds=180)
FILM = Path("film.mp4")


def make_picture(number: int) -> bytes:
    """A grey picture. Each number is clearly brighter or darker than the one before."""
    output = BytesIO()
    Image.new("L", (64, 36), number * 40 % 256).save(output, "JPEG")
    return output.getvalue()


def make_pictures(until_second: int) -> list[bytes]:
    """One picture for each 5 seconds, as the program asks ffmpeg for them."""
    return [make_picture(number) for number in range(until_second // 5 + 1)]


def make_sound(seconds: float, loudness: int = 3000) -> array[int]:
    return array("h", [loudness, -loudness] * round(SAMPLE_RATE * seconds / 2))


def as_stream(pictures: Sequence[bytes]) -> bytes:
    """What ffmpeg's format "mpjpeg" looks like."""
    return b"".join(
        b"--ffmpeg\r\nContent-type: image/jpeg\r\nContent-length: %d\r\n\r\n%s\r\n"
        % (len(picture), picture)
        for picture in pictures
    )


class Tools:
    """Plays ffprobe and ffmpeg for one film, and notes every command."""

    def __init__(
        self, *, seconds: float | None, sound: array[int] | None, pictures: Sequence[bytes]
    ) -> None:
        self.seconds = seconds  # what the file claims
        self.sound = sound
        self.pictures = pictures
        self.commands: list[tuple[str, ...]] = []

    def __call__(self, name: str, *arguments: str) -> bytes:
        self.commands.append((name, *arguments))
        if name == "ffprobe":
            tracks = [{"codec_type": "video"}]
            if self.sound is not None:
                tracks.append({"codec_type": "audio"})
            length = {} if self.seconds is None else {"duration": str(self.seconds)}
            return json.dumps({"streams": tracks, "format": length}).encode()
        if "0:a:0" in arguments:
            assert self.sound is not None, "the program asked for sound that is not there"
            return self.sound.tobytes()
        return as_stream(self.pictures)


def convert(monkeypatch: pytest.MonkeyPatch, tools: Tools) -> dict[str, Any]:
    monkeypatch.setattr(convert_video, "run_tool", tools)
    return run(FILM, LIMITS)


def seconds_of(wav: str) -> float:
    with wave.open(BytesIO(b64decode(wav))) as file:
        assert (file.getnchannels(), file.getsampwidth()) == (1, 2)
        return float(file.getnframes() / file.getframerate())


# --- Parts ---


def test_parts_get_their_time_their_sound_and_their_pictures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = Tools(seconds=62.0, sound=make_sound(62), pictures=make_pictures(60))

    parts = convert(monkeypatch, tools)["parts"]

    assert [(part["start"], part["end"]) for part in parts] == [(0.0, 31.0), (31.0, 62.0)]
    assert [seconds_of(part["sound"]) for part in parts] == [31.0, 31.0]
    seconds = [[picture["second"] for picture in part["pictures"]] for part in parts]
    assert seconds == [[0, 5, 10, 15, 20, 25, 30], [35, 40, 45, 50, 55, 60]]
    assert parts[0]["pictures"][0]["jpeg"] == b64encode(make_picture(0)).decode()
    assert (parts[0]["pictures"][0]["width"], parts[0]["pictures"][0]["height"]) == (64, 36)


def test_film_without_sound_is_not_asked_for_sound(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = Tools(seconds=12.0, sound=None, pictures=make_pictures(10))

    parts = convert(monkeypatch, tools)["parts"]

    assert [(part["start"], part["end"], part["sound"]) for part in parts] == [(0.0, 12.0, None)]
    assert [command[0] for command in tools.commands] == ["ffprobe", "ffmpeg"]


@pytest.mark.parametrize(
    ("seconds", "loudness"),
    [
        (12.0, 50),  # only the noise of a quiet room
        (0.3, 3000),  # too short for a word
    ],
)
def test_part_without_speech_has_no_sound(
    monkeypatch: pytest.MonkeyPatch, seconds: float, loudness: int
) -> None:
    """Otherwise we would pay for a text of silence, and the model could invent words."""
    tools = Tools(seconds=seconds, sound=make_sound(seconds, loudness), pictures=make_pictures(0))

    [part] = convert(monkeypatch, tools)["parts"]

    assert (part["end"], part["sound"]) == (seconds, None)


def test_same_picture_is_kept_once_in_a_part(monkeypatch: pytest.MonkeyPatch) -> None:
    still = [make_picture(1)] * 3
    tools = Tools(seconds=12.0, sound=None, pictures=still)

    [part] = convert(monkeypatch, tools)["parts"]

    assert [picture["second"] for picture in part["pictures"]] == [0]


# --- What the file claims, and what is really in it ---


@pytest.mark.parametrize("claimed", [2.0, None])
def test_real_length_counts_and_not_the_claimed_one(
    monkeypatch: pytest.MonkeyPatch, claimed: float | None
) -> None:
    tools = Tools(seconds=claimed, sound=make_sound(23), pictures=make_pictures(20))

    parts = convert(monkeypatch, tools)["parts"]

    assert [(part["start"], part["end"]) for part in parts] == [(0.0, 23.0)]


def test_missing_end_is_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The file says 60 seconds, but only 22 arrive: the rest would silently be missing."""
    tools = Tools(seconds=60.0, sound=make_sound(22), pictures=make_pictures(20))

    assert convert(monkeypatch, tools) == {"problem": "damaged"}


def test_film_without_any_picture_is_damaged(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = Tools(seconds=12.0, sound=make_sound(12), pictures=[])

    assert convert(monkeypatch, tools) == {"problem": "damaged"}


@pytest.mark.parametrize(("seconds", "problem"), [(181.0, None), (181.1, "too_long")])
def test_length_is_limited_with_one_second_to_spare(
    monkeypatch: pytest.MonkeyPatch, seconds: float, problem: str | None
) -> None:
    """A film of "3 minutes" is often a few frames longer."""
    tools = Tools(seconds=seconds, sound=None, pictures=make_pictures(180))

    assert convert(monkeypatch, tools).get("problem") == problem


# --- The commands ---


def test_tools_read_this_file_as_mp4_only_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A film can name other files or addresses. The options against that must come
    before "-i", or they have no effect on reading."""
    tools = Tools(seconds=12.0, sound=make_sound(12), pictures=make_pictures(10))

    convert(monkeypatch, tools)

    assert [command[0] for command in tools.commands] == ["ffprobe", "ffmpeg", "ffmpeg"]
    for _, *arguments in tools.commands:
        assert tuple(arguments[: len(ONLY_THIS_MP4)]) == ONLY_THIS_MP4
        assert arguments[arguments.index("-i") + 1] == str(FILM)
        assert not any("://" in argument for argument in arguments)


def test_limits_reach_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = Tools(seconds=12.0, sound=make_sound(12), pictures=make_pictures(10))

    convert(monkeypatch, tools)

    _, sound, pictures = (" ".join(command) for command in tools.commands)
    assert "-t 182 " in sound  # the longest film, and two seconds to notice a longer one
    assert "-max_pixels 36000000 " in pictures
    assert "fps=1/5:" in pictures
    assert "min(768,iw)" in pictures


def answer_of_tool(
    monkeypatch: pytest.MonkeyPatch, code: int, output: bytes = b""
) -> dict[str, Any]:
    """Let every tool end with this code. Returns how it was started."""
    seen: dict[str, Any] = {}

    def start(command: list[str], **options: Any) -> subprocess.CompletedProcess[bytes]:  # noqa: ANN401
        seen.update(options, command=command)
        return subprocess.CompletedProcess(command, code, stdout=output)

    monkeypatch.setattr(shutil, "which", lambda name: f"/tools/{name}")
    monkeypatch.setattr(subprocess, "run", start)
    return seen


def test_tool_is_started_without_a_shell_and_without_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = answer_of_tool(monkeypatch, 0, b"answer")

    assert run_tool("ffmpeg", "-i", "film.mp4") == b"answer"

    assert seen["command"] == ["/tools/ffmpeg", "-v", "error", "-i", "film.mp4"]
    assert seen["stdin"] == subprocess.DEVNULL
    assert seen["stderr"] == subprocess.DEVNULL  # what a tool complains about is not ours
    assert "shell" not in seen


def test_tool_that_fails_means_a_damaged_file(monkeypatch: pytest.MonkeyPatch) -> None:
    answer_of_tool(monkeypatch, 1)

    with pytest.raises(UnusableVideoError) as error:
        run_tool("ffprobe", "-i", "film.mp4")

    assert error.value.problem == "damaged"
    assert run(FILM, LIMITS) == {"problem": "damaged"}  # and the program says so


def test_missing_tool_is_our_mistake_and_not_a_damaged_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)

    with pytest.raises(RuntimeError, match="ffprobe is not installed"):
        run(FILM, LIMITS)


# --- The program ---


def test_program_sets_its_limits_before_it_reads_the_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Here the limits are only noted. The real ones would also limit the tests."""
    steps: list[object] = []
    tools = Tools(seconds=12.0, sound=None, pictures=make_pictures(10))

    def noted_tool(name: str, *arguments: str) -> bytes:
        steps.append(name)
        return tools(name, *arguments)

    monkeypatch.setattr(convert_video, "limit_resources", steps.append)
    monkeypatch.setattr(convert_video, "run_tool", noted_tool)
    monkeypatch.setattr(sys, "argv", ["convert_video", str(FILM), json.dumps({"max_seconds": 60})])
    output = BytesIO()

    convert_video.main(output)

    assert steps == [VideoLimits(max_seconds=60), "ffprobe", "ffmpeg"]
    assert [part["end"] for part in json.loads(output.getvalue())["parts"]] == [12.0]
