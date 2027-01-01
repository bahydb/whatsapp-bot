"""The media library: files in the assets folder, plus one row per file in the table media_files."""

import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import ASSETS_DIR
from app.database import db_session
from app.features.media_storage.previews import preview_path


def format_size(size: float) -> str:
    """Returns 1536 as "1.5 KB"."""
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def path_of(filename: str) -> Path:
    return ASSETS_DIR / filename


def add_file(content: bytes, name: str, mimetype: str) -> Dict[str, Any]:
    """Saves a file. It gets a random name on disk, so two files never overwrite each other."""
    filename = uuid.uuid4().hex + Path(name).suffix.lower()
    path_of(filename).write_bytes(content)
    try:
        with db_session() as conn:
            media_id = conn.execute(
                "INSERT INTO media_files (filename, original_name, mimetype, size_bytes) VALUES (?, ?, ?, ?)",
                (filename, name, mimetype, len(content)),
            ).lastrowid
    except Exception:
        path_of(filename).unlink(missing_ok=True)
        raise
    return {
        "id": media_id,
        "filename": filename,
        "original_name": name,
        "mimetype": mimetype,
        "size_bytes": len(content),
        "formatted_size": format_size(len(content)),
        "url": f"/assets/{filename}",
    }


def list_files() -> List[Dict[str, Any]]:
    """Returns all files, the newest first, and how many commands or scheduled messages use each one."""
    with db_session() as conn:
        rows = conn.execute("""
            SELECT m.id, m.filename, m.original_name, m.mimetype, m.size_bytes, m.created_at,
                   (SELECT COUNT(*) FROM commands c WHERE c.media_id = m.id)
                   + (SELECT COUNT(*) FROM scheduled_messages s WHERE s.media_id = m.id) AS used_in_commands
            FROM media_files m
            ORDER BY m.id DESC
        """).fetchall()
    return [{**row, "formatted_size": format_size(row["size_bytes"]), "url": f"/assets/{row['filename']}"} for row in map(dict, rows)]


def get_file(media_id: int) -> Optional[Dict[str, Any]]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM media_files WHERE id = ?", (media_id,)).fetchone()
    return dict(row) if row else None


def commands_using(media_id: int) -> List[str]:
    with db_session() as conn:
        rows = conn.execute("SELECT id, triggers FROM commands WHERE media_id = ?", (media_id,)).fetchall()
    return [f"#{row['id']} ({row['triggers']})" for row in rows]


def scheduled_using(media_id: int) -> List[str]:
    with db_session() as conn:
        rows = conn.execute("SELECT id, name, text FROM scheduled_messages WHERE media_id = ?", (media_id,)).fetchall()
    names = []
    for row in rows:
        label = (row["name"] or row["text"] or "").strip()[:30]
        names.append(f"#{row['id']} ({label})" if label else f"#{row['id']}")
    return names


def delete_file(media_id: int) -> None:
    file = get_file(media_id)
    if file:
        with db_session() as conn:
            conn.execute("DELETE FROM media_files WHERE id = ?", (media_id,))
        path_of(file["filename"]).unlink(missing_ok=True)
        preview_path(file["filename"]).unlink(missing_ok=True)


def used_space() -> int:
    return sum(file.stat().st_size for file in ASSETS_DIR.glob("*") if file.is_file())


def count_files() -> int:
    with db_session() as conn:
        return conn.execute("SELECT COUNT(*) FROM media_files").fetchone()[0]
