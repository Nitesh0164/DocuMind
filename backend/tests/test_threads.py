"""Tests for run_in_thread."""

import asyncio
import threading

import pytest

from app.core.threads import run_in_thread


async def test_result_and_error_are_passed_on() -> None:
    assert await run_in_thread(divmod, 7, 2) == (3, 1)
    with pytest.raises(ZeroDivisionError):
        await run_in_thread(divmod, 7, 0)


@pytest.mark.parametrize("fails", [False, True])
async def test_cancelled_caller_waits_until_the_thread_is_done(fails: bool) -> None:
    started, may_finish = threading.Event(), threading.Event()
    finished = False

    def work() -> None:
        nonlocal finished
        started.set()
        assert may_finish.wait(5)
        finished = True
        if fails:
            raise ValueError

    task = asyncio.create_task(run_in_thread(work))
    assert await asyncio.to_thread(started.wait, 5)
    task.cancel()
    await asyncio.sleep(0.05)
    task.cancel()  # cancelling twice must not change anything
    await asyncio.sleep(0.05)
    assert not task.done()

    may_finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished
