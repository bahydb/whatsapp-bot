"""The custom commands: list, create, change, switch on or off, delete."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.auth import require_auth
from app.core.phones import SHORTEST_PHONE, get_command_allowed_numbers_list
from app.core.text import read_json_object
from app.database import db_session
from app.features.custom_commands.countdown import is_about_dates
from app.features.custom_commands.countdown_dates import forget_old_texts, validate_dates
from app.features.custom_commands.triggers import parse_triggers

router = APIRouter(prefix="/api/commands", tags=["commands"], dependencies=[Depends(require_auth)])

MATCH_TYPES = ("exact", "contains", "startswith", "bot_mention", "mention", "every_message")
ANSWER_TYPES = ("text", "sticker", "image", "document", "countdown", "copy_command", "echo")
SWITCHES = ("is_active", "reply_to_message", "admin_only", "target_quoted", "require_bot_mention")

WITH_FILE = """
    SELECT c.*, m.original_name AS media_name, m.filename AS media_filename, m.mimetype AS media_mimetype
    FROM commands c LEFT JOIN media_files m ON c.media_id = m.id
"""


class CommandChanges(BaseModel):
    """Every field may be left out: only the fields that were sent are changed."""

    triggers: Optional[str] = None
    match_type: Optional[str] = None
    response_type: Optional[str] = None
    response_text: Optional[str] = None
    media_id: Optional[int] = None  # 0 = no file
    is_active: Optional[int] = None
    reply_to_message: Optional[int] = None
    admin_only: Optional[int] = None
    target_quoted: Optional[int] = None
    require_bot_mention: Optional[int] = None
    allowed_numbers: Optional[str] = None


class NewCommand(CommandChanges):
    match_type: str
    response_type: str


def _find(conn, command_id: int) -> Dict[str, Any]:
    row = conn.execute(f"{WITH_FILE} WHERE c.id = ?", (command_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Command not found")
    return dict(row)


def _is_about_bot(command: Dict[str, Any]) -> bool:
    """Do all the words or the match type already say that the bot has to be mentioned?"""
    words = parse_triggers(command.get("triggers", ""))
    return "mention" in command.get("match_type", "") or bool(words) and all(word.needs_mention for word in words)


def _check(conn, changes: Dict[str, Any], old: Dict[str, Any]) -> Dict[str, Any]:
    """Returns the changes as they are saved. Refuses a command that could never answer."""
    new = {name: value.strip() if name in ("triggers", "allowed_numbers") else value for name, value in changes.items()}
    for name, allowed in (("match_type", MATCH_TYPES), ("response_type", ANSWER_TYPES)):
        if name in new:
            new[name] = new[name].strip().lower()
            if new[name] not in allowed:
                raise HTTPException(400, f"Invalid {name}. Allowed: {', '.join(allowed)}")
    new.update({name: int(bool(new[name])) for name in SWITCHES if name in new})

    command = {**old, **new}
    has_numbers = any(len(n) >= SHORTEST_PHONE for n in get_command_allowed_numbers_list(command["allowed_numbers"]))
    if command["allowed_numbers"] and not has_numbers:
        raise HTTPException(400, "There is no phone number in the list of allowed numbers")
    if command["match_type"] == "every_message":
        if not has_numbers:
            raise HTTPException(400, "At least one phone number is required for 'Every message' commands")
    elif not command["triggers"]:
        raise HTTPException(400, "Triggers cannot be empty")

    answer = command.get("response_text") or ""
    if command.get("response_type") == "countdown" and is_about_dates(read_json_object(answer)):
        problem = validate_dates(answer)
        if problem:
            raise HTTPException(400, problem)
        new["response_text"] = forget_old_texts(answer)

    if "media_id" in new:
        new["media_id"] = new["media_id"] if new["media_id"] > 0 else None
        found = conn.execute("SELECT 1 FROM media_files WHERE id = ?", (new["media_id"],)).fetchone()
        if new["media_id"] and not found:
            raise HTTPException(400, "Selected media file does not exist")

    # It answers either the sender or the message the sender replied to, never both.
    if new.get("target_quoted"):
        new["reply_to_message"] = 0
    elif new.get("reply_to_message"):
        new["target_quoted"] = 0

    if "match_type" in new or "triggers" in new:
        # The switch "only with @bot" stays as it is, unless it was only on because of the old words.
        usual = 0 if _is_about_bot(old) else old.get("require_bot_mention")
        new["require_bot_mention"] = int(_is_about_bot(command) or bool(new.get("require_bot_mention", usual)))
    return new


@router.get("")
def list_commands():
    with db_session() as conn:
        return [dict(row) for row in conn.execute(f"{WITH_FILE} ORDER BY c.id DESC")]


@router.get("/{command_id}")
def get_command(command_id: int):
    with db_session() as conn:
        return _find(conn, command_id)


@router.post("")
def create_command(command: NewCommand):
    empty = {"triggers": "", "allowed_numbers": ""}
    with db_session() as conn:
        values = {**empty, **_check(conn, command.model_dump(exclude_none=True), empty)}
        names, places = ", ".join(values), ", ".join("?" * len(values))
        new_id = conn.execute(f"INSERT INTO commands ({names}) VALUES ({places})", tuple(values.values())).lastrowid
    return {"id": new_id, "message": "Command created successfully"}


@router.put("/{command_id}")
def update_command(command_id: int, changes: CommandChanges):
    with db_session() as conn:
        values = _check(conn, changes.model_dump(exclude_none=True), _find(conn, command_id))
        if values:
            names = ", ".join(f"{name} = ?" for name in values)
            conn.execute(f"UPDATE commands SET {names} WHERE id = ?", (*values.values(), command_id))
    return {"message": "Command updated successfully"}


@router.patch("/{command_id}/toggle")
def toggle_command(command_id: int):
    with db_session() as conn:
        is_active = 0 if _find(conn, command_id)["is_active"] else 1
        conn.execute("UPDATE commands SET is_active = ? WHERE id = ?", (is_active, command_id))
    return {"id": command_id, "is_active": is_active}


@router.delete("/{command_id}")
def delete_command(command_id: int):
    with db_session() as conn:
        _find(conn, command_id)
        conn.execute("DELETE FROM commands WHERE id = ?", (command_id,))
    return {"message": "Command deleted successfully"}
