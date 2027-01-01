"""The custom commands that are switched on."""

from typing import Any, Dict, List

from app.database.core import db_session, remember


@remember
def get_active_commands() -> List[Dict[str, Any]]:
    """Returns all commands that are switched on, together with the name of their file."""
    with db_session() as conn:
        rows = conn.execute("""
            SELECT c.*, m.filename, m.original_name, m.mimetype
            FROM commands c LEFT JOIN media_files m ON c.media_id = m.id
            WHERE c.is_active = 1
        """)
        return [dict(row) for row in rows]
