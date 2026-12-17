"""Tests for file checks. The real ffprobe runs in tests/integration/test_video_check.py."""

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.services import file_validation
from app.services.file_validation import (
    InvalidVideoError,
    UnsupportedFileError,
    VideoCheckTimeoutError,
    check_format,
    check_video,
    clean_filename,
    detect_format,
)
from tests.files import JPEG, MP4, PDF, PNG


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("report.pdf", "report.pdf"),
        ("../../etc/passwd", "passwd"),
        ("..\\..\\Windows\\win.ini", "win.ini"),
        ("C:\\fakepath\\photo.JPG", "photo.JPG"),
        ("a\r\nSet-Cookie: x\x00.pdf", "aSet-Cookie: x.pdf"),
        ("invoice\u202efdp.exe", "invoicefdp.exe"),  # would be shown as "invoiceexe.pdf"
        ("  रिपोर्ट.pdf ", "रिपोर्ट.pdf"),
        ("e\u0301.pdf", "\u00e9.pdf"),  # two ways to write é become one
        ("\ud800.pdf", ".pdf"),  # half a character, which cannot be saved
        ("x" * 300 + ".pdf", "x" * 251 + ".pdf"),
        ("x." + "y" * 300, "x." + "y" * 253),
        ("folder/", ""),
        ("", ""),
    ],
)
def test_filename_is_made_safe_to_show(raw: str, expected: str) -> None:
    assert clean_filename(raw) == expected


@pytest.mark.parametrize(
    ("head", "name", "expected"),
    [
        (PDF, "a.pdf", "pdf"),
        (PDF, "A.PDF", "pdf"),
        (PNG, "a.png", "image"),
        (JPEG, "a.jpg", "image"),
        (JPEG, "a.JPEG", "image"),
        (MP4, "a.mp4", "video"),
    ],
)
def test_supported_files_are_recognised(head: bytes, name: str, expected: str) -> None:
    assert check_format(head, name).type == expected


@pytest.mark.parametrize(
    "head",
    [
        b"MZ\x90\x00",  # a Windows program
        b"\x7fELF",
        b"PK\x03\x04",  # zip, docx
        b"<html><script>",
        b"<svg xmlns=",
        b"GIF89a%PDF-",  # the right bytes, but not at the start
        b"\x89PNG\r\n\x1a\n",  # only the beginning of a PNG
        b"\x00\x00\x00\x18ftypheic",  # a photo
        b"\x00\x00\x00\x14ftypqt  ",  # MOV
        b"#EXTM3U\nhttp://example.com/",
        b"ffconcat version 1.0\nfile /etc/passwd",
        b"%PD",
        b"",
    ],
)
def test_other_files_are_refused_whatever_their_name(head: bytes) -> None:
    assert detect_format(head) is None
    for name in ("a.pdf", "a.png", "a.mp4"):
        with pytest.raises(UnsupportedFileError, match="Only PDF"):
            check_format(head, name)


@pytest.mark.parametrize(
    ("head", "name"),
    [
        (PDF, "a.exe"),
        (PDF, "a.pdf.exe"),
        (PDF, "a"),
        (PDF, ".pdf"),
        (PDF, ""),
        (PNG, "a.jpg"),
        (MP4, "a.pdf"),
    ],
)
def test_name_must_match_the_content(head: bytes, name: str) -> None:
    with pytest.raises(UnsupportedFileError, match="does not match"):
        check_format(head, name)


Answer = Callable[[str], None]


