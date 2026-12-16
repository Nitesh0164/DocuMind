"""check_video with the real ffprobe. These tests need ffmpeg on this machine."""

import socket
from pathlib import Path

import pytest

from app.services.file_validation import InvalidVideoError, check_format, check_video
from tests.files import MP4
from tests.integration.videos import PICTURE, SILENCE, claim_one_second, make_video

pytestmark = pytest.mark.integration


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "video.mp4"


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["-movflags", "frag_keyframe+empty_moov"],  # as written by browsers
        ["-movflags", "faststart"],
    ],
)
def test_normal_videos_are_accepted(path: Path, options: list[str]) -> None:
    make_video(path, 2, *options)

    check_format(path.read_bytes()[:32], path.name)
    check_video(path, 180)


def test_video_with_sound_is_accepted(path: Path) -> None:
    make_video(path, 2, inputs=PICTURE + SILENCE)

    check_video(path, 180)


def test_three_minutes_are_allowed_and_one_second_more_is_not(path: Path, tmp_path: Path) -> None:
    check_video(make_video(path, 180), 180)

    with pytest.raises(InvalidVideoError, match="at most 180 seconds"):
        check_video(make_video(tmp_path / "long.mp4", 181), 180)


def test_false_length_in_the_header_does_not_help(path: Path) -> None:
    make_video(path, 181)
    claim_one_second(path)

    with pytest.raises(InvalidVideoError, match="at most"):
        check_video(path, 180)


def test_sound_without_a_picture_is_refused(path: Path) -> None:
    make_video(path, 2, inputs=SILENCE)

    with pytest.raises(InvalidVideoError, match="no video"):
        check_video(path, 180)


def test_damaged_file_is_refused(path: Path) -> None:
    path.write_bytes(MP4)

    with pytest.raises(InvalidVideoError):
        check_video(path, 180)


def test_playlists_open_neither_the_network_nor_other_files(path: Path, tmp_path: Path) -> None:
    """ffmpeg can read lists that point to other files. An attacker could use that to
    reach servers in our network or to read our files."""
    other = make_video(tmp_path / "other.mp4", 2)
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.3)
        address = f"http://127.0.0.1:{server.getsockname()[1]}/x.ts"
        for content in (
            f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{address}\n#EXT-X-ENDLIST\n",
            f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{other.as_uri()}\n#EXT-X-ENDLIST\n",
            f"ffconcat version 1.0\nfile '{other.name}'\n",
            f"ffconcat version 1.0\nfile '{address}'\n",
        ):
            path.write_text(content)
            with pytest.raises(InvalidVideoError):
                check_video(path, 180)
        with pytest.raises(TimeoutError):
            server.accept()
