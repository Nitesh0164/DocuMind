"""Creates short real videos with ffmpeg."""

import struct
import subprocess
from pathlib import Path

PICTURE = ["-f", "lavfi", "-i", "color=black:s=32x32:r=1"]
SILENCE = ["-f", "lavfi", "-i", "anullsrc"]


def make_video(path: Path, seconds: int, *options: str, inputs: list[str] = PICTURE) -> Path:
    command = ["ffmpeg", "-v", "error", *inputs, "-t", str(seconds), *options, str(path)]
    subprocess.run(command, check=True, timeout=60)  # noqa: S603
    return path


def claim_one_second(path: Path) -> None:
    """Change the length in the main header of the file. The tracks keep their real one."""
    content = bytearray(path.read_bytes())
    start = content.index(b"mvhd") + 16
    units_per_second, _ = struct.unpack_from(">II", content, start)
    struct.pack_into(">I", content, start + 4, units_per_second)
    path.write_bytes(content)