@pytest.fixture
def ffprobe_calls(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replaces ffprobe. Put its answer into the first element as "answer"."""
    calls: list[dict[str, Any]] = [{}]

    def run(command: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        calls.append({"command": command, **options})
        answer = calls[0]["answer"]
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(command, 0, stdout=answer)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    return calls


VIDEO = '{"codec_type": "video", "duration": "%s", "disposition": {"attached_pic": 0}}'
COVER = '{"codec_type": "video", "duration": "9", "disposition": {"attached_pic": 1}}'
AUDIO = '{"codec_type": "audio", "duration": "%s"}'


def streams(*items: str) -> str:
    return f'{{"streams": [{", ".join(items)}]}}'


@pytest.mark.parametrize(
    ("answer", "accepted"),
    [
        (streams(VIDEO % "180.000000"), True),
        (streams(VIDEO % "2", AUDIO % "2.02"), True),
        (streams(VIDEO % "2", '{"codec_type": "data"}'), True),  # phones add such tracks
        (streams(VIDEO % "180.000001"), False),
        (streams(VIDEO % "2", AUDIO % "181"), False),
        (streams(VIDEO % "0"), False),
        (streams(VIDEO % "-5"), False),
        (streams(VIDEO % "nan"), False),
        (streams(VIDEO % "inf"), False),
        (streams('{"codec_type": "video"}'), False),  # length unknown
        (streams(AUDIO % "2"), False),
        (streams(COVER, AUDIO % "9"), False),
        (streams(), False),
        ("{}", False),
        ("not json", False),
        (subprocess.CalledProcessError(1, "ffprobe"), False),
    ],
)
def test_video_needs_a_video_track_and_a_known_length(
    ffprobe_calls: list[dict[str, Any]], answer: str | Exception, accepted: bool
) -> None:
    ffprobe_calls[0]["answer"] = answer

    if accepted:
        check_video(Path("x"), 180)
    else:
        with pytest.raises(InvalidVideoError):
            check_video(Path("x"), 180)


def test_ffprobe_is_started_safely(
    ffprobe_calls: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    ffprobe_calls[0]["answer"] = streams(VIDEO % "2")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")

    check_video(Path("/tmp/x/upload"), 180)  # noqa: S108

    call = ffprobe_calls[1]
    command = " ".join(call["command"])
    for option in ("-protocol_whitelist file", "-f mov", "-enable_drefs 0", "-nofind_stream_info"):
        assert option in command
    assert "shell" not in call
    assert call["timeout"] == 30
    assert call["stdin"] == subprocess.DEVNULL
    assert call["env"].keys() <= {"PATH", "SYSTEMROOT", "LD_LIBRARY_PATH"}


@pytest.mark.parametrize(
    ("answer", "error", "status", "code", "message"),
    [
        (
            subprocess.TimeoutExpired("ffprobe", 30),
            *(VideoCheckTimeoutError, 503, "video_check_timeout", "Please upload it again"),
        ),
        (
            subprocess.CalledProcessError(1, "ffprobe"),
            *(InvalidVideoError, 422, "invalid_video", "is damaged or cannot be read"),
        ),
    ],
)
def test_slow_check_is_not_a_damaged_file(
    ffprobe_calls: list[dict[str, Any]],
    answer: Exception,
    error: type[InvalidVideoError | VideoCheckTimeoutError],
    status: int,
    code: str,
    message: str,
) -> None:
    ffprobe_calls[0]["answer"] = answer

    with pytest.raises(error, match=message) as caught:
        check_video(Path("x"), 180)

    assert (caught.value.status_code, caught.value.code) == (status, code)


def test_ffprobe_is_stopped_if_it_takes_too_long(monkeypatch: pytest.MonkeyPatch) -> None:
    """With a real program, because only that shows if it is still running afterwards."""
    started: list[subprocess.Popen[bytes]] = []

    class HangingProgram(subprocess.Popen[bytes]):
        def __init__(self, command: list[str], **options: Any) -> None:  # noqa: ANN401
            super().__init__([sys.executable, "-c", "import time; time.sleep(60)"], **options)
            started.append(self)

    monkeypatch.setattr("shutil.which", lambda name: name)
    monkeypatch.setattr(subprocess, "Popen", HangingProgram)
    monkeypatch.setattr(file_validation, "_FFPROBE_TIMEOUT_SECONDS", 0.5)

    with pytest.raises(VideoCheckTimeoutError):
        check_video(Path("x"), 180)

    [program] = started
    # Not poll(), which would look for the end itself: run() must already have seen it.
    assert program.returncode is not None


def test_missing_ffprobe_is_our_fault_not_the_users(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: None)

    with pytest.raises(RuntimeError, match="not installed"):
        check_video(Path("x"), 180)
