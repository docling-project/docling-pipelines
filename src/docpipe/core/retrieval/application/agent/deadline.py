# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Waits for work without waiting for it to stop."""

import asyncio
import time
from collections.abc import Coroutine
from typing import Any

# The event loop does not keep a task alive, and an abandoned one still has to release its slot or file lock.
_running: set[asyncio.Task[Any]] = set()


async def finish_by[T](work: Coroutine[Any, Any, T], *, deadline: float) -> T:
    """Return the result of ``work``, or cancel it at ``deadline``, a time of ``time.monotonic()``.

    ``asyncio.timeout`` would wait until cancelled work has ended, and a database query can take seconds for that.

    Raises:
        TimeoutError: If the work is not done in time.
    """
    if time.monotonic() >= deadline:
        work.close()
        raise TimeoutError
    task = asyncio.create_task(work)
    _running.add(task)
    task.add_done_callback(_forget)
    try:
        await asyncio.wait({task}, timeout=deadline - time.monotonic())
        if not task.done():
            raise TimeoutError
        return task.result()
    finally:
        task.cancel()


def _forget(task: asyncio.Task[Any]) -> None:
    """Drop a finished task, and read its error so that asyncio does not log it with the text of a document."""
    _running.discard(task)
    if not task.cancelled():
        task.exception()
