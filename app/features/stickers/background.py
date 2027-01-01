"""
Background removal for the sticker command's ش letter.

background_worker.py does the work in a separate low-priority process: for photos, the AI model needs
about 700 MB for about 4 seconds, and all of it goes back to the server when that process ends.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

from app.core.heavy import low_priority

logger = logging.getLogger("stickers.background")

WORKER = Path(__file__).with_name("background_worker.py")
TIMEOUT_SECONDS = 60


def remove_background(image_bytes: bytes) -> Optional[bytes]:
    """Returns the picture's main subject as a transparent PNG, or None if it could not be cut out."""
    # Without PYTHONSAFEPATH, a library could import this folder's common.py or photo.py by mistake.
    env = {**os.environ, "PYTHONSAFEPATH": "1"}
    try:
        done = subprocess.run(
            low_priority([sys.executable, str(WORKER)]),
            input=image_bytes, capture_output=True, timeout=TIMEOUT_SECONDS, env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.error(f"Background removal did not finish: {e}")
        return None
    if done.returncode != 0:
        logger.error(f"Background removal failed: {done.stderr.decode('utf-8', 'replace')[-800:]}")
        return None
    return done.stdout or None
