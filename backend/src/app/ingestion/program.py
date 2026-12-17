"""Runs our own programs that read the files of strangers, within strict limits."""

import asyncio
import json
import os
import signal
import sys
from dataclasses import asdict
from pathlib import Path

from app.ingestion.limits import Limits

_VARIABLES = ("PATH", "SYSTEMROOT", "LD_LIBRARY_PATH", "TEMP", "TMP")
_READ_BYTES = 1024 * 1024


class UnreadableFileError(Exception):
    """This file can never be processed. The message is for the user."""


class ProgramTooSlowError(Exception):
    """The program needed more time than it may have, and was stopped."""


class TooMuchOutputError(Exception):
    """The program wrote more than it may, and was stopped."""


def _kill(process: asyncio.subprocess.Process) -> None:
    """End the program, and ffmpeg if it has started one."""
    if sys.platform == "win32":
        process.kill()  # ffmpeg ends by itself when nobody reads its output any more
    else:
        os.killpg(process.pid, signal.SIGKILL)


async def run_program(module: str, path: Path, limits: Limits) -> bytes:
    """Return what the program printed, or nothing if it crashed."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",  # ignore Python settings from outside
        *("-m", module, str(path), json.dumps(asdict(limits))),
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        # Our own variables contain secrets. One thread for numpy, which otherwise reserves
        # memory for every processor core.
        env={name: os.environ[name] for name in _VARIABLES if name in os.environ}
        | {"OPENBLAS_NUM_THREADS": "1"},
        start_new_session=True,  # a group of its own, for _kill()
    )
    output = bytearray()
    try:
        async with asyncio.timeout(limits.seconds):
            while process.stdout and (block := await process.stdout.read(_READ_BYTES)):
                output += block
                if len(output) > limits.max_output_bytes:
                    raise TooMuchOutputError
            await process.wait()
    except TimeoutError:
        raise ProgramTooSlowError from None
    finally:
        if process.returncode is None:  # also after a cancellation
            _kill(process)
            # Not wait(): it would never return while unread output is in the pipe.
            await process.communicate()
    return bytes(output) if process.returncode == 0 else b""
