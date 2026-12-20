"""Work that must not delay the answer to a request, such as sending mail."""

import asyncio
from collections.abc import Coroutine
from typing import Any, Final

# The event loop only keeps weak references to tasks, so without this one a
# task may be garbage collected before it is done.
_TASKS: Final[set[asyncio.Task[Any]]] = set()


def run_in_background(work: Coroutine[Any, Any, Any]) -> None:
    """Start ``work`` without waiting for it. It has to handle its own errors."""
    task = asyncio.create_task(work)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


async def wait_for_background_work() -> None:
    """Wait for everything that was started so far. Meant for tests."""
    await asyncio.gather(*_TASKS)
