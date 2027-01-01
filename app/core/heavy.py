"""
Limits heavy work across all worker processes, so several long recordings, background removals
or downloads at once cannot slow down the rest of the bot, or other programs on the server.
"""

import os
import shutil
import asyncio
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List

from app.core.locks import CrossProcessFileLock

HEAVY_SLOTS = 2


def low_priority(cmd: List[str]) -> List[str]:
    """Lets every other process on the server go first while this command runs."""
    if os.name == "posix" and shutil.which("nice"):
        return ["nice", "-n", "10", *cmd]
    return cmd


@asynccontextmanager
async def shared_slot(name: str, count: int):
    """Waits until fewer than `count` jobs with this name are running, in all processes together."""
    locks = [CrossProcessFileLock(Path(tempfile.gettempdir()) / f"waha_{name}_{i}.lock") for i in range(count)]
    held = None
    while held is None:
        held = next((lock for lock in locks if lock.try_acquire()), None)
        if held is None:
            await asyncio.sleep(0.25)
    try:
        yield
    finally:
        held.release()


async def run_heavy(func, *args, **kwargs):
    """Runs a blocking media function in a thread, inside a shared slot."""
    async with shared_slot("heavy_media", HEAVY_SLOTS):
        return await asyncio.to_thread(func, *args, **kwargs)
