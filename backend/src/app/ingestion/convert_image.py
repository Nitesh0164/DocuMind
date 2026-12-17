"""Reads an image and prints two clean copies as JSON. Runs as a program of its own.

    python -I -m app.ingestion.convert_image <file> <limits as JSON>

An image comes from a stranger, like a PDF: see extract.py. So the original goes to nobody.
OpenAI and the browser only get copies that we have drawn ourselves, pixel by pixel. What
was hidden in the file, such as the GPS position of a photo, is not in them.
"""

import json
import os
import sys
from base64 import b64encode
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO

from PIL import Image, ImageOps

from app.ingestion.limits import ImageLimits, limit_resources

# "I;16", "I" and "F": grey with more than 256 steps.
_FINE_GREY = ("I", "F")


def shrink(image: Image.Image, max_side: int) -> Image.Image:
    """Return a copy on a white background, with at most this size. Never enlarges."""
    if image.mode.startswith(_FINE_GREY):
        # Without the division, everything above 255 would become white.
        image = image.convert("I").point(lambda value: value * (1 / 256)).convert("L")
    if image.has_transparency_data and image.mode != "RGBA":
        image = image.convert("RGBA")
    # A new image knows nothing about the old file. A converted one would keep comments.
    clean = Image.new("RGB", image.size, "white")
    clean.paste(image, mask=image if image.mode == "RGBA" else None)
    # Only now: shrinking transparent pixels needs much more time and memory.
    clean.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return clean


def to_jpeg(image: Image.Image, quality: int) -> str:
    output = BytesIO()
    image.save(output, "JPEG", quality=quality)
    return b64encode(output.getvalue()).decode()


def convert(path: Path, limits: ImageLimits) -> dict[str, Any]:
    # Only these two readers, whatever the file claims to be.
    with Image.open(path, formats=("PNG", "JPEG")) as image:
        # Known from the first bytes of the file, before anything is unpacked.
        if image.width * image.height > limits.max_pixels:
            return {"problem": "too_many_pixels"}
        # JPEG can be unpacked at 1/2, 1/4 or 1/8 of its size. That saves a lot of memory.
        image.draft(None, (limits.max_side, limits.max_side))
        # Phones save photos lying on their side, with a note how to turn them.
        ImageOps.exif_transpose(image, in_place=True)
        copy = shrink(image, limits.max_side)
    return {
        "image": to_jpeg(copy, quality=90),  # small letters must stay readable
        "width": copy.width,
        "height": copy.height,
        "thumbnail": to_jpeg(shrink(copy, limits.thumbnail_side), quality=80),
    }


def run(path: Path, limits: ImageLimits) -> dict[str, Any]:
    Image.MAX_IMAGE_PIXELS = None  # we have our own limit
    try:
        return convert(path, limits)
    except Exception:  # Pillow raises many kinds for broken files
        return {"problem": "damaged"}


def main(output: BinaryIO) -> None:
    limits = ImageLimits(**json.loads(sys.argv[2]))
    limit_resources(limits)
    output.write(json.dumps(run(Path(sys.argv[1]), limits)).encode())
    output.flush()


if __name__ == "__main__":
    # Libraries sometimes print. Only our own answer may reach the real output.
    with os.fdopen(os.dup(1), "wb") as real_output:
        os.dup2(2, 1)
        main(real_output)
