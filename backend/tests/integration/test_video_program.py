"""Splitting videos with the real ffmpeg."""

from pathlib import Path

import pytest

from app.ingestion.limits import VideoLimits
from app.ingestion.video import UnreadableVideoError, split_video
from tests.integration.videos import claim_one_second, make_video

pytestmark = pytest.mark.integration

LIMITS = VideoLimits(max_seconds=180)
# Moves all the time, so that each picture is a new one.
MOVING = ["-f", "lavfi", "-i", "testsrc2=s=1280x720:r=5"]
# A tone, 10 seconds long, that starts 12 seconds after the picture.
LATE_TONE = ["-itsoffset", "12", "-f", "lavfi", "-i", "sine=d=10"]


async def test_sound_and_pictures_get_their_time(tmp_path: Path) -> None:
    video = make_video(tmp_path / "v.mp4", 62, inputs=[*MOVING, *LATE_TONE])

    first, second = await split_video(video, LIMITS)

    assert first.start == 0
    assert first.end == second.start == pytest.approx(31, abs=2)
    assert second.end == pytest.approx(62, abs=0.2)
    assert [p.second for p in first.pictures] == [0, 5, 10, 15, 20, 25, 30]
    assert [p.second for p in second.pictures] == [35, 40, 45, 50, 55, 60]
    assert {(p.width, p.height) for p in first.pictures} == {(768, 432)}
    assert all(p.jpeg.startswith(b"\xff\xd8") for p in first.pictures)
    # The gap at the start is there as silence. Otherwise each word would be 12 seconds early.
    assert first.sound is not None
    samples = memoryview(first.sound[44:]).cast("h")
    assert max(samples[: 11 * 16_000]) < 100 < max(samples[13 * 16_000 : 21 * 16_000])
    assert second.sound is None  # silence is not sent to OpenAI
    # A second attempt must find the texts that the first one has bought.
    assert await split_video(video, LIMITS) == [first, second]


async def test_video_without_sound(tmp_path: Path) -> None:
    [part] = await split_video(make_video(tmp_path / "v.mp4", 3), LIMITS)

    assert (part.start, part.end, part.sound) == (0, 3, None)
    assert [(p.second, p.width, p.height) for p in part.pictures] == [(0, 32, 32)]


async def test_real_length_counts(tmp_path: Path) -> None:
    video = make_video(tmp_path / "v.mp4", 12)
    claim_one_second(video)

    with pytest.raises(UnreadableVideoError, match="longer than 4 seconds"):
        await split_video(video, VideoLimits(max_seconds=4))


async def test_missing_end_is_noticed(tmp_path: Path) -> None:
    video = make_video(tmp_path / "v.mp4", 20, "-movflags", "+faststart", inputs=MOVING)
    content = video.read_bytes()
    video.write_bytes(content[: len(content) // 4])

    with pytest.raises(UnreadableVideoError, match="could not be read"):
        await split_video(video, LIMITS)


@pytest.mark.parametrize("content", [b"", b"not a video", b"#EXTM3U\nfile:///etc/passwd\n"])
async def test_other_files_are_refused(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "v.mp4"
    path.write_bytes(content)

    with pytest.raises(UnreadableVideoError, match="could not be read"):
        await split_video(path, LIMITS)
