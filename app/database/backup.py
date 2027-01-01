"""A copy of the whole database for every day, in the folder "backups" next to it. The last seven are kept."""

import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.database.core import database_path

COPIES_TO_KEEP = 7


def back_up_database() -> Optional[Path]:
    """Makes the copy of today. Returns its path, or None when it was there already."""
    database = Path(database_path())
    folder = database.parent / "backups"
    copy = folder / f"{database.stem}-{datetime.now():%Y-%m-%d}.db"
    if copy.exists():
        return None

    folder.mkdir(mode=0o700, exist_ok=True)
    unfinished = folder / "unfinished.db"
    unfinished.unlink(missing_ok=True)
    with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(unfinished)) as target:
        source.backup(target)
        target.execute("PRAGMA journal_mode=DELETE")  # one single file, without helper files next to it
    os.chmod(unfinished, 0o600)  # like the database, it contains keys and logins
    unfinished.replace(copy)

    for old in sorted(folder.glob(f"{database.stem}-*.db"))[:-COPIES_TO_KEEP]:
        old.unlink()
    return copy
