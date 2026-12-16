"""Runs blocking code, such as writing files, without freezing other requests."""

import asyncio
from collections.abc import Callable
from typing import ParamSpec, TypeVar

P = ParamSpec("P")
T = TypeVar("T")


async def run_in_thread(function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Like asyncio.to_thread, but never returns while the thread is still working.

    A thread cannot be cancelled. With asyncio.to_thread, the caller would go on and clean
    up while the thread still writes the file. So here a cancelled caller waits first.
    """
    work = asyncio.ensure_future(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        while not work.done():
            try:
                await asyncio.wait({work})
            except asyncio.CancelledError:
                continue  # cancelled once more: the thread still has to finish
        if not work.cancelled():
            work.exception()  # marks the result as seen; the cancellation matters more
        raise
